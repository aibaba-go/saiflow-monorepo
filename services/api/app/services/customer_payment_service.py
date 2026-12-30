from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.locks import xact_lock
from app.models import PaymentOrder
from app.repositories import payment_repo
from app.services import (
    payment_order_service,
    payment_webhook_service,
    recurring_payment_service,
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
    await db.commit()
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
    if order.billing_mode == "subscription":
        order = await recurring_payment_service.recheck_order(db, gateway, order_id)
    elif order.status != "resolved" or order.cancelled_at is not None:
        await reconcile_sessions(db, gateway, order)
    await xact_lock(db, subscription_service.TENANT_LOCK, ctx.tenant_id)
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
    if order.billing_mode != "subscription" or not payment_order_service.customer_actionable(order):
        raise action_error()
    order = await recurring_payment_service.recheck_order(db, gateway, order_id, allow_create=False)
    if not payment_order_service.customer_actionable(order):
        return order, None
    await db.commit()
    price = await gateway.retrieve_price(order.stripe_price_id)
    order, url = await recurring_payment_service.recover_checkout(
        db, gateway, order_id, allow_create=False
    )
    await xact_lock(db, subscription_service.TENANT_LOCK, ctx.tenant_id)
    order = await payment_repo.order(db, order_id, lock=True)
    if not payment_order_service.customer_actionable(order):
        return order, None
    from app.clock import utcnow
    from app.models import Plan
    from app.services import plan_service

    plan = await db.get(Plan, order.plan_code, with_for_update=True, populate_existing=True)
    relation = await payment_repo.current_recurring(db, ctx.tenant_id, lock=True)
    active = await subscription_service.current(db, ctx.tenant_id, utcnow())
    interval = price.get("recurring") or {}
    listed = plan_service.price_for_period(plan, order.period) if plan else None
    if (
        listed is None
        or await payment_repo.pending_application(db, ctx.tenant_id)
        or relation is None
        or relation.initial_order_id != order.id
        or relation.needs_attention
        or (
            subscription_service.is_active(active, utcnow()) and active.plan_code != order.plan_code
        )
        or price.get("id") != order.stripe_price_id
        or price.get("active") is not True
        or price.get("type") != "recurring"
        or price.get("livemode") != order.livemode
        or price.get("unit_amount") != order.amount
        or price.get("currency") != order.currency
        or interval.get("interval") != order.period
        or interval.get("interval_count") != 1
        or (order.livemode and (order.currency != "thb" or order.amount != listed * 100))
    ):
        raise action_error()
    return order, url


async def cancel(db: AsyncSession, ctx: TenantContext, gateway, order_id: int) -> PaymentOrder:
    order = await authorized_order(db, ctx, order_id)
    if not payment_order_service.customer_actionable(order):
        raise action_error()
    return await payment_webhook_service.cancel(
        db, gateway, ctx.user_id, order_id, actor=Actor("user", ctx.user_id)
    )
