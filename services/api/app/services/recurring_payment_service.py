import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.errors import AppError
from app.locks import xact_lock
from app.models import PaymentOrder, RecurringSubscription, StripeCustomer, StripeInvoice
from app.repositories import payment_repo
from app.services import subscription_service
from app.services.audit_service import AuditEvent, record
from app.services.tenant_access import not_found


def unknown() -> AppError:
    return AppError(409, "payment_checkout_unconfirmed", "payments.checkout_unconfirmed")


async def lock_attempt(db: AsyncSession, order_id: int):
    order = await payment_repo.order(db, order_id)
    if order is None or order.tenant_id is None or order.billing_mode != "subscription":
        raise not_found()
    tenant_id = order.tenant_id
    await xact_lock(db, subscription_service.TENANT_LOCK, tenant_id)
    relation = await db.scalar(
        select(RecurringSubscription)
        .where(RecurringSubscription.initial_order_id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    customer = await db.get(
        StripeCustomer, relation.customer_id, with_for_update=True, populate_existing=True
    )
    order = await payment_repo.order(db, order_id, lock=True)
    return order, customer, relation


async def recover_checkout(
    db: AsyncSession, gateway, order_id: int, *, allow_create: bool = True
) -> tuple[PaymentOrder, str | None]:
    order, customer, relation = await lock_attempt(db, order_id)
    if order.cancelled_at is not None or order.checkout_state == "closed":
        raise unknown()
    if customer.stripe_customer_id is None:
        if not allow_create:
            raise unknown()
        if (
            customer.creation_started_at
            and customer.creation_started_at + timedelta(hours=24) <= utcnow()
        ):
            relation.needs_attention, relation.reason = True, "customer_creation_unconfirmed"
            await db.commit()
            raise unknown()
        customer.creation_started_at = customer.creation_started_at or utcnow()
        customer.creation_state = "creating"
        customer_key, tenant_id = customer.creation_idempotency_key, customer.tenant_id
        await db.commit()
        try:
            result = await gateway.create_customer(tenant_id, idempotency_key=customer_key)
        except AppError:
            order, customer, relation = await lock_attempt(db, order_id)
            customer.creation_state = "unknown"
            await db.commit()
            raise
        order, customer, relation = await lock_attempt(db, order_id)
        if result.get("livemode") != customer.livemode or result.get("metadata", {}).get(
            "tenant_id"
        ) != str(tenant_id):
            customer.creation_state = "unknown"
            relation.needs_attention, relation.reason = True, "customer_mismatch"
            await db.commit()
            raise unknown()
        customer.stripe_customer_id, customer.creation_state = result["id"], "ready"
        await db.commit()
        order, customer, relation = await lock_attempt(db, order_id)
    customer_id = customer.stripe_customer_id
    reference, session_id = order.reference, order.stripe_session_id
    request = dict(order.checkout_request)
    key = order.checkout_idempotency_key
    started = order.checkout_started_at
    await db.commit()
    sessions = await gateway.find_checkout_sessions(customer_id, reference)
    if session_id and not any(session["id"] == session_id for session in sessions):
        sessions.append(await gateway.retrieve_session(session_id))
    if not sessions:
        if not allow_create:
            raise unknown()
        order, customer, relation = await lock_attempt(db, order_id)
        if started and started + timedelta(hours=24) <= utcnow():
            relation.needs_attention, relation.reason = True, "checkout_creation_unconfirmed"
            order.checkout_state = "unknown"
            await db.commit()
            raise unknown()
        if order.cancelled_at is not None or not relation.blocking:
            raise unknown()
        order.checkout_started_at = order.checkout_started_at or utcnow()
        order.checkout_state = "creating"
        await db.commit()
        try:
            sessions = [
                await gateway.create_checkout(
                    customer_id=customer_id, idempotency_key=key, **request
                )
            ]
        except AppError:
            order, customer, relation = await lock_attempt(db, order_id)
            order.checkout_state = "unknown"
            await db.commit()
            raise
    order, customer, relation = await lock_attempt(db, order_id)
    if len(sessions) != 1:
        relation.needs_attention, relation.reason = True, "duplicate_subscription"
        order.checkout_state = "unknown"
        await db.commit()
        raise unknown()
    session = sessions[0]
    if (
        session.get("mode") != "subscription"
        or external_id(session.get("customer")) != customer_id
        or session.get("client_reference_id") != reference
        or session.get("livemode") != order.livemode
        or (session_id is not None and session["id"] != session_id)
    ):
        relation.needs_attention, relation.reason = True, "checkout_mismatch"
        await db.commit()
        raise unknown()
    if order.cancelled_at is not None:
        relation.needs_attention, relation.reason = True, "cancelled_payment"
        await db.commit()
        raise unknown()
    order.stripe_session_id = session["id"]
    external_sub = session.get("subscription")
    if isinstance(external_sub, dict):
        external_sub = external_sub["id"]
    if external_sub:
        if relation.stripe_subscription_id not in {None, external_sub}:
            relation.needs_attention, relation.reason = True, "duplicate_subscription"
        else:
            relation.stripe_subscription_id = external_sub
    url = None
    if session.get("status") == "open" and session.get("payment_status") == "unpaid":
        order.checkout_state = "ready"
        url = session.get("url")
    else:
        order.checkout_state = "closed" if session.get("status") == "expired" else "ready"
        if session.get("status") == "expired" and not external_sub:
            order.status, relation.blocking = "expired", False
        elif order.status == "pending":
            order.status = "confirming"
    await db.commit()
    return order, url


def external_id(value):
    return value.get("id") if isinstance(value, dict) else value


def timestamp(value) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise AppError(409, "invoice_period_invalid", "payments.invoice_period_invalid")
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        raise AppError(409, "invoice_period_invalid", "payments.invoice_period_invalid") from None


@dataclass(frozen=True)
class InvoicePeriod:
    starts_at: datetime
    ends_at: datetime
    stripe_price_id: str
    stripe_subscription_item_id: str


def invoice_period(invoice: dict, subscription: RecurringSubscription) -> InvoicePeriod:
    def invalid():
        return AppError(409, "invoice_service_invalid", "payments.invoice_service_invalid")

    rows = invoice.get("lines", {})
    lines = rows.get("data", [])
    if (
        rows.get("has_more")
        or len(lines) != 1
        or invoice.get("billing_reason") not in {"subscription_create", "subscription_cycle"}
    ):
        raise invalid()
    line = lines[0]
    parent = line.get("parent") or {}
    details = parent.get("subscription_item_details") or {}
    price = external_id((line.get("pricing") or {}).get("price_details", {}).get("price"))
    if (
        parent.get("type") != "subscription_item_details"
        or details.get("proration") is not False
        or external_id(details.get("subscription")) != subscription.stripe_subscription_id
        or details.get("subscription_item") != subscription.stripe_subscription_item_id
        or price != subscription.stripe_price_id
        or line.get("quantity") != 1
        or line.get("amount") != subscription.amount
        or line.get("currency") != subscription.currency
    ):
        raise invalid()
    starts = timestamp(line.get("period", {}).get("start"))
    ends = timestamp(line.get("period", {}).get("end"))
    if starts is None or ends is None or ends <= starts:
        raise invalid()
    return InvoicePeriod(starts, ends, price, details["subscription_item"])


async def sync_subscription(
    db: AsyncSession, gateway, stripe_subscription_id: str
) -> RecurringSubscription | None:
    await db.commit()
    external = await gateway.retrieve_subscription(stripe_subscription_id)
    mode = external.get("livemode")
    relation = await payment_repo.recurring_by_stripe(db, stripe_subscription_id, mode)
    source = None
    if relation is None:
        source = await payment_repo.order_by_reference(
            db, external.get("metadata", {}).get("reference")
        )
        if source is None or source.billing_mode != "subscription" or source.livemode != mode:
            return None
        relation = await db.scalar(
            select(RecurringSubscription).where(RecurringSubscription.initial_order_id == source.id)
        )
    if relation is None:
        return None
    await xact_lock(db, subscription_service.TENANT_LOCK, relation.tenant_id)
    relation = await payment_repo.recurring(db, relation.id, lock=True)
    customer = await db.get(
        StripeCustomer, relation.customer_id, with_for_update=True, populate_existing=True
    )
    if external_id(external.get("customer")) != customer.stripe_customer_id:
        relation.needs_attention, relation.reason = True, "customer_mismatch"
        return relation
    if relation.stripe_subscription_id not in {None, stripe_subscription_id}:
        relation.needs_attention, relation.reason, relation.blocking = (
            True,
            "duplicate_subscription",
            True,
        )
        duplicate_order = PaymentOrder(
            tenant_id=relation.tenant_id,
            applicant_user_id=source.applicant_user_id,
            billing_mode="subscription",
            plan_code=relation.plan_code,
            period=relation.period,
            amount=relation.amount,
            currency=relation.currency,
            livemode=mode,
            status="needs_attention",
            reason="duplicate_subscription",
        )
        db.add(duplicate_order)
        await db.flush()
        duplicate = RecurringSubscription(
            tenant_id=relation.tenant_id,
            customer_id=customer.id,
            initial_order_id=duplicate_order.id,
            stripe_subscription_id=stripe_subscription_id,
            plan_code=relation.plan_code,
            period=relation.period,
            stripe_price_id=relation.stripe_price_id,
            amount=relation.amount,
            currency=relation.currency,
            livemode=mode,
            blocking=False,
            needs_attention=True,
            reason="duplicate_subscription",
            stripe_status=external.get("status", "unknown"),
        )
        db.add(duplicate)
        await db.flush()
        return duplicate
    relation.stripe_subscription_id = stripe_subscription_id
    items = external.get("items", {})
    rows = items.get("data", [])
    if items.get("has_more") or len(rows) != 1:
        relation.needs_attention, relation.reason = True, "subscription_items_invalid"
        return relation
    item = rows[0]
    price = item.get("price", {})
    interval = price.get("recurring", {})
    if (
        price.get("id") != relation.stripe_price_id
        or item.get("quantity") != 1
        or interval.get("interval") != relation.period
        or interval.get("interval_count") != 1
        or relation.stripe_subscription_item_id not in {None, item.get("id")}
    ):
        relation.needs_attention, relation.reason = True, "subscription_items_invalid"
        return relation
    relation.stripe_subscription_item_id = item["id"]
    relation.stripe_status = external.get("status", "unknown")
    relation.cancel_at_period_end = bool(external.get("cancel_at_period_end"))
    relation.cancel_at = timestamp(external.get("cancel_at"))
    relation.current_period_start = timestamp(item.get("current_period_start"))
    relation.current_period_end = timestamp(item.get("current_period_end"))
    relation.last_synced_at = utcnow()
    order = await payment_repo.order(db, relation.initial_order_id, lock=True)
    if (
        relation.stripe_status in {"canceled", "incomplete_expired"}
        and not relation.needs_attention
        and (order.subscription_id is not None or order.checkout_state == "closed")
    ):
        relation.blocking = False
    return relation


async def reconcile_invoice(db: AsyncSession, gateway, invoice_id: str) -> StripeInvoice:
    await db.commit()
    invoice = await gateway.retrieve_invoice(invoice_id)
    external_sub = external_id(
        invoice.get("parent", {}).get("subscription_details", {}).get("subscription")
    )
    if external_sub:
        await sync_subscription(db, gateway, external_sub)
        await db.commit()
    relation = (
        await payment_repo.recurring_by_stripe(db, external_sub, invoice.get("livemode"))
        if external_sub
        else None
    )
    customer = await db.get(StripeCustomer, relation.customer_id) if relation else None
    customer_id = customer.stripe_customer_id if customer else None
    payments = invoice.get("payments", {})
    intents = {}
    await db.commit()
    if invoice.get("status") == "paid" and invoice.get("total", 0) > 0:
        for payment in payments.get("data", []):
            detail = payment.get("payment", {})
            intent_id = external_id(detail.get("payment_intent"))
            if (
                payment.get("status") == "paid"
                and detail.get("type") == "payment_intent"
                and intent_id
            ):
                intents[intent_id] = await gateway.retrieve_payment_intent(intent_id)
    if relation:
        await xact_lock(db, subscription_service.TENANT_LOCK, relation.tenant_id)
        relation = await payment_repo.recurring(db, relation.id, lock=True)
    ident = int.from_bytes(hashlib.sha256(invoice_id.encode()).digest()[:6], "big")
    await xact_lock(db, 4207011, ident)
    values = {
        "stripe_invoice_id": invoice_id,
        "livemode": invoice["livemode"],
        "recurring_subscription_id": relation.id if relation else None,
        "billing_reason": invoice.get("billing_reason"),
        "status": invoice.get("status", "unknown"),
        "amount_paid": invoice.get("amount_paid", 0),
        "total": invoice.get("total", 0),
        "currency": invoice.get("currency", ""),
    }
    await db.execute(
        insert(StripeInvoice)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[StripeInvoice.livemode, StripeInvoice.stripe_invoice_id]
        )
    )
    saved = await payment_repo.invoice_by_stripe(db, invoice_id, invoice["livemode"], lock=True)
    if saved.subscription_id is not None:
        return saved
    for key, value in values.items():
        setattr(saved, key, value)
    reason = None
    period = None
    if relation is None:
        reason = "unknown_subscription"
    elif relation.reason == "duplicate_subscription" or relation.needs_attention:
        reason = relation.reason or "subscription_unconfirmed"
    elif external_id(invoice.get("customer")) != customer_id:
        reason = "customer_mismatch"
    elif invoice.get("currency") != relation.currency or invoice.get("total") != relation.amount:
        reason = "invoice_amount_mismatch"
    else:
        try:
            period = invoice_period(invoice, relation)
        except AppError as exc:
            reason = exc.code
    if reason is None and invoice.get("status") == "paid":
        if invoice.get("amount_paid") != invoice.get("total") or payments.get("has_more"):
            reason = "invoice_payment_unconfirmed"
        elif invoice.get("total", 0) > 0:
            received = 0
            seen = set()
            for payment in payments.get("data", []):
                detail = payment.get("payment", {})
                intent_id = external_id(detail.get("payment_intent"))
                intent = intents.get(intent_id, {})
                charge = intent.get("latest_charge") or {}
                if (
                    payment.get("status") != "paid"
                    or detail.get("type") != "payment_intent"
                    or intent_id in seen
                    or intent.get("status") != "succeeded"
                    or intent.get("livemode") != relation.livemode
                    or external_id(intent.get("customer")) != customer_id
                    or intent.get("currency") != relation.currency
                    or intent.get("amount_received") != payment.get("amount_paid")
                    or not isinstance(charge, dict)
                    or charge.get("disputed")
                    or charge.get("refunded")
                    or charge.get("amount_refunded", 0)
                ):
                    reason = "invoice_payment_unconfirmed"
                    break
                seen.add(intent_id)
                received += payment["amount_paid"]
            if received != invoice["total"]:
                reason = "invoice_payment_unconfirmed"
    saved.needs_attention, saved.reason = reason is not None, reason
    if period:
        saved.period_start, saved.period_end = period.starts_at, period.ends_at
    saved.payment_intent_ids = list(intents)
    if reason:
        if relation:
            relation.needs_attention, relation.reason = True, reason
        return saved
    if invoice.get("status") != "paid":
        return saved
    order = await payment_repo.order(db, relation.initial_order_id, lock=True)
    if order.cancelled_at is not None:
        saved.needs_attention, saved.reason = True, "cancelled_payment"
        relation.needs_attention, relation.reason, relation.blocking = (
            True,
            "cancelled_payment",
            True,
        )
        return saved
    new = await subscription_service.set_subscription(
        db,
        tenant_id=relation.tenant_id,
        plan_code=relation.plan_code,
        period=relation.period,
        starts_at=period.starts_at,
        ends_at=period.ends_at,
        source="online_payment",
        admin_id=None,
    )
    saved.subscription_id = new.id
    saved.paid_at = timestamp(invoice.get("status_transitions", {}).get("paid_at"))
    relation.paid_through = (
        max(relation.paid_through, period.ends_at) if relation.paid_through else period.ends_at
    )
    if order.subscription_id is None:
        order.subscription_id, order.status, order.reason = new.id, "activated", None
        order.paid_at, order.activated_at = saved.paid_at, utcnow()
        await record(
            db,
            AuditEvent(
                "system", None, "payment_order.activate", "payment_order", str(order.id), "success"
            ),
        )
    await record(
        db,
        AuditEvent(
            "system", None, "stripe_invoice.activate", "stripe_invoice", str(saved.id), "success"
        ),
    )
    return saved


async def recheck_order(
    db: AsyncSession, gateway, order_id: int, *, allow_create: bool = True
) -> PaymentOrder:
    order = await payment_repo.order(db, order_id)
    if order.cancelled_at is None and order.checkout_state != "closed":
        order, _ = await recover_checkout(db, gateway, order_id, allow_create=allow_create)
    relation = await db.scalar(
        select(RecurringSubscription).where(RecurringSubscription.initial_order_id == order_id)
    )
    subscription_id = relation.stripe_subscription_id
    await db.commit()
    if subscription_id:
        await sync_subscription(db, gateway, subscription_id)
        await db.commit()
        for invoice in await gateway.list_invoices(subscription_id):
            await reconcile_invoice(db, gateway, invoice["id"])
            await db.commit()
    return await payment_repo.order(db, order_id, lock=True)


async def sync_for_tenant(db: AsyncSession, ctx, gateway) -> None:
    from app.services.payment_order_service import require_payment

    require_payment(ctx)
    relation = await payment_repo.current_recurring(db, ctx.tenant_id)
    if relation is not None:
        await recheck_order(db, gateway, relation.initial_order_id)
    await record(
        db,
        AuditEvent(
            "user",
            str(ctx.user_id),
            "recurring_subscription.sync",
            "tenant",
            str(ctx.tenant_id),
            "success",
        ),
    )
    await db.commit()


async def serialize_subscription(
    db: AsyncSession, subscription: RecurringSubscription, *, admin: bool = False
) -> dict:
    fields = {
        "id",
        "tenant_id",
        "initial_order_id",
        "plan_code",
        "period",
        "amount",
        "currency",
        "livemode",
        "stripe_status",
        "needs_attention",
        "reason",
        "cancel_at_period_end",
        "cancel_at",
        "paid_through",
        "blocking",
        "last_synced_at",
    }
    data = {field: getattr(subscription, field) for field in fields}
    data["next_charge_at"] = (
        subscription.current_period_end
        if (
            subscription.stripe_status == "active"
            and not subscription.cancel_at_period_end
            and subscription.cancel_at is None
            and not subscription.needs_attention
            and subscription.current_period_end is not None
            and subscription.current_period_end > utcnow()
        )
        else None
    )
    if admin:
        customer = await db.get(StripeCustomer, subscription.customer_id)
        data.update(
            stripe_customer_id=customer.stripe_customer_id,
            stripe_subscription_id=subscription.stripe_subscription_id,
            stripe_subscription_item_id=subscription.stripe_subscription_item_id,
            stripe_price_id=subscription.stripe_price_id,
        )
    return data


async def billing_snapshot(db: AsyncSession, ctx, gateway) -> dict:
    from app.services import payment_link_service, payment_order_service

    payment_order_service.require_payment(ctx)
    relation = await payment_repo.current_recurring(db, ctx.tenant_id)
    coverage = await subscription_service.get_final_coverage(db, ctx.tenant_id)
    readiness = await payment_link_service.portal_readiness(gateway)
    ready = (
        readiness["ready"] and relation is not None and readiness["livemode"] == relation.livemode
    )
    return {
        "subscription": await serialize_subscription(db, relation) if relation else None,
        "final_ends_at": coverage.last.ends_at if coverage else None,
        "portal_ready": ready,
        "portal_reason": readiness["reason"]
        if not readiness["ready"]
        else None
        if ready
        else "payment_portal_unavailable",
    }


async def cancel_order(db: AsyncSession, gateway, order_id: int, actor) -> PaymentOrder:
    try:
        return await close_unpaid_order(db, gateway, order_id, actor)
    except AppError:
        await db.rollback()
        order, _, _ = await lock_attempt(db, order_id)
        if order.closed_session_ids:
            await record(
                db,
                AuditEvent(
                    actor.type,
                    str(actor.id),
                    "payment_order.cancel_failed",
                    "payment_order",
                    str(order.id),
                    "failure",
                ),
            )
        await db.commit()
        raise


async def close_unpaid_order(db: AsyncSession, gateway, order_id: int, actor) -> PaymentOrder:
    from app.services.payment_webhook_service import cancel_error

    order, customer, relation = await lock_attempt(db, order_id)
    if order.cancelled_at is not None and order.status == "cancelled":
        return order
    if (
        order.subscription_id is not None
        or order.paid_at is not None
        or order.status != "pending"
        or relation.needs_attention
    ):
        raise cancel_error("not_allowed")
    if customer.stripe_customer_id is None or order.stripe_session_id is None:
        raise cancel_error("unconfirmed")
    customer_id, reference, session_id = (
        customer.stripe_customer_id,
        order.reference,
        order.stripe_session_id,
    )
    await db.commit()
    sessions = await gateway.find_checkout_sessions(customer_id, reference)
    if not any(session["id"] == session_id for session in sessions):
        sessions.append(await gateway.retrieve_session(session_id))
    if len(sessions) != 1:
        raise cancel_error("unconfirmed")
    session = sessions[0]
    if (
        session["id"] != session_id
        or session.get("mode") != "subscription"
        or session.get("livemode") != order.livemode
        or external_id(session.get("customer")) != customer_id
        or session.get("client_reference_id") != reference
        or session.get("payment_status") != "unpaid"
        or session.get("status") not in {"open", "expired", "complete"}
    ):
        raise cancel_error("not_allowed")
    subscription_id = external_id(session.get("subscription")) or relation.stripe_subscription_id

    async def check_invoices():
        invoices = await gateway.list_invoices(subscription_id)
        if not invoices:
            raise cancel_error("unconfirmed")
        for summary in invoices:
            invoice = await gateway.retrieve_invoice(summary["id"])
            if (
                external_id(invoice.get("customer")) != customer_id
                or invoice.get("livemode") != order.livemode
                or invoice.get("status") not in {"open", "draft", "void", "uncollectible"}
                or invoice.get("amount_paid", 0) != 0
            ):
                raise cancel_error("not_allowed")
            payments = invoice.get("payments", {})
            if payments.get("has_more"):
                raise cancel_error("unconfirmed")
            for payment in payments.get("data", []):
                detail = payment.get("payment", {})
                intent_id = external_id(detail.get("payment_intent"))
                if detail.get("type") != "payment_intent" or not intent_id:
                    raise cancel_error("unconfirmed")
                intent = await gateway.retrieve_payment_intent(intent_id)
                if intent.get("status") not in {
                    "requires_payment_method",
                    "requires_confirmation",
                    "requires_action",
                    "canceled",
                }:
                    raise cancel_error("processing")

    if subscription_id:
        external = await gateway.retrieve_subscription(subscription_id)
        if (
            external_id(external.get("customer")) != customer_id
            or external.get("livemode") != order.livemode
            or external.get("status")
            not in {"incomplete", "incomplete_expired", "past_due", "canceled"}
        ):
            raise cancel_error("not_allowed")
        await check_invoices()
    if session["status"] == "open":
        await gateway.expire_session(session_id)
        session = await gateway.retrieve_session(session_id)
        if session.get("status") != "expired" or session.get("payment_status") != "unpaid":
            raise cancel_error("unconfirmed")
        order, customer, relation = await lock_attempt(db, order_id)
        if session_id not in order.closed_session_ids:
            order.closed_session_ids = [*order.closed_session_ids, session_id]
        await db.commit()
    if subscription_id:
        external = await gateway.retrieve_subscription(subscription_id)
        if external.get("status") not in {"canceled", "incomplete_expired"}:
            await gateway.cancel_unpaid_subscription(subscription_id)
        external = await gateway.retrieve_subscription(subscription_id)
        if external.get("status") not in {"canceled", "incomplete_expired"}:
            raise cancel_error("unconfirmed")
        await check_invoices()
    session = await gateway.retrieve_session(session_id)
    if (
        session.get("id") != session_id
        or session.get("mode") != "subscription"
        or session.get("livemode") != order.livemode
        or external_id(session.get("customer")) != customer_id
        or session.get("client_reference_id") != reference
        or external_id(session.get("subscription")) != subscription_id
        or session.get("status") not in {"expired", "complete"}
        or session.get("payment_status") != "unpaid"
    ):
        raise cancel_error("unconfirmed")
    order, customer, relation = await lock_attempt(db, order_id)
    if order.cancelled_at is not None:
        return order
    if order.subscription_id is not None or order.paid_at is not None:
        raise cancel_error("not_allowed")
    order.status, order.checkout_state, order.cancelled_at = "cancelled", "closed", utcnow()
    if actor.type == "user":
        order.cancelled_by_user_id = actor.id
    else:
        order.cancelled_by_admin_id = actor.id
    relation.blocking = False
    await record(db, actor.event("payment_order.cancel", "payment_order", order.id))
    await db.commit()
    return order
