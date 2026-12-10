import asyncio
import hashlib
import hmac
import json
import time

import pytest
from sqlalchemy import text

from tests.integration.tenancy_helpers import tenant
from tests.integration.test_payment_orders import create_payment, setup_payment

pytestmark = pytest.mark.integration
HOOK = "/api/v1/payments/stripe/webhook"


def session(reference, **changes):
    return {
        "id": "cs_paid",
        "client_reference_id": reference,
        "payment_link": "plink_1",
        "payment_status": "paid",
        "amount_total": 2000,
        "currency": "usd",
        "livemode": False,
        "payment_intent": "pi_paid",
        "mode": "payment",
        **changes,
    }


async def notify(
    api,
    event_id="evt_paid",
    event_type="checkout.session.completed",
    session_id="cs_paid",
    **changes,
):
    body = json.dumps(
        {"id": event_id, "type": event_type, "data": {"object": {"id": session_id, **changes}}}
    ).encode()
    timestamp = int(time.time())
    sig = hmac.new(b"whsec_test", str(timestamp).encode() + b"." + body, hashlib.sha256).hexdigest()
    return await api.post(
        HOOK,
        content=body,
        headers={"Stripe-Signature": f"t={timestamp},v1={sig}", "X-Requested-With": ""},
    )


async def test_paid_and_duplicate_and_late_expiry(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    assert (await notify(api)).status_code == 200
    assert (
        await notify(api, "evt_async", "checkout.session.async_payment_succeeded")
    ).status_code == 200
    fake.sessions["cs_paid"]["payment_status"] = "unpaid"
    assert (await notify(api, "evt_expired", "checkout.session.expired")).status_code == 200
    [record] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert record["status"] == "activated" and record["subscription_ends_at"] is not None
    from datetime import datetime

    from app.billing_time import add_months

    assert datetime.fromisoformat(record["subscription_ends_at"]) == add_months(
        datetime.fromisoformat(record["subscription_starts_at"]), 1
    )
    rows = (
        await db.execute(
            text("select source, set_by_admin_id from subscriptions where tenant_id=:t"), {"t": org}
        )
    ).all()
    assert [tuple(row) for row in rows] == [("online_payment", None)]
    audit = (
        await db.execute(
            text(
                "select action, actor_type from audit_log where action in "
                "('payment_link.configure','payment_order.create','payment_order.activate') "
                "order by id"
            )
        )
    ).all()
    assert [tuple(row) for row in audit] == [
        ("payment_link.configure", "admin"),
        ("payment_order.create", "user"),
        ("payment_order.activate", "system"),
    ]
    audit_payload = str((await db.execute(text("select to_jsonb(audit_log) from audit_log"))).all())
    config_response = await admin.get("/api/v1/admin/payment-links")
    for secret in ("sk_test_placeholder", "whsec_test"):
        assert secret not in audit_payload and secret not in config_response.text


async def test_delayed_and_signature_failure(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference, payment_status="unpaid")
    bad = await api.post(HOOK, json={"id": "fake"}, headers={"Stripe-Signature": "invalid"})
    assert bad.status_code == 400
    assert (await db.execute(text("select count(*) from stripe_events"))).scalar_one() == 0
    assert (await notify(api)).status_code == 200
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "status"
    ] == "confirming"
    fake.sessions["cs_paid"]["payment_status"] = "paid"
    assert (
        await notify(api, "evt_async", "checkout.session.async_payment_succeeded")
    ).status_code == 200
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "status"
    ] == "activated"


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"amount_total": 1}, "amount_mismatch"),
        ({"currency": "thb"}, "currency_mismatch"),
        ({"livemode": True}, "mode_mismatch"),
        ({"payment_link": "plink_wrong"}, "link_mismatch"),
    ],
)
async def test_mismatch_never_activates(api, db, line, mail, changes, reason):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference, **changes)
    assert (await notify(api)).status_code == 200
    [record] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert record["status"] == "needs_attention" and record["reason"] == reason
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 0


