import pytest

from tests.integration.fake_stripe import TEST_URL, install_stripe
from tests.integration.tenancy_helpers import admin_client, registered_client

pytestmark = pytest.mark.integration
BASE = "/api/v1/admin"


async def test_shared_test_link_and_clear(api, db):
    fake = install_stripe(api)
    admin = await admin_client(api, db)
    for code, period in [("kinder", "year"), ("starter", "month"), ("starter", "year")]:
        fake.add_link(period=period)
        result = await admin.put(
            f"{BASE}/plans/{code}/payment-links/{period}", json={"url": TEST_URL}
        )
        assert result.status_code == 200, result.text
        assert result.json()["link"]["amount"] == 2000
        assert result.json()["link"]["livemode"] is False
        assert result.json()["link"]["return_url_ok"] is False
    config = (await admin.get(f"{BASE}/payment-links")).json()
    assert config["configured"] and len(config["links"]) == 3
    fake.links[TEST_URL]["after_completion"] = {
        "type": "redirect",
        "redirect": {"url": "https://test/billing/return?session_id={CHECKOUT_SESSION_ID}"},
    }
    result = await admin.put(f"{BASE}/plans/kinder/payment-links/year", json={"url": TEST_URL})
    assert result.json()["link"]["return_url_ok"] is True
    result = await admin.put(f"{BASE}/plans/kinder/payment-links/year", json={"url": None})
    assert result.status_code == 200 and result.json()["link"] is None
    assert len((await admin.get(f"{BASE}/payment-links")).json()["links"]) == 2


async def test_save_sandbox_link_with_null_adjustable_quantity(api, db):
    fake = install_stripe(api)
    link = fake.add_link(amount=88800, currency="thb", period="year")
    link["line_items"]["data"][0]["adjustable_quantity"] = None
    admin = await admin_client(api, db)

    response = await admin.put(f"{BASE}/plans/kinder/payment-links/year", json={"url": TEST_URL})

    assert response.status_code == 200, response.text
    [saved] = (await admin.get(f"{BASE}/payment-links")).json()["links"]
    assert (saved["plan_code"], saved["period"]) == ("kinder", "year")
    assert (saved["amount"], saved["currency"], saved["livemode"]) == (88800, "thb", False)


async def test_live_price_and_invalid_links(api, db):
    fake = install_stripe(api)
    admin = await admin_client(api, db)
    link = fake.add_link(amount=59900, currency="thb", livemode=True)
    path = f"{BASE}/plans/starter/payment-links/month"
    assert (await admin.put(path, json={"url": TEST_URL})).status_code == 200
    result = await admin.put(f"{BASE}/plans/starter/payment-links/year", json={"url": TEST_URL})
    assert result.status_code == 400 and result.json()["fields"] == ["url"]
    for mutate in [
        lambda link: link.update(active=False),
        lambda link: link["line_items"]["data"][0]["price"].update(type="one_time"),
        lambda link: link["line_items"]["data"][0].update(quantity=2),
        lambda link: link["line_items"].update(has_more=True),
        lambda link: link["line_items"]["data"][0].update(adjustable_quantity={"enabled": True}),
    ]:
        link = fake.add_link(amount=59900, currency="thb", livemode=True)
        mutate(link)
        result = await admin.put(path, json={"url": TEST_URL})
        assert result.status_code == 400 and result.json()["fields"] == ["url"], result.text
    fake.links.clear()
    missing = await admin.put(path, json={"url": TEST_URL})
    assert missing.status_code == 400 and missing.json()["fields"] == ["url"]
    config = (await admin.get(f"{BASE}/payment-links")).json()
    assert len(config["links"]) == 1 and config["links"][0]["amount"] == 59900


async def test_admin_only_and_missing_configuration(api, db, line, mail):
    user, _ = await registered_client(api, line, mail, "payer")
    result = await user.put(f"{BASE}/plans/kinder/payment-links/year", json={"url": TEST_URL})
    assert result.status_code == 401
    admin = await admin_client(api, db)
    result = await admin.put(f"{BASE}/plans/kinder/payment-links/year", json={"url": TEST_URL})
    assert result.status_code == 503 and result.json()["code"] == "payments_not_configured"
    config = (await admin.get(f"{BASE}/payment-links")).json()
    assert config["configured"] is False
    catalog = (await user.get("/api/v1/billing/plans")).json()
    assert all(plan["payments"] == [] for plan in catalog)
    assert (
        await user.post("/api/v1/billing/payments", json={"plan_code": "kinder", "period": "year"})
    ).status_code == 503
    assert (await api.post("/api/v1/payments/stripe/webhook", json={})).status_code == 503
    assert (
        await user.post(
            "/api/v1/billing/applications", json={"plan_code": "kinder", "period": "month"}
        )
    ).status_code == 201
