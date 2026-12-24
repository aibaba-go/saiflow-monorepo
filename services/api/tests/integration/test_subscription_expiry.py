from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.services.audit_service import find_first_broken
from tests.integration.db_fixtures import login
from tests.integration.fake_stripe import create_legacy_payment
from tests.integration.tenancy_helpers import admin_client, approved_org, registered_client, tenant
from tests.integration.test_payment_orders import setup_payment
from tests.integration.test_payment_webhooks import notify, session

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 11, tzinfo=UTC)


def url(tid):
    return f"/api/v1/admin/tenants/{tid}/subscription/expiry"


def history_url(tid):
    return f"/api/v1/admin/tenants/{tid}/subscriptions"


async def periods(admin, tid):
    response = await admin.get(history_url(tid))
    assert response.status_code == 200, response.text
    return response.json()


async def seed(db, tid, start, end, plan="starter", source="admin"):
    row_id = await db.scalar(
        text(
            "insert into subscriptions (tenant_id, plan_code, period, starts_at, ends_at, source) "
            "values (:tid, :plan, 'month', :start, :end, :source) returning id"
        ),
        {
            "tid": tid,
            "plan": plan,
            "start": datetime.fromisoformat(start),
            "end": datetime.fromisoformat(end),
            "source": source,
        },
    )
    await db.commit()
    return row_id


@pytest.fixture
def frozen_expiry_clock(monkeypatch):
    monkeypatch.setattr("app.services.subscription_service.utcnow", lambda: NOW)


@pytest.fixture
async def renewed_org(api, db, line, mail, frozen_expiry_clock):
    owner, _, tid, admin = await approved_org(api, db, line, mail)
    await seed(db, tid, "2026-11-21T00:00Z", "2026-12-21T00:00Z")
    await seed(db, tid, "2026-12-10T00:00Z", "2026-12-17T00:00Z")
    tail = await seed(db, tid, "2026-12-21T00:00Z", "2027-01-21T00:00Z", source="online_payment")
    return owner, admin, tid, tail


def request(tail, end, expected="2027-01-21T07:00:00+07:00"):
    return {"expected_subscription_id": tail, "expected_ends_at": expected, "ends_at": end}


@pytest.mark.parametrize("end", ["2027-02-10T00:00Z", "2027-01-10T00:00Z"])
async def test_adjust_only_last_paid_subscription(renewed_org, end):
    _, admin, tid, tail = renewed_org
    before = await periods(admin, tid)
    current = await admin.get(url(tid))
    assert current.status_code == 200, current.text
    assert current.json()["subscription_id"] == tail
    res = await admin.put(url(tid), json=request(tail, end))
    assert res.status_code == 200, res.text
    assert datetime.fromisoformat(res.json()["final_ends_at"]) == datetime.fromisoformat(end)
    after = await periods(admin, tid)
    assert before[:-1] == after[:-1]
    assert (
        before[-1]
        | {"ends_at": after[-1]["ends_at"], "expiry_changes": after[-1]["expiry_changes"]}
        == after[-1]
    )
    assert after[-1]["source"] == "online_payment"
    assert datetime.fromisoformat(after[-1]["ends_at"]) == datetime.fromisoformat(end)


async def test_invalid_expiry_leaves_periods_unchanged(renewed_org, db):
    _, admin, tid, tail = renewed_org
    before = await periods(admin, tid)
    for end in ("2026-12-15T00:00Z", "2026-12-21T00:00Z", NOW.isoformat(), "2027-02-10T00:00"):
        res = await admin.put(url(tid), json=request(tail, end))
        assert res.status_code == 400 and res.json()["fields"] == ["ends_at"], res.text
    valid = request(tail, "2027-02-10T00:00Z")
    for field in valid:
        for invalid in ({k: v for k, v in valid.items() if k != field}, {**valid, field: True}):
            res = await admin.put(url(tid), json=invalid)
            assert res.status_code == 400 and res.json()["fields"] == [field], res.text
    assert await periods(admin, tid) == before
    overlapping = await seed(db, tid, "2026-12-10T00:00Z", "2027-01-15T00:00Z")
    res = await admin.put(url(tid), json=request(tail, "2027-01-10T00:00Z"))
    assert res.status_code == 400 and res.json()["fields"] == ["ends_at"]
    assert (
        next(row for row in await periods(admin, tid) if row["id"] == overlapping)["expiry_changes"]
        == []
    )


