import hashlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.errors import AppError
from app.integrations.stripe import StripeGateway
from app.locks import xact_lock
from app.models import PaymentOrder, RecurringSubscription, StripeEvent, StripeInvoice
from app.repositories import payment_repo
from app.services import subscription_service
from app.services.audit_service import AuditEvent, record
from app.services.organization_service import Actor, fields_error
from app.services.tenant_access import not_found

SESSION_LOCK = 4207010
SESSION_EVENTS = {
    "checkout.session.completed",
    "checkout.session.async_payment_succeeded",
    "checkout.session.async_payment_failed",
    "checkout.session.expired",
}
REFUND_EVENTS = {"charge.refunded": "refunded", "charge.dispute.created": "disputed"}
INVOICE_EVENTS = {
    "invoice.paid",
    "invoice.payment_succeeded",
    "invoice.payment_failed",
    "invoice.payment_action_required",
}
SUBSCRIPTION_EVENTS = {
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
}


def stripe_id(value) -> str | None:
    return value.get("id") if isinstance(value, dict) else value


async def attention(db: AsyncSession, order: PaymentOrder, reason: str) -> None:
    if order.status == "resolved":
        return
    if order.cancelled_at is not None:
        reason = "cancelled_payment"
        if order.paid_at is None or (order.status == "needs_attention" and order.reason == reason):
            return
    order.status, order.reason = "needs_attention", reason
    await record(
        db,
        AuditEvent(
            "system", None, "payment_order.attention", "payment_order", str(order.id), "success"
        ),
    )