async def test_rule_change_unknown_and_refund(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    await admin.put(
        f"/api/v1/admin/tenants/{org}/subscription",
        json={"plan_code": "intermediate", "period": "month"},
    )
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "reason"
    ] == "plan_rules"
    fake.sessions["cs_unknown"] = session(None, id="cs_unknown", payment_intent="pi_unknown")
    assert (await notify(api, "evt_unknown", session_id="cs_unknown")).status_code == 200
    records = (
        await admin.get("/api/v1/admin/payment-orders", params={"status": "needs_attention"})
    ).json()
    assert len(records) == 2 and records[0]["tenant_id"] is None
    assert (
        await notify(api, "evt_refund", "charge.refunded", "ch_paid", payment_intent="pi_paid")
    ).status_code == 200
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1


async def test_recheck_concurrent_resolve_and_retry(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    results = await asyncio.gather(
        notify(api), admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    )
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1
    await notify(api, "evt_refund", "charge.refunded", "ch_paid", payment_intent="pi_paid")
    path = f"/api/v1/admin/payment-orders/{order['id']}/resolve"
    assert (await admin.post(path, json={})).status_code == 400
    result = await admin.post(path, json={"note": "Refunded in Stripe"})
    assert result.status_code == 200 and result.json()["status"] == "resolved"
    assert (await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")).json()[
        "status"
    ] == "resolved"
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1


async def test_duplicate_paid_sessions_are_retained_without_double_activation(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    await notify(api)
    fake.sessions["cs_second"] = session(reference, id="cs_second", payment_intent="pi_second")
    await notify(api, "evt_second", session_id="cs_second")
    records = (await admin.get("/api/v1/admin/payment-orders")).json()
    assert {record["stripe_session_id"] for record in records} == {"cs_paid", "cs_second"}
    assert all(record["reason"] == "duplicate_payment" for record in records)
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1
    await notify(api, "evt_second_retry", session_id="cs_second")
    assert len((await admin.get("/api/v1/admin/payment-orders")).json()) == 2


async def test_recheck_discovers_paid_session_after_unpaid_session(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference, payment_status="unpaid")
    await notify(api)
    fake.sessions["cs_second"] = session(reference, id="cs_second", payment_intent="pi_second")
    response = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    assert response.status_code == 200 and response.json()["status"] == "activated"
    repeat = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    assert repeat.status_code == 200 and repeat.json()["status"] == "activated"
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )


async def test_same_plan_year_renewal_and_refund_before_payment(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    from tests.integration.fake_stripe import TEST_URL

    await admin.put("/api/v1/admin/plans/starter/payment-links/year", json={"url": TEST_URL})
    before = (
        await admin.put(
            f"/api/v1/admin/tenants/{org}/subscription",
            json={"plan_code": "starter", "period": "month"},
        )
    ).json()
    response = await owner.post(
        "/api/v1/billing/payments",
        headers=tenant(org),
        json={"plan_code": "starter", "period": "year"},
    )
    from urllib.parse import parse_qs, urlsplit

    ref = parse_qs(urlsplit(response.json()["payment_url"]).query)["client_reference_id"][0]
    fake.sessions["cs_paid"] = session(ref)
    await notify(api)
    renewed = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0]
    assert (
        renewed["status"] == "activated" and renewed["subscription_starts_at"] == before["ends_at"]
    )
    assert int(renewed["subscription_ends_at"][:4]) == int(before["ends_at"][:4]) + 1
    order, reference = await create_payment(owner, org)
    await notify(api, "evt_early_refund", "charge.refunded", "ch_early", payment_intent="pi_early")
    fake.sessions["cs_early"] = session(reference, id="cs_early", payment_intent="pi_early")
    await notify(api, "evt_early_paid", session_id="cs_early")
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "reason"
    ] == "refunded"