async def test_rejects_expiry_that_would_connect_to_a_later_end(
    api, db, line, mail, frozen_expiry_clock
):
    _, _, tid, admin = await approved_org(api, db, line, mail)
    tail = await seed(db, tid, "2026-12-01T00:00Z", "2026-12-31T00:00Z")
    await seed(db, tid, "2027-02-01T00:00Z", "2027-03-01T00:00Z")
    before = await periods(admin, tid)
    res = await admin.put(url(tid), json=request(tail, "2027-02-10T00:00Z", "2026-12-31T00:00Z"))
    assert res.status_code == 400 and res.json()["fields"] == ["ends_at"], res.text
    assert await periods(admin, tid) == before
    res = await admin.put(url(tid), json=request(tail, "2027-03-05T00:00Z", "2026-12-31T00:00Z"))
    assert res.status_code == 200, res.text
    assert (await periods(admin, tid))[1] == before[1]


async def test_expiry_requires_active_admin_and_csrf(api, db, line, mail, frozen_expiry_clock):
    owner, _, tid, admin = await approved_org(api, db, line, mail)
    anonymous, _ = await registered_client(api, line, mail, "OTHER")
    body = request(1, "2027-02-10T00:00Z")
    for customer in (owner, anonymous):
        assert (await customer.get(url(tid))).status_code == 401
        assert (await customer.get(history_url(tid))).status_code == 401
        assert (await customer.put(url(tid), json=body)).status_code == 401
    assert (await admin.get(url(999999))).status_code == 404
    assert (await admin.put(url(999999), json=body)).status_code == 404
    assert (await admin.get(url(tid))).json() == {
        "final_ends_at": None,
        "subscription_id": None,
        "editable": True,
        "reason": None,
    }
    res = await admin.put(url(tid), json=body)
    assert res.status_code == 409 and res.json()["code"] == "subscription_inactive"
    admin.headers.pop("X-Requested-With")
    assert (await admin.get(url(tid))).status_code == 200
    assert (await admin.put(url(tid), json=body)).json()["code"] == "csrf_header_missing"


@pytest.mark.parametrize("replacement_end", ["2027-02-21T00:00Z", "2027-01-21T00:00Z"])
async def test_stale_confirmation_after_new_tail(renewed_org, db, replacement_end):
    _, admin, tid, tail = renewed_org
    await seed(db, tid, "2027-01-10T00:00Z", replacement_end, source="online_payment")
    before = await periods(admin, tid)
    res = await admin.put(url(tid), json=request(tail, "2027-02-10T00:00Z"))
    assert res.status_code == 409 and res.json()["code"] == "expiry_changed", res.text
    assert await periods(admin, tid) == before


async def test_expiry_changes_keep_each_audit_record(renewed_org, db, app_role_db):
    _, admin, tid, tail = renewed_org
    for old, new in (("01-21", "02-10"), ("02-10", "02-15"), ("02-15", "02-15")):
        res = await admin.put(
            url(tid), json=request(tail, f"2027-{new}T00:00Z", f"2027-{old}T00:00Z")
        )
        assert res.status_code == 200, res.text
    changes = (await periods(admin, tid))[-1]["expiry_changes"]
    assert len(changes) == 2
    first, second = changes
    assert first["audit_log_id"] < second["audit_log_id"]
    assert first["new_ends_at"] == second["old_ends_at"]
    rows = (
        (
            await db.execute(
                text("select * from audit_log where action='subscription.expiry_set' order by id")
            )
        )
        .mappings()
        .all()
    )
    assert [row["id"] for row in rows] == [change["audit_log_id"] for change in changes]
    assert all(
        row["actor_type"] == "admin"
        and row["actor_id"]
        and row["occurred_at"]
        and row["target_type"] == "subscription"
        and row["target_id"] == str(tail)
        and row["result"] == "success"
        for row in rows
    )
    assert await find_first_broken(db) is None
    for stmt in (
        "update subscription_expiry_changes set old_ends_at=now()",
        "delete from subscription_expiry_changes",
        "truncate subscription_expiry_changes",
    ):
        for conn in (app_role_db, db):
            with pytest.raises(DBAPIError):
                async with conn.begin_nested():
                    await conn.execute(text(stmt))


