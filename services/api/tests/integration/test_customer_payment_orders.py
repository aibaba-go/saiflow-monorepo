import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import text

from app.errors import AppError
from tests.integration.tenancy_helpers import registered_client, tenant
from tests.integration.test_payment_cancellation import snapshot, unpaid
from tests.integration.test_payment_orders import PAYMENTS, create_payment, setup_payment
from tests.integration.test_payment_webhooks import notify, session

pytestmark = pytest.mark.integration


async def test_duplicate_pending_and_concurrent_creation(api, db, line, mail):
    _, owner, _, org, _ = await setup_payment(api, db, line, mail)
    responses = await asyncio.gather(
        *[
            owner.post(
                PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=tenant(org)
            )
            for _ in range(2)
        ]
    )
    assert sorted(r.status_code for r in responses) == [201, 409]
    created = next(r.json()["order"] for r in responses if r.status_code == 201)
    error = next(r.json() for r in responses if r.status_code == 409)
    assert error["code"] == "payment_pending_exists"
    assert error["details"] == {"order_id": created["id"]}
    assert (await db.execute(text("select count(*) from payment_orders"))).scalar_one() == 1


async def test_resume_original_order_and_cancel_source(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(reference)
    before = await snapshot(db)
    resumed = await owner.post(f"{PAYMENTS}/{order['id']}/resume", headers=tenant(org))
    assert resumed.status_code == 200, resumed.text
    body = resumed.json()
    assert body["order"]["id"] == order["id"]
    assert body["order"]["created_at"] == order["created_at"]
    assert body["order"]["status"] == "pending"
    assert parse_qs(urlsplit(body["payment_url"]).query)["client_reference_id"] == [reference]
    assert body["order"]["can_resume"] and body["order"]["can_cancel"]
    cancelled = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert cancelled.status_code == 200, cancelled.text
    result = cancelled.json()
    assert result["status"] == "cancelled" and result["cancellation_source"] == "customer"
    assert "cancelled_by_user_id" not in result and "cancelled_by_admin_id" not in result
    assert fake.sessions["cs_a"]["status"] == "expired"
    assert await snapshot(db) == before
    again = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/cancel")
    assert again.json()["cancelled_by_user_id"] == uid
    assert again.json()["cancelled_by_admin_id"] is None
    assert again.json()["cancelled_at"] == result["cancelled_at"]
    await create_payment(owner, org)


@pytest.mark.parametrize("action", ["resume", "cancel", "recheck"])
async def test_actions_authorize_before_stripe(api, db, line, mail, action):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    other, _ = await registered_client(api, line, mail, "other-orders")
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    assert (await other.post(f"{PAYMENTS}/{order['id']}/{action}")).status_code == 404
    assert (
        await owner.post(
            f"{PAYMENTS}/{order['id']}/{action}",
            headers={**tenant(org), "X-Requested-With": ""},
        )
    ).status_code == 403


@pytest.mark.parametrize(
    "state", ["confirming", "activated", "failed", "expired", "needs_attention", "resolved"]
)
async def test_customer_terminal_states_cannot_resume_or_cancel(api, db, line, mail, state):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    await db.execute(text("update payment_orders set status=:s"), {"s": state})
    await db.commit()
    for action in ("resume", "cancel"):
        result = await owner.post(f"{PAYMENTS}/{order['id']}/{action}", headers=tenant(org))
        assert result.status_code == 409, result.text
    assert fake.expired == []


async def test_expiry_prevents_actions_but_allows_new_order(api, db, line, mail):
    _, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    await db.execute(text("update payment_orders set created_at=now()-interval '24 hours'"))
    await db.commit()
    for action in ("resume", "cancel"):
        assert (
            await owner.post(f"{PAYMENTS}/{order['id']}/{action}", headers=tenant(org))
        ).status_code == 409
    fresh, _ = await create_payment(owner, org)
    assert fresh["id"] != order["id"]


@pytest.mark.parametrize("processing", [False, True])
async def test_resume_detects_paid_or_processing_hidden_bound_session(
    api, db, line, mail, processing
):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_a"] = session(reference, id="cs_a")
    if processing:
        fake.sessions["cs_a"] = {
            **unpaid(reference),
            "payment_intent": {"id": "pi_a", "status": "processing"},
        }
    fake.hidden_sessions.add("cs_a")
    await db.execute(text("update payment_orders set stripe_session_id='cs_a'"))
    await db.commit()
    response = await owner.post(f"{PAYMENTS}/{order['id']}/resume", headers=tenant(org))
    assert response.status_code == 200, response.text
    assert response.json()["payment_url"] is None
    assert response.json()["order"]["status"] == ("confirming" if processing else "activated")


async def test_explicit_recheck_once_and_passive_read_only(api, db, line, mail):
    fake, owner, uid, org, _ = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_a"] = session(reference, id="cs_a")
    assert (await owner.get(PAYMENTS, headers=tenant(org))).json()[0]["status"] == "pending"
    for _ in range(2):
        response = await owner.post(f"{PAYMENTS}/{order['id']}/recheck", headers=tenant(org))
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "activated"
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 1
    actors = (
        await db.execute(
            text("select actor_type,actor_id from audit_log where action='payment_order.recheck'")
        )
    ).all()
    assert actors == [("user", str(uid)), ("user", str(uid))]


async def test_customer_partial_failure_and_late_paid_evidence(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(reference)
    fake.sessions["cs_b"] = unpaid(reference, "cs_b")
    fake.expire_failures["cs_b"] = AppError(503, "payments_unavailable", "payments.unavailable")
    result = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert result.status_code == 503
    assert (await owner.get(PAYMENTS, headers=tenant(org))).json()[0]["status"] == "pending"
    failed = (
        await db.execute(
            text(
                "select actor_type,actor_id,result from audit_log "
                "where action='payment_order.cancel_failed'"
            )
        )
    ).one()
    assert failed == ("user", str(uid), "failure")
    fake.expire_failures.clear()
    result = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert result.status_code == 200, result.text
    fake.sessions["cs_paid"] = session(reference, id="cs_paid")
    assert (await notify(api, session_id="cs_paid")).status_code == 200
    records = (await admin.get("/api/v1/admin/payment-orders")).json()
    assert records[0]["status"] == "needs_attention"
    assert records[0]["cancellation_source"] == "customer"
    assert records[0]["cancelled_by_user_id"] == uid
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 0


async def test_resume_rejects_changed_snapshot_but_uses_original_replaced_link(api, db, line, mail):
    from tests.integration.fake_stripe import TEST_URL

    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.add_link(TEST_URL.replace("aVa01", "aVa02"))
    response = await admin.put(
        "/api/v1/admin/plans/starter/payment-links/month",
        json={"url": TEST_URL.replace("aVa01", "aVa02")},
    )
    assert response.status_code == 200
    resumed = await owner.post(f"{PAYMENTS}/{order['id']}/resume", headers=tenant(org))
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["payment_url"].startswith(TEST_URL + "?")
    fake.links[TEST_URL]["line_items"]["data"][0]["price"]["unit_amount"] += 1
    assert (
        await owner.post(f"{PAYMENTS}/{order['id']}/resume", headers=tenant(org))
    ).status_code == 409