async def reconcile(
    db: AsyncSession, session: dict, event_type: str = "checkout.session.completed"
) -> PaymentOrder | None:
    session_id = session["id"]
    source = await payment_repo.order_by_reference(
        db, session.get("client_reference_id")
    ) or await payment_repo.order_by_session(db, session_id)
    if source is not None and source.tenant_id is not None:
        await xact_lock(db, subscription_service.TENANT_LOCK, source.tenant_id)
    ident = int.from_bytes(hashlib.sha256(session_id.encode()).digest()[:6], "big")
    await xact_lock(db, SESSION_LOCK, ident)
    order = await payment_repo.order_by_reference(db, session.get("client_reference_id"), lock=True)
    bound = await payment_repo.order_by_session(db, session_id, lock=True)
    source = order or bound
    if (
        source is not None
        and source.cancelled_at is not None
        and (bound is None or bound.cancelled_at is not None)
    ):
        if session.get("payment_status") != "paid":
            return source
        evidence = bound
        if evidence is None and source.stripe_session_id in {None, session_id}:
            evidence = source
        if evidence is None:
            evidence = PaymentOrder(
                tenant_id=source.tenant_id,
                applicant_user_id=source.applicant_user_id,
                plan_code=source.plan_code,
                period=source.period,
                link_id=stripe_id(session.get("payment_link")),
                amount=session["amount_total"],
                currency=session["currency"],
                livemode=session["livemode"],
                cancelled_at=source.cancelled_at,
                cancelled_by_admin_id=source.cancelled_by_admin_id,
                cancelled_by_user_id=source.cancelled_by_user_id,
            )
            db.add(evidence)
        evidence.stripe_session_id = session_id
        evidence.payment_intent_id = stripe_id(session.get("payment_intent"))
        evidence.paid_at = evidence.paid_at or utcnow()
        await db.flush()
        await attention(db, evidence, "cancelled_payment")
        return source
    if bound is not None and order is not None and bound.id != order.id:
        if bound.reason != "duplicate_payment":
            await attention(db, order, "reference_mismatch")
        return order
    order = order or bound
    paid = session.get("payment_status") == "paid"
    if order is None:
        if not paid:
            return None
        order = PaymentOrder(
            amount=session["amount_total"],
            currency=session["currency"],
            livemode=session["livemode"],
            stripe_session_id=session_id,
            payment_intent_id=stripe_id(session.get("payment_intent")),
            link_id=stripe_id(session.get("payment_link")),
            status="needs_attention",
            reason="unknown_reference",
            paid_at=utcnow(),
        )
        db.add(order)
        await db.flush()
        await attention(db, order, "unknown_reference")
        return order
    if order.status == "resolved":
        return order
    intent = session.get("payment_intent")
    charge = intent.get("latest_charge") if isinstance(intent, dict) else None
    charge_reason = None
    if isinstance(charge, dict):
        if charge.get("disputed"):
            charge_reason = "disputed"
        elif charge.get("refunded") or charge.get("amount_refunded", 0) > 0:
            charge_reason = "refunded"
    if order.subscription_id is not None:
        if paid and order.stripe_session_id != session_id:
            duplicate = PaymentOrder(
                tenant_id=order.tenant_id,
                applicant_user_id=order.applicant_user_id,
                plan_code=order.plan_code,
                period=order.period,
                amount=session["amount_total"],
                currency=session["currency"],
                livemode=session["livemode"],
                stripe_session_id=session_id,
                payment_intent_id=stripe_id(session.get("payment_intent")),
                link_id=stripe_id(session.get("payment_link")),
                status="needs_attention",
                reason="duplicate_payment",
                paid_at=utcnow(),
            )
            db.add(duplicate)
            await db.flush()
            await attention(db, duplicate, "duplicate_payment")
            await attention(db, order, "duplicate_payment")
        elif charge_reason and order.reason not in {"refunded", "disputed", "duplicate_payment"}:
            await attention(db, order, charge_reason)
        return order
    if order.reason in {"refunded", "disputed", "duplicate_payment"}:
        return order
    if not paid and order.status == "needs_attention":
        return order
    checks = [
        (session.get("client_reference_id") == order.reference, "reference_mismatch"),
        (stripe_id(session.get("payment_link")) == order.link_id, "link_mismatch"),
        (session.get("amount_total") == order.amount, "amount_mismatch"),
        (session.get("currency") == order.currency, "currency_mismatch"),
        (
            session.get("livemode") == order.livemode and session.get("mode") == "payment",
            "mode_mismatch",
        ),
    ]
    if paid:
        order.paid_at = order.paid_at or utcnow()
    for matches, reason in checks:
        if not matches:
            if paid:
                order.stripe_session_id = order.stripe_session_id or session_id
                order.payment_intent_id = stripe_id(session.get("payment_intent"))
                await attention(db, order, reason)
            return order
    order.stripe_session_id = session_id
    order.payment_intent_id = stripe_id(session.get("payment_intent"))
    if not paid:
        if event_type == "checkout.session.async_payment_failed":
            order.status = "failed"
        elif event_type == "checkout.session.expired":
            order.status = "expired"
        elif order.status not in {"failed", "expired"}:
            order.status = "confirming"
        return order
    if charge_reason:
        await attention(db, order, charge_reason)
        return order
    refunded = (
        await db.scalar(
            select(StripeEvent.type)
            .where(
                StripeEvent.type.in_(REFUND_EVENTS),
                StripeEvent.payload["payment_intent"].astext == order.payment_intent_id,
            )
            .limit(1)
        )
        if order.payment_intent_id
        else None
    )
    if refunded:
        await attention(db, order, REFUND_EVENTS[refunded])
        return order
    if order.tenant_id is None:
        await attention(db, order, "unknown_reference")
        return order
    await xact_lock(db, subscription_service.TENANT_LOCK, order.tenant_id)
    now = utcnow()
    try:
        _, plan, sub = await subscription_service.check_plan_rules(
            db, order.tenant_id, order.plan_code, now
        )
    except AppError:
        await attention(db, order, "plan_rules")
        return order
    if subscription_service.is_active(sub, now) and sub.plan_code != plan.code:
        await attention(db, order, "plan_rules")
        return order
    new = await subscription_service.set_subscription(
        db,
        tenant_id=order.tenant_id,
        plan_code=order.plan_code,
        period=order.period,
        starts_at=None,
        ends_at=None,
        source="online_payment",
        admin_id=None,
    )
    order.subscription_id = new.id
    order.status, order.reason, order.activated_at = "activated", None, now
    await record(
        db,
        AuditEvent(
            "system", None, "payment_order.activate", "payment_order", str(order.id), "success"
        ),
    )
    return order


async def attention_for_intent(
    db: AsyncSession, intent_id: str, reason: str, livemode: bool | None
) -> None:
    orders = await payment_repo.by_intent(db, intent_id)
    query = (
        select(StripeInvoice, RecurringSubscription)
        .join(
            RecurringSubscription,
            StripeInvoice.recurring_subscription_id == RecurringSubscription.id,
        )
        .where(StripeInvoice.payment_intent_ids.contains([intent_id]))
        .order_by(RecurringSubscription.id, StripeInvoice.id)
    )
    if livemode is not None:
        orders = [order for order in orders if order.livemode == livemode]
        query = query.where(StripeInvoice.livemode == livemode)
    invoices = (await db.execute(query)).all()
    tenants = {order.tenant_id for order in orders if order.tenant_id is not None}
    tenants.update(relation.tenant_id for _, relation in invoices)
    for tenant_id in sorted(tenants):
        await xact_lock(db, subscription_service.TENANT_LOCK, tenant_id)
    for invoice, relation in invoices:
        relation = await payment_repo.recurring(db, relation.id, lock=True)
        invoice = await payment_repo.invoice_by_stripe(
            db, invoice.stripe_invoice_id, invoice.livemode, lock=True
        )
        invoice.needs_attention, invoice.reason = True, reason
        relation.needs_attention, relation.reason = True, reason
        await record(
            db,
            AuditEvent(
                "system",
                None,
                "stripe_invoice.attention",
                "stripe_invoice",
                str(invoice.id),
                "success",
            ),
        )
    for order in orders:
        order = await payment_repo.order(db, order.id, lock=True)
        await attention(db, order, reason)


async def receive(db: AsyncSession, gateway, event: dict) -> None:
    obj = event.get("data", {}).get("object", {})
    payload = {}
    if event["type"] in INVOICE_EVENTS:
        payload["invoice_id"] = obj["id"]
    elif event["type"] in SUBSCRIPTION_EVENTS:
        payload["subscription_id"] = obj["id"]
    elif event["type"] in SESSION_EVENTS:
        payload["session_id"] = obj["id"]
    elif event["type"] in REFUND_EVENTS:
        payload["payment_intent"] = stripe_id(obj.get("payment_intent"))
        livemode = obj.get("livemode", event.get("livemode"))
        if isinstance(livemode, bool):
            payload["livemode"] = livemode
    await payment_repo.receive_event(
        db, {"id": event["id"], "type": event["type"], "payload": payload}
    )
    await db.commit()
    try:
        receipt = await payment_repo.event(db, event["id"])
        if receipt.processed_at is not None:
            await db.commit()
            return
        from app.services import recurring_payment_service

        if receipt.type in INVOICE_EVENTS:
            await recurring_payment_service.reconcile_invoice(
                db, gateway, receipt.payload["invoice_id"]
            )
        elif receipt.type in SUBSCRIPTION_EVENTS:
            await recurring_payment_service.sync_subscription(
                db, gateway, receipt.payload["subscription_id"]
            )
        elif receipt.type in SESSION_EVENTS:
            session = await gateway.retrieve_session(receipt.payload["session_id"])
            if session.get("mode") == "subscription":
                order = await payment_repo.order_by_reference(
                    db, session.get("client_reference_id")
                )
                if order is not None and order.billing_mode == "subscription":
                    await recurring_payment_service.recover_checkout(db, gateway, order.id)
                    subscription_id = stripe_id(session.get("subscription"))
                    if subscription_id:
                        for invoice in await gateway.list_invoices(subscription_id):
                            await recurring_payment_service.reconcile_invoice(
                                db, gateway, invoice["id"]
                            )
            else:
                await reconcile(db, session, receipt.type)
        elif receipt.type in REFUND_EVENTS and receipt.payload.get("payment_intent"):
            await attention_for_intent(
                db,
                receipt.payload["payment_intent"],
                REFUND_EVENTS[receipt.type],
                receipt.payload.get("livemode"),
            )
        receipt.processed_at, receipt.error_code = utcnow(), None
        await db.commit()
    except AppError:
        await db.rollback()
        receipt = await payment_repo.event(db, event["id"])
        receipt.error_code = "processing_failed"
        await db.commit()
        raise