async def test_multi_session_recheck_does_not_deadlock_webhook(api, db, line, mail, monkeypatch):
    from app.services import payment_webhook_service as service

    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_a"] = session(reference, id="cs_a", payment_status="unpaid")
    fake.sessions["cs_b"] = session(reference, id="cs_b", payment_intent="pi_b")
    b_locked, a_order_locked = asyncio.Event(), asyncio.Event()
    original_lock = service.xact_lock
    original_lookup = service.payment_repo.order_by_reference
    b_ident = int.from_bytes(hashlib.sha256(b"cs_b").digest()[:6], "big")
    from contextvars import ContextVar

    operation = ContextVar("payment-operation", default="recheck")

    async def lock(db, namespace, ident):
        await original_lock(db, namespace, ident)
        if namespace == service.SESSION_LOCK and ident == b_ident:
            if operation.get() == "notify":
                b_locked.set()
                await a_order_locked.wait()

    async def lookup(db, value, *, lock=False):
        result = await original_lookup(db, value, lock=lock)
        if lock and operation.get() == "recheck":
            a_order_locked.set()
        return result

    monkeypatch.setattr(service, "xact_lock", lock)
    monkeypatch.setattr(service.payment_repo, "order_by_reference", lookup)

    async def deliver():
        operation.set("notify")
        return await notify(api, "evt_b", session_id="cs_b")

    notification = asyncio.create_task(deliver())
    await asyncio.wait_for(b_locked.wait(), 5)
    recheck = asyncio.create_task(admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck"))
    responses = await asyncio.wait_for(asyncio.gather(notification, recheck), 10)
    assert all(response.status_code == 200 for response in responses)
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )


async def test_expired_personal_kinder_year_activation(api, db, line, mail):
    from tests.integration.fake_stripe import TEST_URL, install_stripe
    from tests.integration.tenancy_helpers import admin_client, registered_client

    fake = install_stripe(api)
    user, _ = await registered_client(api, line, mail, "personal-payment")
    admin = await admin_client(api, db)
    assert (
        await admin.put("/api/v1/admin/plans/kinder/payment-links/year", json={"url": TEST_URL})
    ).status_code == 200
    await db.execute(
        text(
            "update subscriptions set starts_at=starts_at-interval '2 years', "
            "ends_at=ends_at-interval '2 years'"
        )
    )
    await db.commit()
    result = await user.post(
        "/api/v1/billing/payments", json={"plan_code": "kinder", "period": "year"}
    )
    assert result.status_code == 201
    from urllib.parse import parse_qs, urlsplit

    reference = parse_qs(urlsplit(result.json()["payment_url"]).query)["client_reference_id"][0]
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    [order] = (await user.get("/api/v1/billing/payments")).json()
    assert order["status"] == "activated" and order["plan_code"] == "kinder"
    from datetime import datetime

    from app.billing_time import add_months

    starts_at = datetime.fromisoformat(order["subscription_starts_at"])
    ends_at = datetime.fromisoformat(order["subscription_ends_at"])
    assert ends_at == add_months(starts_at, 12)


@pytest.mark.parametrize(
    "event_type,expected",
    [
        ("checkout.session.async_payment_failed", "failed"),
        ("checkout.session.expired", "expired"),
    ],
)
async def test_unpaid_terminal_event_and_late_payment(api, db, line, mail, event_type, expected):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    _, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference, payment_status="unpaid")
    assert (await notify(api, "evt_terminal", event_type)).status_code == 200
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "status"
    ] == expected
    fake.sessions["cs_paid"]["payment_status"] = "paid"
    assert (await notify(api, "evt_late")).status_code == 200
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[0][
        "status"
    ] == "activated"


@pytest.mark.parametrize(
    "event_type,reason", [("charge.refunded", "refunded"), ("charge.dispute.created", "disputed")]
)
async def test_partial_refund_and_dispute_preserve_subscription(
    api, db, line, mail, event_type, reason
):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    _, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    assert (
        await notify(
            api, "evt_manual", event_type, "ch_paid", payment_intent="pi_paid", amount_refunded=100
        )
    ).status_code == 200
    [order] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert order["status"] == "needs_attention" and order["reason"] == reason
    assert order["subscription_id"] is not None
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )


async def test_database_failure_rolls_back_activation_but_keeps_receipt(
    api, db, line, mail, monkeypatch
):
    from app.services import subscription_service

    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    _, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    original = subscription_service.set_subscription

    async def fail_after_insert(db, **kwargs):
        await original(db, **kwargs)
        await db.execute(text("select 1/0"))

    with monkeypatch.context() as patch:
        patch.setattr(subscription_service, "set_subscription", fail_after_insert)
        assert (await notify(api)).status_code == 500
    assert await db.scalar(text("select count(*) from stripe_events")) == 1
    assert await db.scalar(text("select processed_at from stripe_events")) is None
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 0
    )
    assert (await notify(api)).status_code == 200
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )


@pytest.mark.parametrize(
    "charge,issue",
    [
        ({"refunded": True}, "refunded"),
        ({"amount_refunded": 100}, "refunded"),
        ({"disputed": True}, "disputed"),
    ],
)
@pytest.mark.parametrize("activated", [False, True])
async def test_recheck_detects_lost_refund_or_dispute_notification(
    api, db, line, mail, charge, issue, activated
):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    if activated:
        assert (await notify(api)).status_code == 200
    fake.sessions["cs_paid"]["payment_intent"] = {
        "id": "pi_paid",
        "latest_charge": {"id": "ch_paid", **charge},
    }
    response = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    assert response.status_code == 200
    assert response.json()["status"] == "needs_attention"
    assert response.json()["reason"] == issue
    assert await db.scalar(
        text("select count(*) from subscriptions where tenant_id=:t"), {"t": org}
    ) == int(activated)


async def mark_cancelled(db, order_id):
    await db.execute(
        text(
            "UPDATE payment_orders SET status='cancelled',cancelled_at=now(),"
            "cancelled_by_admin_id=(SELECT id FROM admin_accounts LIMIT 1) WHERE id=:id"
        ),
        {"id": order_id},
    )
    await db.commit()
    return (
        await db.execute(
            text("SELECT cancelled_at,cancelled_by_admin_id FROM payment_orders WHERE id=:id"),
            {"id": order_id},
        )
    ).one()


@pytest.mark.parametrize(
    "event_type",
    [
        "checkout.session.completed",
        "checkout.session.async_payment_failed",
        "checkout.session.expired",
        "recheck",
    ],
)
async def test_cancelled_unpaid_events_remain_terminal(api, db, line, mail, event_type):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    metadata = await mark_cancelled(db, order["id"])
    fake.sessions["cs_paid"] = session(reference, payment_status="unpaid")
    response = (
        await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
        if event_type == "recheck"
        else await notify(api, event_type=event_type)
    )
    assert response.status_code == 200
    [record] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert record["status"] == "cancelled"
    assert (
        await db.execute(
            text("SELECT cancelled_at,cancelled_by_admin_id FROM payment_orders WHERE id=:id"),
            {"id": order["id"]},
        )
    ).one() == metadata
    assert (
        await db.scalar(text("SELECT count(*) FROM subscriptions WHERE tenant_id=:t"), {"t": org})
        == 0
    )


@pytest.mark.parametrize("source", ["webhook", "recheck"])
async def test_cancelled_late_paid_is_manual(api, db, line, mail, source):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    metadata = await mark_cancelled(db, order["id"])
    before = (await db.execute(text("SELECT to_jsonb(subscriptions) FROM subscriptions"))).all()
    fake.sessions["cs_paid"] = session(reference)
    response = (
        await notify(api)
        if source == "webhook"
        else await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    )
    assert response.status_code == 200
    [record] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert record["status"] == "needs_attention" and record["reason"] == "cancelled_payment"
    assert record["payment_intent_id"] == "pi_paid" and record["paid_at"] is not None
    assert record["subscription_id"] is None and record["activated_at"] is None
    assert (
        await db.execute(text("SELECT to_jsonb(subscriptions) FROM subscriptions"))
    ).all() == before
    assert (
        await db.execute(
            text("SELECT cancelled_at,cancelled_by_admin_id FROM payment_orders WHERE id=:id"),
            {"id": order["id"]},
        )
    ).one() == metadata


