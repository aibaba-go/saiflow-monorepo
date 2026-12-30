import secrets
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_time import PERIOD_MONTHS
from app.clock import utcnow
from app.errors import AppError
from app.locks import xact_lock
from app.models import PaymentOrder, Plan, Subscription
from app.permissions import Permission
from app.repositories import payment_repo
from app.services import payment_link_service, plan_service, subscription_service
from app.services.audit_service import record
from app.services.organization_service import Actor, fields_error
from app.services.tenant_access import TenantContext, not_found, require


def require_payment(ctx: TenantContext) -> None:
    if ctx.kind == "guest":
        raise AppError(401, "unauthenticated", "auth.required")
    if ctx.kind == "organization" and not ctx.is_owner:
        require(ctx, Permission.PLAN_APPLY)


def unavailable() -> AppError:
    return AppError(409, "payment_unavailable", "payments.unavailable")


async def create(
    db: AsyncSession, ctx: TenantContext, gateway, code: str | None, period: str | None
) -> tuple[PaymentOrder, str]:
    from app.models import RecurringSubscription, StripeCustomer
    from app.services.recurring_payment_service import recover_checkout

    require_payment(ctx)
    if period not in PERIOD_MONTHS:
        raise fields_error(["period"])
    plan = await db.get(Plan, code) if code else None
    if plan is None or plan.tenant_kind != subscription_service.tenant_plan_kind(ctx.kind):
        raise fields_error(["plan_code"])
    link = await payment_repo.link(db, plan.code, period)
    if (
        link is None
        or not link.stripe_price_id
        or plan_service.price_for_period(plan, period) is None
    ):
        raise unavailable()
    link_url = link.url
    await db.commit()
    readiness = await payment_link_service.portal_readiness(gateway)
    if readiness["reason"] == "payments_unavailable":
        raise AppError(503, "payments_unavailable", "payments.unavailable")
    if not readiness["ready"] or not getattr(gateway, "web_pc_origin", None):
        raise unavailable()
    try:
        found = await gateway.find_link(link_url)
    except AppError as exc:
        if exc.status == 400:
            raise unavailable() from None
        raise
    await xact_lock(db, subscription_service.TENANT_LOCK, ctx.tenant_id)
    now = utcnow()
    relation = await payment_repo.current_recurring(db, ctx.tenant_id, lock=True)
    unsafe = [
        order
        for order in await payment_repo.orders(db, ctx.tenant_id)
        if order.billing_mode == "one_time"
        and order.status in {"pending", "confirming", "needs_attention"}
        and order.cancelled_at is None
    ]
    if (relation is not None and relation.blocking) or unsafe:
        raise AppError(
            409,
            "payment_pending_exists",
            "payments.pendingExists",
            details={
                "order_id": relation.initial_order_id
                if relation and relation.blocking
                else unsafe[0].id
            },
        )
    sub = await subscription_service.current(db, ctx.tenant_id, now)
    if await payment_repo.pending_application(db, ctx.tenant_id) or (
        subscription_service.is_active(sub, now) and sub.plan_code != plan.code
    ):
        raise unavailable()
    await db.refresh(plan, with_for_update=True)
    link = await db.get(type(link), (code, period), with_for_update=True, populate_existing=True)
    if link is None or link.url != link_url or plan_service.price_for_period(plan, period) is None:
        raise unavailable()
    try:
        values = payment_link_service.validate_link(found, plan, period)
    except AppError as exc:
        if exc.status == 400:
            raise unavailable() from None
        raise
    if (
        values["livemode"] != readiness["livemode"]
        or values["stripe_price_id"] != link.stripe_price_id
    ):
        raise unavailable()
    customer = await payment_repo.customer(db, ctx.tenant_id, values["livemode"], lock=True)
    if customer is None:
        customer = StripeCustomer(
            tenant_id=ctx.tenant_id,
            livemode=values["livemode"],
            creation_state="reserved",
            creation_idempotency_key="customer_" + secrets.token_urlsafe(24),
        )
        db.add(customer)
        await db.flush()
    expires = now + timedelta(hours=23, minutes=59)
    order = PaymentOrder(
        reference=secrets.token_urlsafe(24),
        tenant_id=ctx.tenant_id,
        applicant_user_id=ctx.user_id,
        plan_code=plan.code,
        period=period,
        link_id=values["stripe_link_id"],
        link_url=values["url"],
        stripe_price_id=values["stripe_price_id"],
        amount=values["amount"],
        currency=values["currency"],
        livemode=values["livemode"],
        billing_mode="subscription",
        checkout_state="reserved",
        checkout_idempotency_key="checkout_" + secrets.token_urlsafe(24),
        checkout_expires_at=expires,
    )
    order.checkout_request = {
        "price_id": order.stripe_price_id,
        "reference": order.reference,
        "expires_at": int(expires.timestamp()),
        "success_url": gateway.web_pc_origin.rstrip("/")
        + "/billing/return?session_id={CHECKOUT_SESSION_ID}",
        "cancel_url": gateway.web_pc_origin.rstrip("/") + "/plans",
    }
    db.add(order)
    await db.flush()
    db.add(
        RecurringSubscription(
            tenant_id=ctx.tenant_id,
            livemode=order.livemode,
            customer_id=customer.id,
            initial_order_id=order.id,
            plan_code=order.plan_code,
            period=period,
            stripe_price_id=order.stripe_price_id,
            amount=order.amount,
            currency=order.currency,
        )
    )
    await record(
        db, Actor("user", ctx.user_id).event("payment_order.create", "payment_order", order.id)
    )
    await db.commit()
    restored, url = await recover_checkout(db, gateway, order.id)
    if url is None:
        raise unavailable()
    return restored, url


