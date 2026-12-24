from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from tests.integration.tenancy_helpers import registered_client, tenant
from tests.integration.test_payment_webhooks import notify
from tests.integration.test_recurring_invoices import paid_checkout
from tests.integration.test_subscription_expiry import seed, url

pytestmark = pytest.mark.integration
BASE = "/api/v1/billing/payments"


async def test_cancelled_renewal_preserves_longer_coverage(api, db, line, mail, monkeypatch):
    fake, owner, org, admin, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    await seed(db, org, "2026-12-01T00:00Z", "2027-07-01T00:00Z")
    fake.subscriptions["sub_1"]["cancel_at_period_end"] = True
    assert (await owner.post(BASE + "/subscription/sync", headers=tenant(org))).status_code == 200
    monkeypatch.setattr(
        "app.services.subscription_service.utcnow", lambda: datetime(2026, 12, 15, tzinfo=UTC)
    )
    result = await owner.get(BASE + "/subscription", headers=tenant(org))
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["subscription"]["paid_through"].startswith("2027-01-01")
    assert body["subscription"]["cancel_at_period_end"] is True
    assert body["subscription"]["next_charge_at"] is None
    assert body["subscription"]["blocking"] is True
    assert body["final_ends_at"].startswith("2027-07-01")
    assert "stripe_subscription_id" not in body["subscription"]
    invoices = (await owner.get(BASE + "/invoices", headers=tenant(org))).json()
    assert len(invoices) == 1 and invoices[0]["subscription_id"]
    assert "stripe_invoice_id" not in invoices[0]
    admin_rows = (
        await admin.get("/api/v1/admin/payment-subscriptions", params={"tenant_id": org})
    ).json()
    assert admin_rows[0]["stripe_subscription_id"] == "sub_1"
    assert (await admin.get("/api/v1/admin/payment-invoices")).json()[0][
        "stripe_invoice_id"
    ] == "in_1"


async def test_catalog_change_does_not_mutate_authorized_price(api, db, line, mail):
    fake, owner, org, admin, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    assert (
        await admin.patch("/api/v1/admin/plans/starter", json={"monthly_price": "650"})
    ).status_code == 200
    assert (
        await admin.put("/api/v1/admin/plans/starter/payment-links/month", json={"url": None})
    ).status_code == 200
    original = api.app.state.settings
    api.app.state.settings = original.model_copy(update={"stripe_secret_key": SecretStr("")})
    try:
        before = len(fake.requests)
        for _ in range(2):
            result = await owner.get(BASE + "/subscription", headers=tenant(org))
            assert result.status_code == 200, result.text
            assert result.json()["subscription"]["amount"] == 2000
            assert result.json()["subscription"]["currency"] == "usd"
            assert result.json()["portal_ready"] is False
        assert len(fake.requests) == before
        assert (
            await db.scalar(
                text("select count(*) from subscriptions where tenant_id=:t"), {"t": org}
            )
            == 1
        )
    finally:
        api.app.state.settings = original
    other, _ = await registered_client(api, line, mail, "invoice-other")
    assert (await other.get(BASE + "/invoices", headers=tenant(org))).status_code == 404


async def test_portal_outage_is_service_failure_and_history_remains_readable(api, db, line, mail):
    from app.errors import AppError

    fake, owner, org, _, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    result = await owner.post(BASE + "/portal", headers=tenant(org))
    assert result.status_code == 503 and result.json()["code"] == "payments_unavailable"
    history = await owner.get(BASE + "/subscription", headers=tenant(org))
    assert history.status_code == 200 and history.json()["portal_ready"] is False
    assert history.json()["subscription"]["paid_through"] is not None


async def test_invoice_linked_entitlement_cannot_be_edited(api, db, line, mail):
    _, _, org, admin, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    current = await admin.get(url(org))
    assert current.status_code == 200, current.text
    body = current.json()
    assert body["editable"] is False and body["reason"] == "stripe_period_managed"
    response = await admin.put(
        url(org),
        json={
            "expected_subscription_id": body["subscription_id"],
            "expected_ends_at": body["final_ends_at"],
            "ends_at": "2027-02-01T00:00Z",
        },
    )
    assert response.status_code == 409 and response.json()["code"] == "stripe_period_managed"
    assert (await admin.get(url(org))).json() == body