async def recheck(db: AsyncSession, gateway, admin_id: int, order_id: int) -> PaymentOrder:
    order = await payment_repo.order(db, order_id)
    if order is None:
        raise not_found()
    if order.status == "resolved" and order.cancelled_at is None:
        return order
    if order.billing_mode == "subscription":
        from app.services.recurring_payment_service import recheck_order

        order = await recheck_order(db, gateway, order_id)
        await record(
            db, Actor("admin", admin_id).event("payment_order.recheck", "payment_order", order_id)
        )
        await db.commit()
        return order
    await db.commit()
    sessions = (
        await gateway.find_sessions(order.reference, order.link_id)
        if order.reference and order.link_id
        else []
    )
    if order.stripe_session_id and not any(s["id"] == order.stripe_session_id for s in sessions):
        sessions.append(await gateway.retrieve_session(order.stripe_session_id))
    for session in sorted(sessions, key=lambda value: value["id"]):
        await reconcile(db, session)
        await db.commit()
    order = await payment_repo.order(db, order_id, lock=True)
    await record(
        db, Actor("admin", admin_id).event("payment_order.recheck", "payment_order", order_id)
    )
    await db.commit()
    return order


def cancel_error(reason: str) -> AppError:
    return AppError(409, f"payment_cancel_{reason}", f"payments.cancel_{reason}")


def check_cancel_session(order: PaymentOrder, session: dict, session_id: str) -> None:
    if (
        session.get("id") != session_id
        or session.get("client_reference_id") != order.reference
        or stripe_id(session.get("payment_link")) != order.link_id
        or session.get("mode") != "payment"
        or session.get("livemode") != order.livemode
    ):
        raise cancel_error("unconfirmed")
    if session.get("payment_status") in {"paid", "no_payment_required"}:
        raise cancel_error("not_allowed")
    intent = session.get("payment_intent")
    state = intent.get("status") if isinstance(intent, dict) else None
    if state in {"succeeded", "requires_capture"}:
        raise cancel_error("not_allowed")
    if state == "processing":
        raise cancel_error("processing")
    if session.get("payment_status") != "unpaid" or "payment_intent" not in session:
        raise cancel_error("unconfirmed")
    if intent is not None and (
        not isinstance(intent, dict)
        or not intent.get("id")
        or state
        not in {"requires_payment_method", "requires_confirmation", "requires_action", "canceled"}
    ):
        raise cancel_error("unconfirmed")
    if session.get("status") in {"open", "expired"}:
        return
    if session.get("status") == "complete" and state in {"canceled", "requires_payment_method"}:
        return
    raise cancel_error("unconfirmed")


async def cancel_sessions(gateway: StripeGateway, order: PaymentOrder) -> list[dict]:
    found = await gateway.find_sessions(order.reference, order.link_id)
    ids = {value.get("id") for value in found}
    if any(not isinstance(value, str) or not value for value in ids):
        raise cancel_error("unconfirmed")
    ids.update(order.closed_session_ids)
    if order.stripe_session_id:
        ids.add(order.stripe_session_id)
    sessions = []
    for ident in sorted(ids):
        try:
            session = await gateway.retrieve_session(ident)
        except AppError as exc:
            if exc.status == 404:
                raise cancel_error("unconfirmed") from None
            raise
        check_cancel_session(order, session, ident)
        sessions.append(session)
    return sessions