async def list_for_tenant(db: AsyncSession, ctx: TenantContext) -> list[PaymentOrder]:
    require_payment(ctx)
    return await payment_repo.orders(db, ctx.tenant_id)


async def by_session(
    db: AsyncSession, ctx: TenantContext, gateway, session_id: str
) -> PaymentOrder:
    require_payment(ctx)
    order = await payment_repo.order_by_session(db, session_id)
    if order is None:
        session = await gateway.retrieve_session(session_id)
        order = await payment_repo.order_by_reference(db, session.get("client_reference_id"))
    if order is None or order.tenant_id != ctx.tenant_id:
        raise not_found()
    return order


def customer_actionable(order: PaymentOrder) -> bool:
    return (
        order.status == "pending"
        and order.created_at + timedelta(hours=24) > utcnow()
        and order.cancelled_at is None
        and order.paid_at is None
        and order.subscription_id is None
        and order.activated_at is None
    )


async def serialize(db: AsyncSession, order: PaymentOrder, *, admin: bool = False) -> dict:
    excluded = {
        "reference",
        "checkout_request",
        "checkout_idempotency_key",
        "checkout_started_at",
        "checkout_state",
        "link_url",
        "resolved_by_admin_id",
        "cancelled_by_admin_id",
        "cancelled_by_user_id",
        "link_id",
        "closed_session_ids",
    }
    data = {
        column.name: getattr(order, column.name)
        for column in PaymentOrder.__table__.columns
        if column.name not in excluded
    }
    if admin:
        data["cancelled_by_admin_id"] = order.cancelled_by_admin_id
        data["cancelled_by_user_id"] = order.cancelled_by_user_id
    data["payment_deadline"] = order.created_at + timedelta(hours=24)
    data["can_resume"] = order.billing_mode == "subscription" and customer_actionable(order)
    data["can_cancel"] = customer_actionable(order)
    from sqlalchemy import select

    from app.models import RecurringSubscription, StripeInvoice

    relation = await db.scalar(
        select(RecurringSubscription).where(RecurringSubscription.initial_order_id == order.id)
    )
    data["recurring_subscription_id"] = relation.id if relation else None
    data["invoice_id"] = (
        await db.scalar(
            select(StripeInvoice.id).where(StripeInvoice.subscription_id == order.subscription_id)
        )
        if order.subscription_id
        else None
    )
    data["cancellation_source"] = (
        "customer"
        if order.cancelled_by_user_id is not None
        else "admin"
        if order.cancelled_by_admin_id is not None
        else None
    )
    if order.status == "pending" and order.created_at + timedelta(hours=24) <= utcnow():
        data["status"] = "confirming" if order.billing_mode == "subscription" else "expired"
    sub = await db.get(Subscription, order.subscription_id) if order.subscription_id else None
    data["subscription_starts_at"] = sub.starts_at if sub else None
    data["subscription_ends_at"] = sub.ends_at if sub else None
    return data
