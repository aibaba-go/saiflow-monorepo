import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.errors import AppError
from tests.integration.fake_stripe import TEST_URL, install_stripe
from tests.integration.tenancy_helpers import admin_client, registered_client, tenant
from tests.integration.test_payment_orders import create_payment, setup_payment
from tests.integration.test_payment_webhooks import notify, session

pytestmark = pytest.mark.integration
ADMIN = "/api/v1/admin/payment-orders"


def unpaid(reference, ident="cs_a", **changes):
    return session(
        reference, id=ident, status="open", payment_status="unpaid", payment_intent=None, **changes
    )


async def snapshot(db):
    return {
        table: (
            await db.execute(text(f"SELECT to_jsonb({table}) FROM {table} ORDER BY 1::text"))
        ).all()
        for table in ("subscriptions", "free_quotas", "quota_reservations")
    }


async def test_cancel_unpaid_confirming_preserves_subscription(api, db, line, mail):
    fake = install_stripe(api)
    user, _ = await registered_client(api, line, mail, "cancel-kinder")
    admin = await admin_client(api, db)
    assert (
        await admin.patch("/api/v1/admin/plans/kinder", json={"monthly_price": 10})
    ).status_code == 200
    assert (
        await admin.put("/api/v1/admin/plans/kinder/payment-links/month", json={"url": TEST_URL})
    ).status_code == 200
    await db.execute(
        text(
            "UPDATE subscriptions SET ends_at=now()+interval '10 days',"
            "starts_at=now()-interval '20 days'"
        )
    )
    await db.execute(
        text(
            "INSERT INTO quota_reservations "
            "(tenant_id,reference,pages,from_free,from_monthly,month) "
            "SELECT tenant_id,'cancel-test',2,1,1,current_date FROM subscriptions LIMIT 1"
        )
    )
    await db.commit()
    created = await user.post(
        "/api/v1/billing/payments", json={"plan_code": "kinder", "period": "month"}
    )
    assert created.status_code == 201
    order = created.json()["order"]
    ref = parse_qs(urlsplit(created.json()["payment_url"]).query)["client_reference_id"][0]
    fake.sessions["cs_a"] = unpaid(ref)
    assert (await notify(api, session_id="cs_a")).status_code == 200
    before = await snapshot(db)
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 200, response.text
    result = response.json()
    assert (
        result["status"] == "cancelled"
        and result["cancelled_at"]
        and result["cancelled_by_admin_id"]
    )
    assert result["subscription_id"] is None
    assert await snapshot(db) == before
    assert fake.sessions["cs_a"]["status"] == "expired" and fake.links[TEST_URL]["active"]
    assert (
        await db.scalar(text("SELECT count(*) FROM audit_log WHERE action='payment_order.cancel'"))
        == 1
    )


async def test_cancel_without_checkout_session(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert fake.expired == [] and fake.links[TEST_URL]["active"]
    assert (
        await db.scalar(text("SELECT count(*) FROM subscriptions WHERE tenant_id=:t"), {"t": org})
        == 0
    )


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"payment_status": "paid"}, "payment_cancel_not_allowed"),
        ({"payment_status": "no_payment_required"}, "payment_cancel_not_allowed"),
        ({"payment_intent": {"id": "pi_a", "status": "processing"}}, "payment_cancel_processing"),
        ({"payment_intent": {"id": "pi_a", "status": "succeeded"}}, "payment_cancel_not_allowed"),
        (
            {"payment_intent": {"id": "pi_a", "status": "requires_capture"}},
            "payment_cancel_not_allowed",
        ),
        ({"payment_intent": "pi_a"}, "payment_cancel_unconfirmed"),
        ({"payment_intent": {"id": "pi_a", "status": "unknown"}}, "payment_cancel_unconfirmed"),
        ({"status": "complete"}, "payment_cancel_unconfirmed"),
        ({"livemode": True}, "payment_cancel_unconfirmed"),
    ],
)
async def test_cancel_rejects_unsafe_payment(api, db, line, mail, changes, code):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.sessions["cs_a"] = {**unpaid(ref), **changes}
    before = await snapshot(db)
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 409 and response.json()["code"] == code
    assert fake.expired == [] and await snapshot(db) == before
    assert (
        await db.scalar(
            text("SELECT cancelled_at FROM payment_orders WHERE id=:i"), {"i": order["id"]}
        )
        is None
    )