async def cancel(
    db: AsyncSession,
    gateway: StripeGateway,
    admin_id: int,
    order_id: int,
    *,
    actor: Actor | None = None,
) -> PaymentOrder:
    actor = actor or Actor("admin", admin_id)
    order = await payment_repo.order(db, order_id)
    if order is not None and order.billing_mode == "subscription":
        from app.services.recurring_payment_service import cancel_order

        return await cancel_order(db, gateway, order_id, actor)
    if order is not None and order.tenant_id is not None:
        await xact_lock(db, subscription_service.TENANT_LOCK, order.tenant_id)
    order = await payment_repo.order(db, order_id, lock=True)
    if order is None:
        raise not_found()
    if order.status == "cancelled" and order.cancelled_at is not None:
        return order
    if actor.type == "user":
        from app.services.payment_order_service import customer_actionable

        if not customer_actionable(order):
            raise cancel_error("not_allowed")
    if (
        order.cancelled_at is not None
        or order.paid_at is not None
        or order.subscription_id is not None
        or order.activated_at is not None
        or order.status in {"activated", "resolved"}
        or not order.reference
        or not order.link_id
    ):
        raise cancel_error("not_allowed")
    await db.commit()
    try:
        sessions = await cancel_sessions(gateway, order)
        for session in sessions:
            ident = session["id"]
            if session["status"] == "open":
                try:
                    await gateway.expire_session(ident)
                except AppError as exc:
                    if exc.status != 409:
                        raise
                try:
                    session = await gateway.retrieve_session(ident)
                except AppError as exc:
                    if exc.status == 404:
                        raise cancel_error("unconfirmed") from None
                    raise
                check_cancel_session(order, session, ident)
                if session["status"] != "expired":
                    raise cancel_error("unconfirmed")
            if session["status"] == "expired" and ident not in order.closed_session_ids:
                order.closed_session_ids = [*order.closed_session_ids, ident]
        for session in await cancel_sessions(gateway, order):
            if session["status"] == "open":
                raise cancel_error("unconfirmed")
    except AppError:
        if order.closed_session_ids:
            closed_ids = list(order.closed_session_ids)
            with db.no_autoflush:
                if order.tenant_id is not None:
                    await xact_lock(db, subscription_service.TENANT_LOCK, order.tenant_id)
                order = await payment_repo.order(db, order_id, lock=True)
            order.closed_session_ids = sorted(set(order.closed_session_ids) | set(closed_ids))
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
    closed_ids = list(order.closed_session_ids)
    with db.no_autoflush:
        if order.tenant_id is not None:
            await xact_lock(db, subscription_service.TENANT_LOCK, order.tenant_id)
        order = await payment_repo.order(db, order_id, lock=True)
    order.closed_session_ids = sorted(set(order.closed_session_ids) | set(closed_ids))
    if order.cancelled_at is not None:
        await db.commit()
        return order
    if order.subscription_id is not None or order.paid_at is not None:
        await db.commit()
        raise cancel_error("not_allowed")
    order.status, order.reason = "cancelled", None
    order.cancelled_at = utcnow()
    if actor.type == "user":
        order.cancelled_by_user_id = actor.id
    else:
        order.cancelled_by_admin_id = actor.id
    await record(db, actor.event("payment_order.cancel", "payment_order", order.id))
    await db.commit()
    return order


async def resolve(db: AsyncSession, admin_id: int, order_id: int, note: str | None) -> PaymentOrder:
    clean = (note or "").strip()
    if not clean or len(clean) > 2000:
        raise fields_error(["note"])
    order = await payment_repo.order(db, order_id, lock=True)
    if order is None:
        raise not_found()
    if order.status != "needs_attention":
        raise AppError(409, "payment_not_actionable", "payments.not_actionable")
    order.status, order.resolution_note = "resolved", clean
    order.resolved_at, order.resolved_by_admin_id = utcnow(), admin_id
    await record(
        db, Actor("admin", admin_id).event("payment_order.resolve", "payment_order", order_id)
    )
    await db.commit()
    return order
