from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.errors import AppError
from app.locks import xact_lock
from app.models import PaymentOrder, Plan
from app.repositories import payment_repo
from app.services import (
    payment_link_service,
    payment_order_service,
    payment_webhook_service,
    plan_service,
    subscription_service,
)
from app.services.audit_service import record
from app.services.organization_service import Actor
from app.services.tenant_access import TenantContext, not_found


async def authorized_order(db: AsyncSession, ctx: TenantContext, order_id: int) -> PaymentOrder:
    payment_order_service.require_payment(ctx)
    order = await payment_repo.order(db, order_id)
    if order is None or order.tenant_id != ctx.tenant_id:
        raise not_found()
    return order


def action_error() -> AppError:
    return AppError(409, "payment_not_actionable", "payments.not_actionable")


async def sessions_for(gateway, order: PaymentOrder) -> list[dict]:
    if not order.reference or not order.link_id:
        raise action_error()
    found = await gateway.find_sessions(order.reference, order.link_id)
    ids = {value.get("id") for value in found}
    ids.update(order.closed_session_ids)
    if order.stripe_session_id:
        ids.add(order.stripe_session_id)
    if any(not isinstance(value, str) or not value for value in ids):
        raise action_error()
    sessions = []
    for ident in sorted(ids):
        try:
            value = await gateway.retrieve_session(ident)
        except AppError as exc:
            if exc.status == 404:
                raise action_error() from None
            raise
        if (
            value.get("id") != ident
            or value.get("client_reference_id") != order.reference
            or payment_webhook_service.stripe_id(value.get("payment_link")) != order.link_id
            or value.get("livemode") != order.livemode
            or value.get("mode") != "payment"
        ):
            raise action_error()
        sessions.append(value)
    return sessions


async def reconcile_sessions(db: AsyncSession, gateway, order: PaymentOrder) -> None:
    for session in await sessions_for(gateway, order):
        if session.get("payment_status") != "paid" and session.get("status") == "open":
            intent = session.get("payment_intent")
            if intent is None or (
                isinstance(intent, dict)
                and intent.get("status")
                in {
                    "requires_payment_method",
                    "requires_confirmation",
                    "requires_action",
                    "canceled",
                }
            ):
                payment_webhook_service.check_cancel_session(order, session, session["id"])
                continue
        await payment_webhook_service.reconcile(db, session)
        await db.commit()


async def recheck(db: AsyncSession, ctx: TenantContext, gateway, order_id: int) -> PaymentOrder:
    order = await authorized_order(db, ctx, order_id)
    if order.status != "resolved" or order.cancelled_at is not None:
        await reconcile_sessions(db, gateway, order)
    order = await payment_repo.order(db, order_id, lock=True)
    await record(
        db, Actor("user", ctx.user_id).event("payment_order.recheck", "payment_order", order_id)
    )
    await db.commit()
    return order


async def resume(
    db: AsyncSession, ctx: TenantContext, gateway, order_id: int
) -> tuple[PaymentOrder, str | None]:
    order = await authorized_order(db, ctx, order_id)
    if not payment_order_service.customer_actionable(order):
        raise action_error()
    sessions = await sessions_for(gateway, order)
    blocked = False
    for session in sessions:
        intent = session.get("payment_intent")
        processing = isinstance(intent, dict) and intent.get("status") == "processing"
        if session.get("payment_status") == "paid" or processing:
            await payment_webhook_service.reconcile(db, session)
            await db.commit()
            blocked = True
        else:
            payment_webhook_service.check_cancel_session(order, session, session["id"])
            if (
                session.get("amount_total") != order.amount
                or session.get("currency") != order.currency
            ):
                raise action_error()
    order = await payment_repo.order(db, order_id, lock=True)
    if blocked:
        await record(
            db, Actor("user", ctx.user_id).event("payment_order.resume", "payment_order", order_id)
        )
        await db.commit()
        return order, None
    if not payment_order_service.customer_actionable(order):
        raise action_error()
    await xact_lock(db, subscription_service.TENANT_LOCK, ctx.tenant_id)
    now = utcnow()
    plan = await db.get(Plan, order.plan_code, populate_existing=True)
    sub = await subscription_service.current(db, ctx.tenant_id, now)
    if (
        plan is None
        or plan.tenant_kind != subscription_service.tenant_plan_kind(ctx.kind)
        or plan_service.price_for_period(plan, order.period) is None
        or await payment_repo.pending_application(db, ctx.tenant_id)
        or (subscription_service.is_active(sub, now) and sub.plan_code != plan.code)
        or not order.link_url
    ):
        raise payment_order_service.unavailable()
    try:
        found = await gateway.find_link(order.link_url)
        values = payment_link_service.validate_link(found, plan, order.period)
    except AppError as exc:
        if exc.status == 400:
            raise payment_order_service.unavailable() from None
        raise
    if (
        values["stripe_link_id"] != order.link_id
        or values["url"] != order.link_url
        or values["amount"] != order.amount
        or values["currency"] != order.currency
        or values["livemode"] != order.livemode
        or not payment_order_service.customer_actionable(order)
    ):
        raise payment_order_service.unavailable()
    url = payment_order_service.payment_url(order)
    await record(
        db, Actor("user", ctx.user_id).event("payment_order.resume", "payment_order", order_id)
    )
    await db.commit()
    return order, url


async def cancel(db: AsyncSession, ctx: TenantContext, gateway, order_id: int) -> PaymentOrder:
    await authorized_order(db, ctx, order_id)
    return await payment_webhook_service.cancel(
        db, gateway, ctx.user_id, order_id, actor=Actor("user", ctx.user_id)
    )