@pytest.mark.parametrize("status", ["activated", "resolved"])
async def test_cancel_rejects_local_terminal_order(api, db, line, mail, status):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    await db.execute(
        text("UPDATE payment_orders SET status=:s WHERE id=:i"), {"s": status, "i": order["id"]}
    )
    await db.commit()
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 409 and response.json()["code"] == "payment_cancel_not_allowed"


@pytest.mark.parametrize("unsafe", [False, True])
async def test_cancel_checks_all_related_sessions(api, db, line, mail, unsafe):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(ref)
    fake.sessions["cs_bound"] = unpaid(ref, "cs_bound")
    if unsafe:
        fake.sessions["cs_bound"]["payment_status"] = "paid"
    fake.hidden_sessions.add("cs_bound")
    await db.execute(
        text("UPDATE payment_orders SET stripe_session_id='cs_bound' WHERE id=:i"),
        {"i": order["id"]},
    )
    await db.commit()
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == (409 if unsafe else 200)
    assert fake.expired == ([] if unsafe else ["cs_a", "cs_bound"])
    assert fake.links[TEST_URL]["active"]


@pytest.mark.parametrize("failure", ["list", "retrieve", "expire", "partial"])
async def test_cancel_failure_preserves_closure_evidence(api, db, line, mail, failure):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(ref)
    fake.sessions["cs_b"] = unpaid(ref, "cs_b")
    error = AppError(503, "payments_unavailable", "payments.unavailable")
    if failure == "list":
        fake.fail_with = error
    elif failure == "retrieve":
        fake.retrieve_failures["cs_a"] = error
    else:
        fake.expire_failures["cs_b" if failure == "partial" else "cs_a"] = error
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 503
    row = (
        await db.execute(
            text("SELECT status,cancelled_at,closed_session_ids FROM payment_orders WHERE id=:i"),
            {"i": order["id"]},
        )
    ).one()
    assert row == ("pending", None, ["cs_a"] if failure == "partial" else [])
    if failure == "partial":
        assert (
            await db.scalar(
                text(
                    "SELECT count(*) FROM audit_log "
                    "WHERE action='payment_order.cancel_failed' AND result='failure'"
                )
            )
            == 1
        )
    fake.fail_with = None
    fake.expire_failures.clear()
    fake.retrieve_failures.clear()
    assert (await admin.post(f"{ADMIN}/{order['id']}/cancel")).status_code == 200


@pytest.mark.parametrize("race", ["expired", "paid", "processing", "unknown", "new"])
async def test_cancel_expiry_race_is_rechecked(api, db, line, mail, race):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(ref)
    if race == "new":

        async def after(_):
            fake.sessions["cs_new"] = unpaid(ref, "cs_new")

        fake.after_expire = after
    else:

        async def before(ident):
            value = fake.sessions[ident]
            value["status"] = "expired"
            if race == "paid":
                value["payment_status"] = "paid"
            elif race in {"processing", "unknown"}:
                value["payment_intent"] = {"id": "pi_a", "status": race}

        fake.before_expire = before
        fake.expire_failures["cs_a"] = AppError(
            409, "payment_cancel_unconfirmed", "payments.cancel_unconfirmed"
        )
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == (200 if race == "expired" else 409)
    assert await db.scalar(
        text("SELECT cancelled_at IS NOT NULL FROM payment_orders WHERE id=:i"), {"i": order["id"]}
    ) == (race == "expired")
    if race == "new":
        assert await db.scalar(
            text("SELECT closed_session_ids FROM payment_orders WHERE id=:i"), {"i": order["id"]}
        ) == ["cs_a"]


async def test_cancel_is_idempotent(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.sessions["cs_a"] = unpaid(ref)
    first = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert first.status_code == 200
    other = await admin_client(api, db, "other-admin")
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    second = await other.post(f"{ADMIN}/{order['id']}/cancel")
    assert second.status_code == 200 and second.json() == first.json()
    assert fake.expired == ["cs_a"]
    assert (
        await db.scalar(text("SELECT count(*) FROM audit_log WHERE action='payment_order.cancel'"))
        == 1
    )


@pytest.mark.parametrize("cancel_first", [True, False])
async def test_cancel_concurrent_webhook_and_recheck(api, db, line, mail, cancel_first):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    path = f"{ADMIN}/{order['id']}"
    if cancel_first:
        fake.sessions["cs_a"] = unpaid(ref)
        entered, release = asyncio.Event(), asyncio.Event()

        async def barrier(_):
            entered.set()
            await release.wait()

        fake.before_expire = barrier
        cancellation = asyncio.create_task(admin.post(path + "/cancel"))
        await asyncio.wait_for(entered.wait(), 5)
        notification = asyncio.create_task(notify(api, "evt_unpaid", session_id="cs_a"))
        recheck = asyncio.create_task(admin.post(path + "/recheck"))
        release.set()
        results = await asyncio.wait_for(asyncio.gather(cancellation, notification, recheck), 10)
        assert all(r.status_code == 200 for r in results)
        fake.sessions["cs_a"]["payment_status"] = "paid"
        assert (await notify(api, "evt_late", session_id="cs_a")).status_code == 200
        assert (await admin.get(ADMIN)).json()[0]["reason"] == "cancelled_payment"
    else:
        fake.sessions["cs_paid"] = session(ref)
        results = await asyncio.wait_for(
            asyncio.gather(notify(api), admin.post(path + "/recheck")), 10
        )
        assert all(r.status_code == 200 for r in results)
        assert (await admin.post(path + "/cancel")).status_code == 409
    assert await db.scalar(
        text("SELECT count(*) FROM subscriptions WHERE tenant_id=:t"), {"t": org}
    ) == (0 if cancel_first else 1)


async def test_cancel_then_new_payment_has_new_reference(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    old, old_ref = await create_payment(owner, org)
    assert (await admin.post(f"{ADMIN}/{old['id']}/cancel")).status_code == 200
    new, new_ref = await create_payment(owner, org)
    assert new["id"] != old["id"] and new_ref != old_ref
    assert (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()[1][
        "status"
    ] == "cancelled"


async def test_cancel_requires_admin_csrf_and_keys(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, _ = await create_payment(owner, org)
    path = f"{ADMIN}/{order['id']}/cancel"
    for client in (api, owner):
        assert (await client.post(path)).status_code in {401, 403}
    assert (await admin.post(path, headers={"X-Requested-With": ""})).status_code == 403
    original = api.app.state.settings
    for key in ("stripe_secret_key", "stripe_webhook_secret"):
        api.app.state.settings = original.model_copy(update={key: SecretStr("")})
        response = await admin.post(path)
        assert response.status_code == 503 and response.json()["code"] == "payments_not_configured"
    api.app.state.settings = original
    assert fake.expired == []


async def test_cancel_unavailable_and_tenant_visibility(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    order, ref = await create_payment(owner, org)
    fake.fail_with = AppError(503, "payments_unavailable", "payments.unavailable")
    response = await admin.post(f"{ADMIN}/{order['id']}/cancel")
    assert response.status_code == 503 and response.json()["code"] == "payments_unavailable"
    fake.fail_with = None
    fake.sessions["cs_a"] = unpaid(ref)
    assert (await admin.post(f"{ADMIN}/{order['id']}/cancel")).status_code == 200
    [record] = (await owner.get("/api/v1/billing/payments", headers=tenant(org))).json()
    assert (
        record["status"] == "cancelled"
        and "cancelled_by_admin_id" not in record
        and "closed_session_ids" not in record
    )
    assert (await admin.get(ADMIN, params={"status": "cancelled"})).json()[0][
        "cancelled_by_admin_id"
    ]
    other, _ = await registered_client(api, line, mail, "other-payment")
    assert (
        await other.get("/api/v1/billing/payments/result", params={"session_id": "cs_a"})
    ).status_code == 404
    assert (await admin.post(f"{ADMIN}/99999999/cancel")).status_code == 404
