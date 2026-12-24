import pytest
from sqlalchemy import text

from app.errors import AppError
from tests.integration.fake_stripe import TEST_URL, install_stripe
from tests.integration.tenancy_helpers import approved_org, registered_client, tenant

pytestmark = pytest.mark.integration
PAYMENTS = "/api/v1/billing/payments"


async def setup_payment(api, db, line, mail):
    fake = install_stripe(api)
    owner, uid, org, admin = await approved_org(api, db, line, mail)
    response = await admin.put(
        "/api/v1/admin/plans/starter/payment-links/month", json={"url": TEST_URL}
    )
    assert response.status_code == 200, response.text
    return fake, owner, uid, org, admin


async def create_payment(owner, org):
    result = await owner.post(
        PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=tenant(org)
    )
    assert result.status_code == 201, result.text
    body = result.json()
    reference = owner.app.state.stripe_gateway.sessions[body["order"]["stripe_session_id"]][
        "client_reference_id"
    ]
    return body["order"], reference


async def test_unpriced_period_cannot_create_payment_with_test_link(api, db, line, mail):
    _, owner, _, org, admin = await setup_payment(api, db, line, mail)
    assert (
        await admin.patch("/api/v1/admin/plans/starter", json={"monthly_price": None})
    ).status_code == 200
    headers = tenant(org)
    result = await owner.post(
        PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=headers
    )
    assert result.status_code == 409 and result.json()["code"] == "payment_unavailable"
    catalog = (await owner.get("/api/v1/billing/plans", headers=headers)).json()
    assert next(plan for plan in catalog if plan["code"] == "starter")["payments"] == []
    assert (await owner.get("/api/v1/billing/usage", headers=headers)).json()["payments"] == []
    assert (await owner.get(PAYMENTS, headers=headers)).json() == []


async def test_create_payment_with_null_adjustable_quantity(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    fake.links[TEST_URL]["line_items"]["data"][0]["adjustable_quantity"] = None

    order, _ = await create_payment(owner, org)

    assert order["status"] == "pending"
    assert order["livemode"] is False


async def test_create_and_expiry(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    usage = (await owner.get("/api/v1/billing/usage", headers=tenant(org))).json()
    assert usage["payments"] == [
        {
            "plan_code": "starter",
            "period": "month",
            "amount": 2000,
            "currency": "usd",
            "livemode": False,
            "stripe_price_id": "price_month",
            "interval": "month",
            "interval_count": 1,
        }
    ]
    order, reference = await create_payment(owner, org)
    assert order["status"] == "pending" and len(reference) >= 24
    assert order["amount"] == 2000 and order["tenant_id"] == org
    assert reference != str(org) and reference != str(uid)
    await db.execute(
        text("update payment_orders set created_at=created_at-interval '25 hours' where id=:id"),
        {"id": order["id"]},
    )
    await db.commit()
    records = (await owner.get(PAYMENTS, headers=tenant(org))).json()
    assert records[0]["status"] == "confirming"
    assert not records[0]["can_resume"] and not records[0]["can_cancel"]
    assert (
        await owner.post(
            PAYMENTS, json={"plan_code": "kinder", "period": "year"}, headers=tenant(org)
        )
    ).status_code == 400


async def test_admin_filters_displayed_expiry(api, db, line, mail):
    _, owner, _, org, admin = await setup_payment(api, db, line, mail)
    from tests.integration.fake_stripe import create_legacy_payment

    old, _ = await create_legacy_payment(owner, org)
    await db.execute(
        text("update payment_orders set created_at=created_at-interval '25 hours' where id=:id"),
        {"id": old["id"]},
    )
    await db.commit()
    fresh, _ = await create_legacy_payment(owner, org)
    expired = await admin.get("/api/v1/admin/payment-orders", params={"status": "expired"})
    pending = await admin.get("/api/v1/admin/payment-orders", params={"status": "pending"})
    assert expired.status_code == pending.status_code == 200
    assert [row["id"] for row in expired.json()] == [old["id"]]
    assert [row["id"] for row in pending.json()] == [fresh["id"]]


async def test_pending_application_and_upgrade(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    application = await owner.post(
        "/api/v1/billing/applications",
        json={"plan_code": "intermediate", "period": "month"},
        headers=tenant(org),
    )
    assert application.status_code == 201, application.text
    result = await owner.post(
        PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=tenant(org)
    )
    assert result.status_code == 409 and result.json()["code"] == "payment_unavailable"
    assert (await owner.get("/api/v1/billing/usage", headers=tenant(org))).json()["payments"] == []
    await db.execute(text("update plan_applications set status='rejected'"))
    await db.commit()
    assert (
        await admin.patch("/api/v1/admin/plans/intermediate", json={"monthly_price": "999"})
    ).status_code == 200
    assert (
        await admin.put(
            "/api/v1/admin/plans/intermediate/payment-links/month", json={"url": TEST_URL}
        )
    ).status_code == 200
    await admin.put(
        f"/api/v1/admin/tenants/{org}/subscription",
        json={"plan_code": "starter", "period": "month"},
    )
    result = await owner.post(
        PAYMENTS, json={"plan_code": "intermediate", "period": "month"}, headers=tenant(org)
    )
    assert result.status_code == 409
    assert (await db.execute(text("select count(*) from payment_orders"))).scalar_one() == 0


async def test_unavailable_or_changed_price_no_order(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    fake.add_link(amount=59900, currency="thb", livemode=True)
    await admin.put("/api/v1/admin/plans/starter/payment-links/month", json={"url": TEST_URL})
    await admin.patch("/api/v1/admin/plans/starter", json={"monthly_price": "650"})
    result = await owner.post(
        PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=tenant(org)
    )
    assert result.status_code == 409
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    result = await owner.post(
        PAYMENTS, json={"plan_code": "starter", "period": "month"}, headers=tenant(org)
    )
    assert result.status_code == 503
    assert (await db.execute(text("select count(*) from payment_orders"))).scalar_one() == 0


async def test_removed_link_returns_conflict_and_permissions(api, db, line, mail):
    from tests.integration.tenancy_helpers import add_member, make_role

    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    other, other_id = await registered_client(api, line, mail, "member")
    role = await make_role(db, org, "No billing", [])
    await add_member(db, org, other_id, role)
    assert (
        await other.post(
            PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
        )
    ).status_code == 403
    assert (await other.get(PAYMENTS, headers=tenant(org))).status_code == 403
    order, reference = await create_payment(owner, org)
    for path in [
        f"/api/v1/admin/payment-orders/{order['id']}/recheck",
        f"/api/v1/admin/payment-orders/{order['id']}/resolve",
    ]:
        assert (await owner.post(path, json={"note": "test"})).status_code == 401
    assert (
        await owner.post(
            PAYMENTS,
            headers={**tenant(org), "X-Requested-With": ""},
            json={"plan_code": "starter", "period": "month"},
        )
    ).status_code == 403
    from tests.integration.tenancy_helpers import client_like

    guest = client_like(api)
    assert (await guest.post("/api/v1/auth/guest")).status_code == 200
    assert (
        await guest.post(PAYMENTS, json={"plan_code": "kinder", "period": "year"})
    ).status_code == 401
    fake.links.clear()
    response = await owner.post(
        PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
    )
    assert response.status_code == 409


async def test_link_replacement_preserves_old_order_snapshot(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    old, _ = await create_payment(owner, org)
    cancelled = await owner.post(f"{PAYMENTS}/{old['id']}/cancel", headers=tenant(org))
    assert cancelled.status_code == 200, cancelled.text
    fake.add_link(TEST_URL, amount=3500, currency="thb")
    assert (
        await admin.put("/api/v1/admin/plans/starter/payment-links/month", json={"url": TEST_URL})
    ).status_code == 200
    fresh, _ = await create_payment(owner, org)
    [new_record, old_record] = (await owner.get(PAYMENTS, headers=tenant(org))).json()
    assert old_record["id"] == old["id"] and old_record["amount"] == 2000
    assert old_record["currency"] == "usd"
    assert new_record["id"] == fresh["id"] and new_record["amount"] == 3500
    assert new_record["currency"] == "thb"
    snapshots = (await db.execute(text("select link_id from payment_orders order by id"))).scalars()
    assert list(snapshots) == ["plink_1", "plink_2"]
    assert (
        await admin.put("/api/v1/admin/plans/starter/payment-links/month", json={"url": None})
    ).status_code == 200
    assert (
        await owner.post(
            PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
        )
    ).status_code == 409


async def test_customer_query_is_read_only_and_isolated(api, db, line, mail):
    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    fake.sessions["cs_known"] = {
        "id": "cs_known",
        "client_reference_id": reference,
        "payment_status": "paid",
    }
    result = await owner.get(
        PAYMENTS + "/result", params={"session_id": "cs_known"}, headers=tenant(org)
    )
    assert result.status_code == 200 and result.json()["status"] == "pending"
    other, _ = await registered_client(api, line, mail, "other")
    assert (
        await other.get(PAYMENTS + "/result", params={"session_id": "cs_known"})
    ).status_code == 404
    assert (
        await db.execute(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
    ).scalar_one() == 0
    assert (
        await db.execute(text("select stripe_session_id from payment_orders"))
    ).scalar_one() == order["stripe_session_id"]


async def test_cancelled_order_does_not_display_expired(api, db, line, mail):
    from app.models import PaymentOrder
    from app.services.payment_order_service import serialize

    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    order, reference = await create_payment(owner, org)
    assert "cancelled_at" in PaymentOrder.__table__.columns
    await db.execute(
        text(
            "UPDATE payment_orders SET status='cancelled',cancelled_at=now(),"
            "created_at=created_at-interval '25 hours',"
            "closed_session_ids='[\"cs_closed\"]'::jsonb WHERE id=:id"
        ),
        {"id": order["id"]},
    )
    await db.commit()
    fake.sessions["cs_closed"] = {"id": "cs_closed", "client_reference_id": reference}
    history = await owner.get(PAYMENTS, headers=tenant(org))
    result = await owner.get(
        PAYMENTS + "/result", params={"session_id": "cs_closed"}, headers=tenant(org)
    )
    assert history.status_code == result.status_code == 200
    for record in (history.json()[0], result.json()):
        assert record["status"] == "cancelled" and record["cancelled_at"] is not None
        assert "closed_session_ids" not in record and "cancelled_by_admin_id" not in record
        assert record["subscription_ends_at"] is None
    record = await serialize(db, await db.get(PaymentOrder, order["id"]))
    assert "closed_session_ids" not in record and "cancelled_by_admin_id" not in record