async def test_cancelled_multiple_paid_sessions_preserve_evidence(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    metadata = await mark_cancelled(db, order["id"])
    fake.sessions["cs_paid"] = session(reference)
    fake.sessions["cs_second"] = session(reference, id="cs_second", payment_intent="pi_second")
    for ident in ("cs_paid", "cs_second", "cs_paid", "cs_second"):
        assert (
            await notify(api, f"evt_{ident}_{time.time_ns()}", session_id=ident)
        ).status_code == 200
    rows = (
        await db.execute(
            text(
                "SELECT stripe_session_id,payment_intent_id,status,reason,"
                "cancelled_at,cancelled_by_admin_id "
                "FROM payment_orders ORDER BY id"
            )
        )
    ).all()
    assert [(r[0], r[1]) for r in rows] == [("cs_paid", "pi_paid"), ("cs_second", "pi_second")]
    assert all(
        r[2:4] == ("needs_attention", "cancelled_payment") and r[4:] == metadata for r in rows
    )
    assert (
        await db.scalar(text("SELECT count(*) FROM subscriptions WHERE tenant_id=:t"), {"t": org})
        == 0
    )
    assert (
        await db.scalar(
            text("SELECT count(*) FROM audit_log WHERE action='payment_order.attention'")
        )
        == 2
    )


async def test_resolved_cancelled_payment_never_activates(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    await mark_cancelled(db, order["id"])
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    resolved = await admin.post(
        f"/api/v1/admin/payment-orders/{order['id']}/resolve", json={"note": "Checked"}
    )
    assert resolved.status_code == 200
    fake.sessions["cs_second"] = session(reference, id="cs_second", payment_intent="pi_second")
    response = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/recheck")
    assert response.status_code == 200 and response.json()["status"] == "resolved"
    assert (await notify(api, "evt_repeat")).status_code == 200
    rows = (
        await db.execute(text("SELECT status,payment_intent_id FROM payment_orders ORDER BY id"))
    ).all()
    assert rows == [("resolved", "pi_paid"), ("needs_attention", "pi_second")]
    assert (
        await db.scalar(text("SELECT count(*) FROM subscriptions WHERE tenant_id=:t"), {"t": org})
        == 0
    )


@pytest.mark.parametrize("event_type", ["charge.refunded", "charge.dispute.created"])
async def test_cancelled_payment_refund_keeps_cancellation_reason(api, db, line, mail, event_type):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    metadata = await mark_cancelled(db, order["id"])
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    assert (
        await notify(api, "evt_refund", event_type, "ch_paid", payment_intent="pi_paid")
    ).status_code == 200
    row = (
        await db.execute(
            text(
                "SELECT status,reason,cancelled_at,cancelled_by_admin_id "
                "FROM payment_orders WHERE id=:id"
            ),
            {"id": order["id"]},
        )
    ).one()
    assert row[:2] == ("needs_attention", "cancelled_payment") and row[2:] == metadata
    assert (
        await db.scalar(
            text("SELECT count(*) FROM audit_log WHERE action='payment_order.attention'")
        )
        == 1
    )


async def test_processing_failure_keeps_receipt(api, db, line, mail):
    from app.errors import AppError

    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    assert (await notify(api)).status_code == 503
    assert (
        await db.execute(text("select processed_at from stripe_events where id='evt_paid'"))
    ).scalar_one() is None
    fake.fail_with = None
    assert (await notify(api)).status_code == 200
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1