async def test_failed_expiry_record_rolls_back_entire_edit(renewed_org, db):
    _, admin, tid, tail = renewed_org
    before = await periods(admin, tid)
    await db.execute(
        text("alter table subscription_expiry_changes add constraint test_no_details check (false)")
    )
    await db.commit()
    try:
        res = await admin.put(url(tid), json=request(tail, "2027-02-10T00:00Z"))
        assert res.status_code == 500, res.text
        assert await periods(admin, tid) == before
        assert (
            await db.scalar(
                text("select count(*) from audit_log where action='subscription.expiry_set'")
            )
            == 0
        )
    finally:
        await db.execute(
            text("alter table subscription_expiry_changes drop constraint test_no_details")
        )
        await db.commit()


@pytest.mark.parametrize("source", ["admin", "application", "online_payment"])
async def test_same_plan_renews_after_edited_expiry(
    api, db, line, mail, frozen_expiry_clock, source
):
    if source == "online_payment":
        fake, owner, _, tid, admin = await setup_payment(api, db, line, mail)
    else:
        owner, _, tid, admin = await approved_org(api, db, line, mail)
    await seed(db, tid, "2026-11-21T00:00Z", "2026-12-21T00:00Z")
    tail = await seed(db, tid, "2026-12-21T00:00Z", "2027-01-21T00:00Z", source="online_payment")
    res = await admin.put(url(tid), json=request(tail, "2027-02-10T00:00Z"))
    assert res.status_code == 200, res.text
    plan = {"plan_code": "starter", "period": "month"}
    if source == "admin":
        res = await admin.put(url(tid).removesuffix("/expiry"), json=plan)
    elif source == "application":
        unpriced = await admin.patch("/api/v1/admin/plans/starter", json={"monthly_price": None})
        assert unpriced.status_code == 200, unpriced.text
        application = await owner.post(
            "/api/v1/billing/applications", json=plan, headers=tenant(tid)
        )
        assert application.status_code == 201, application.text
        res = await admin.post(
            f"/api/v1/admin/plan-applications/{application.json()['id']}/approve"
        )
    else:
        order, reference = await create_legacy_payment(owner, tid)
        fake.sessions["cs_paid"] = session(reference)
        res = await notify(api)
        record = (await owner.get("/api/v1/billing/payments", headers=tenant(tid))).json()[0]
        assert record["id"] == order["id"] and record["status"] == "activated"
    assert res.status_code == 200, res.text
    final = (await periods(admin, tid))[-1]
    assert final["source"] == source
    assert datetime.fromisoformat(final["starts_at"]) == datetime(2027, 2, 10, tzinfo=UTC)
    assert datetime.fromisoformat(final["ends_at"]) == datetime(2027, 3, 10, tzinfo=UTC)


async def test_personal_expiry_updates_default_subscription(api, db, line, frozen_expiry_clock):
    me = await login(api, line)
    tid = me["tenant_id"]
    await db.execute(
        text("update subscriptions set starts_at=:now, ends_at=:end where tenant_id=:tid"),
        {"now": NOW, "end": datetime(2027, 1, 21, tzinfo=UTC), "tid": tid},
    )
    await db.commit()
    admin = await admin_client(api, db)
    [before] = await periods(admin, tid)
    res = await admin.put(url(tid), json=request(before["id"], "2027-02-10T00:00Z"))
    assert res.status_code == 200, res.text
    [after] = await periods(admin, tid)
    assert after["source"] == "auto" and after["id"] == before["id"]
    res = await admin.delete(f"/api/v1/admin/users/{me['user_id']}")
    assert res.status_code == 409, res.text
