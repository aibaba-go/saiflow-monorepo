import asyncio

import pytest
from sqlalchemy import text

from tests.integration.fake_stripe import create_legacy_payment
from tests.integration.tenancy_helpers import tenant
from tests.integration.test_payment_orders import PAYMENTS, create_payment, setup_payment
from tests.integration.test_payment_webhooks import notify, session
from tests.integration.test_recurring_invoices import paid_checkout

pytestmark = pytest.mark.integration


async def test_unpaid_recurring_cancel_closes_original_session(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    result = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert result.status_code == 200, result.text
    assert result.json()["cancellation_source"] == "customer"
    assert fake.sessions["cs_1"]["status"] == "expired"
    assert await db.scalar(text("select blocking from recurring_subscriptions")) is False
    again = await admin.post(f"/api/v1/admin/payment-orders/{order['id']}/cancel")
    assert again.json()["cancelled_by_user_id"] == uid
    assert again.json()["cancelled_by_admin_id"] is None


async def test_final_cancel_read_must_preserve_customer_binding(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    retrieve = fake.retrieve_session
    calls = 0

    async def changed_binding(ident):
        nonlocal calls
        calls += 1
        result = await retrieve(ident)
        if calls == 2:
            result["customer"] = "cus_other"
        return result

    fake.retrieve_session = changed_binding
    response = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert response.status_code == 409
    assert (
        await db.scalar(
            text("select cancelled_at from payment_orders where id=:id"), {"id": order["id"]}
        )
        is None
    )
    assert await db.scalar(text("select blocking from recurring_subscriptions")) is True


async def test_partial_recurring_close_failure_keeps_evidence_and_audit(api, db, line, mail):
    from app.errors import AppError

    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    retrieve = fake.retrieve_session
    calls = 0

    async def fail_final_read(ident):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise AppError(503, "payments_unavailable", "payments.unavailable")
        return await retrieve(ident)

    fake.retrieve_session = fail_final_read
    response = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert response.status_code == 503
    assert fake.sessions["cs_1"]["status"] == "expired"
    assert (
        await db.scalar(
            text("select cancelled_at from payment_orders where id=:id"), {"id": order["id"]}
        )
        is None
    )
    assert await db.scalar(
        text("select closed_session_ids from payment_orders where id=:id"), {"id": order["id"]}
    ) == ["cs_1"]
    assert (
        await db.scalar(
            text("select count(*) from audit_log where action='payment_order.cancel_failed'")
        )
        == 1
    )


async def test_paid_recurring_order_cannot_cancel_unpaid_order(api, db, line, mail):
    fake, owner, org, _, order = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    result = await owner.post(f"{PAYMENTS}/{order['id']}/cancel", headers=tenant(org))
    assert result.status_code == 409
    assert fake.subscriptions["sub_1"]["status"] == "active"
    assert not any(request[0] == "cancel_unpaid_subscription" for request in fake.requests)


async def test_legacy_resume_is_denied_but_late_payment_keeps_old_rules(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, reference = await create_legacy_payment(owner, org)
    result = await owner.post(f"{PAYMENTS}/{order['id']}/resume", headers=tenant(org))
    assert result.status_code == 409
    assert len(fake.customers) == len(fake.subscriptions) == 0
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )


async def test_cancel_and_resume_never_create_second_session(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    results = await asyncio.gather(
        *[
            owner.post(f"{PAYMENTS}/{order['id']}/{action}", headers=tenant(org))
            for action in ("cancel", "resume")
        ]
    )
    assert all(result.status_code in {200, 409} for result in results)
    assert len(fake.sessions) == 1
    assert fake.sessions["cs_1"]["status"] == "expired"
