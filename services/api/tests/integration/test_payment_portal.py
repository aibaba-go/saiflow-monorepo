import pytest
from sqlalchemy import text

from app.errors import AppError
from tests.integration.tenancy_helpers import add_member, make_role, registered_client, tenant
from tests.integration.test_recurring_invoices import paid_checkout

pytestmark = pytest.mark.integration
BASE = "/api/v1/billing/payments"


async def test_portal_binds_current_tenant_and_mode(api, db, line, mail, caplog):
    fake, owner, org, _, _ = await paid_checkout(api, db, line, mail)
    fake.subscriptions["sub_1"]["status"] = "past_due"
    result = await owner.post(BASE + "/portal", headers=tenant(org))
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    url = result.json()["url"]
    portal = next(request[1] for request in fake.requests if request[0] == "create_portal")
    assert portal["customer_id"] == fake.sessions["cs_1"]["customer"]
    assert portal["configuration_id"] == "bpc_default"
    assert portal["return_url"].endswith("/plans?portal_return=1")
    assert url not in caplog.text
    for table in ("payment_orders", "recurring_subscriptions", "stripe_customers", "audit_log"):
        persisted = await db.scalar(
            text(f"select coalesce(jsonb_agg(to_jsonb(t))::text,'') from {table} t")
        )
        assert url not in persisted
    other, uid = await registered_client(api, line, mail, "portal-other")
    assert (await other.post(BASE + "/portal", headers=tenant(org))).status_code == 404
    role = await make_role(db, org, "No billing", [])
    await add_member(db, org, uid, role)
    assert (await other.post(BASE + "/portal", headers=tenant(org))).status_code == 403
    assert (
        await owner.post(BASE + "/portal", headers={**tenant(org), "X-Requested-With": ""})
    ).status_code == 403
    assert len(fake.portal_sessions) == 1


@pytest.mark.parametrize("field", ["customer", "subscription", "price", "return_url"])
async def test_portal_rejects_client_selected_values(api, db, line, mail, field):
    fake, owner, org, _, _ = await paid_checkout(api, db, line, mail)
    result = await owner.post(BASE + "/portal", headers=tenant(org), json={field: "forged"})
    assert result.status_code == 400
    assert not fake.portal_sessions


@pytest.mark.parametrize("invalid", ["missing", "immediate", "update", "mode"])
async def test_portal_refuses_unready_configuration(api, db, line, mail, invalid):
    fake, owner, org, _, _ = await paid_checkout(api, db, line, mail)
    if invalid == "missing":
        fake.portal_config = {}
    elif invalid == "immediate":
        fake.portal_config["features"]["subscription_cancel"]["mode"] = "immediately"
    elif invalid == "update":
        fake.portal_config["features"]["subscription_update"]["enabled"] = True
    else:
        fake.portal_config["livemode"] = True
    result = await owner.post(BASE + "/portal", headers=tenant(org))
    assert result.status_code == 409, result.text
    assert not fake.portal_sessions


async def test_portal_return_requires_explicit_sync_and_does_not_create_authorization(
    api, db, line, mail
):
    fake, owner, org, _, _ = await paid_checkout(api, db, line, mail)
    before = len(fake.requests)
    for _ in range(2):
        response = await owner.get(BASE + "/subscription", headers=tenant(org))
        assert response.status_code == 200, response.text
        assert response.json()["subscription"]["paid_through"] is None
    assert len(fake.requests) == before
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 0
    )
    for _ in range(2):
        result = await owner.post(BASE + "/subscription/sync", headers=tenant(org))
        assert result.status_code == 200, result.text
        assert result.json()["subscription"]["paid_through"].startswith("2027-01-01")
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )
    assert len(fake.customers) == len(fake.sessions) == 1
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    assert (await owner.post(BASE + "/subscription/sync", headers=tenant(org))).status_code == 503
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )
