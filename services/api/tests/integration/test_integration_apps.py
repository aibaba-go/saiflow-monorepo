import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.integration.test_integration_publish import po_target as _po_target
from tests.integration.test_integration_publish import publish
from tests.integration.test_integration_publish import reader_case as _reader_case
from tests.integration.test_integration_publish import rule_case as _rule_case
from tests.integration.test_integration_publish import sync_admin as _sync_admin
from tests.integration.test_sync_api_rules import create_rule

pytestmark = pytest.mark.integration
po_target = _po_target
reader_case = _reader_case
rule_case = _rule_case
sync_admin = _sync_admin
PATH = "/api/v1/admin/integration/apps"


def body(name="ERP", grants=None, **changes):
    return {
        "name": name,
        "description": "ERP query integration",
        "enabled": True,
        "rate_per_minute": 60,
        "max_concurrency": 2,
        "grants": grants or [],
        **changes,
    }


async def create(client, **changes):
    response = await client.post(PATH, json=body(**changes))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
async def grant(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    tenant = await db.scalar(text("SELECT id FROM tenants LIMIT 1"))
    return {"tenant_id": tenant, "rule_id": saved["id"]}


async def test_retry_limit_default_and_application_isolation(sync_admin, grant):
    a = await create(sync_admin, grants=[grant])
    b = await create(sync_admin, name="Retry other", grants=[grant])
    assert a["retry_limit"] == b["retry_limit"] == 3
    data = {
        k: v
        for k, v in body(grants=[grant], revision=a["revision"], retry_limit=2).items()
        if k != "enabled"
    }
    response = await sync_admin.put(f"{PATH}/{a['id']}", json=data)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["retry_limit"] == 2
    assert updated["appid"] == a["appid"] and updated["app_secret"] == a["app_secret"]
    assert updated["rate_per_minute"] == a["rate_per_minute"]
    assert updated["max_concurrency"] == a["max_concurrency"]
    assert updated["grants"] == a["grants"]
    assert (await sync_admin.get(f"{PATH}/{b['id']}")).json()["retry_limit"] == 3


@pytest.mark.parametrize("limit", [-1, 101, 1.5, True, "3"])
async def test_retry_limit_strict_range(sync_admin, db, limit):
    response = await sync_admin.post(PATH, json=body(retry_limit=limit))
    assert response.status_code == 422, response.text
    assert response.json()["fields"] == ["retry_limit"]
    assert await db.scalar(text("SELECT count(*) FROM integration_apps")) == 0


@pytest.mark.parametrize("limit", [0, 100])
async def test_retry_limit_boundaries_accepted(sync_admin, limit):
    saved = await create(sync_admin, retry_limit=limit)
    assert saved["retry_limit"] == limit


async def test_retry_limit_conflict_and_existing_snapshot(sync_admin, grant, db):
    from uuid import uuid4

    from app.integration.consumption_types import ConsumptionScope
    from app.repositories.integration_consumption_repo import insert_record

    app = await create(sync_admin, grants=[grant])
    rule_code = app["grants"][0]["rule_code"]
    scope = ConsumptionScope(app["id"], grant["tenant_id"], grant["rule_id"], rule_code)
    record = await insert_record(db, uuid4(), scope, "a" * 64, "b" * 64, "encrypted", 3)
    record.status, record.retry_count = "EXHAUSTED", 3
    await db.commit()
    data = {
        k: v for k, v in body(grants=[grant], revision=1, retry_limit=9).items() if k != "enabled"
    }
    response = await sync_admin.put(f"{PATH}/{app['id']}", json=data)
    assert response.status_code == 200, response.text
    assert response.json()["retry_limit"] == 9
    assert (await sync_admin.put(f"{PATH}/{app['id']}", json=data)).status_code == 409
    repeated = await insert_record(db, uuid4(), scope, "a" * 64, "b" * 64, "other", 9)
    assert (repeated.retry_limit, repeated.retry_count, repeated.status) == (3, 3, "EXHAUSTED")
    audit = str((await db.execute(text("SELECT row_to_json(audit_log) FROM audit_log"))).all())
    assert app["app_secret"] not in audit


async def test_create_generates_unique_random_credentials(sync_admin):
    a, b = await create(sync_admin), await create(sync_admin, name="Second")
    assert a["appid"] != b["appid"] and a["app_secret"] != b["app_secret"]
    assert len(a["app_secret"]) >= 43 and a["app_secret"] != "demo_not_valid_example"
    assert a["revision"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"rate_per_minute": 0},
        {"rate_per_minute": True},
        {"rate_per_minute": 100001},
        {"max_concurrency": 101},
        {"max_concurrency": 0},
        {"name": " "},
        {"grants": [{"tenant_id": 999999, "rule_id": 999999}]},
    ],
)
async def test_invalid_grant_or_limit_returns_422_and_saves_nothing(sync_admin, db, changes):
    response = await sync_admin.post(PATH, json=body(**changes))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "integration_app_invalid"
    assert response.json()["fields"]
    assert await db.scalar(text("SELECT count(*) FROM integration_apps")) == 0


async def test_duplicate_or_unpublished_grant_rejected(sync_admin, grant, db):
    duplicated = await sync_admin.post(PATH, json=body(grants=[grant, grant]))
    assert duplicated.status_code == 422
    await db.execute(text("UPDATE sync_rules SET rule_code=NULL"))
    await db.commit()
    response = await sync_admin.post(PATH, json=body(grants=[grant]))
    assert response.status_code == 422
    assert response.json()["fields"] == ["grants"]


async def test_list_and_detail_show_full_secret_no_store_and_audit_view(sync_admin, db, caplog):
    a, b = await create(sync_admin), await create(sync_admin, name="Second")
    before = await db.scalar(
        text("SELECT count(*) FROM audit_log WHERE action='integration.app.secret_view'")
    )
    listing = await sync_admin.get(PATH)
    detail = await sync_admin.get(f"{PATH}/{a['id']}")
    assert listing.status_code == detail.status_code == 200
    assert listing.headers["cache-control"] == detail.headers["cache-control"] == "no-store"
    assert {item["app_secret"] for item in listing.json()["items"]} == {
        a["app_secret"],
        b["app_secret"],
    }
    assert detail.json()["app_secret"] == a["app_secret"]
    assert (
        await db.scalar(
            text("SELECT count(*) FROM audit_log WHERE action='integration.app.secret_view'")
        )
        == before + 3
    )
    audit = str((await db.execute(text("SELECT row_to_json(audit_log) FROM audit_log"))).all())
    assert a["app_secret"] not in audit + caplog.text
    assert b["app_secret"] not in audit + caplog.text


async def test_user_session_or_owner_gets_401(api, line):
    from tests.integration.db_fixtures import login

    await login(api, line)
    for method, path, data in (
        ("get", PATH, None),
        ("get", PATH + "/1", None),
        ("post", PATH, body()),
        ("put", PATH + "/1", {k: v for k, v in body(revision=1).items() if k != "enabled"}),
        ("post", PATH + "/1/status", {"enabled": False, "revision": 1}),
        ("post", PATH + "/1/rotate", {"previous_expires_at": None, "revision": 1}),
    ):
        response = await api.request(method, path, **({"json": data} if data else {}))
        assert response.status_code == 401, response.text


async def test_db_stores_only_ciphertext(sync_admin, grant, db):
    app = await create(sync_admin, grants=[grant])
    rows = await db.execute(text("SELECT row_to_json(integration_apps) FROM integration_apps"))
    assert app["app_secret"] not in str(rows.all())
    stored = await db.scalar(text("SELECT secret_cipher FROM integration_apps"))
    assert stored and stored != app["app_secret"]
    assert app["grants"][0]["tenant_id"] == grant["tenant_id"]
    assert app["grants"][0]["rule_code"].startswith("R_")
    assert app["grants"][0]["tenant"]["tenant_id"] == grant["tenant_id"]


async def test_swapped_cipher_does_not_decrypt(sync_admin, db):
    a, b = await create(sync_admin), await create(sync_admin, name="Second")
    await db.execute(
        text(
            "UPDATE integration_apps SET secret_cipher="
            "(SELECT secret_cipher FROM integration_apps WHERE id=:a) WHERE id=:b"
        ),
        {"a": a["id"], "b": b["id"]},
    )
    await db.commit()
    response = await sync_admin.get(f"{PATH}/{b['id']}")
    assert response.status_code == 503
    assert a["app_secret"] not in response.text and b["app_secret"] not in response.text


async def test_rotate_keeps_appid_and_sets_previous(sync_admin, db, api):
    app = await create(sync_admin)
    expires = datetime.now(UTC) + timedelta(hours=1)
    response = await sync_admin.post(
        f"{PATH}/{app['id']}/rotate",
        json={
            "previous_expires_at": expires.isoformat(),
            "revision": app["revision"],
        },
    )
    assert response.status_code == 200, response.text
    rotated = response.json()
    assert rotated["appid"] == app["appid"] and rotated["app_secret"] != app["app_secret"]
    assert rotated["previous_secret_expires_at"] is not None and rotated["revision"] == 2
    row = (
        await db.execute(
            text(
                "SELECT secret_version,previous_secret_version,previous_secret_cipher "
                "FROM integration_apps"
            )
        )
    ).one()
    assert row[:2] == (2, 1)
    from app.services.data_source_security import decrypt_secret
    from app.services.integration_app_service import app_secret_context

    assert (
        decrypt_secret(api.app.state.settings, row[2], app_secret_context(app["appid"], 1))
        == app["app_secret"]
    )
    assert response.headers["cache-control"] == "no-store"
    immediate = await sync_admin.post(
        f"{PATH}/{app['id']}/rotate",
        json={
            "previous_expires_at": None,
            "revision": 2,
        },
    )
    assert immediate.status_code == 200, immediate.text
    assert await db.scalar(text("SELECT previous_secret_cipher FROM integration_apps")) is None


@pytest.mark.parametrize("offset", [-1, 31])
async def test_rotate_expiry_outside_window_rejected(sync_admin, db, offset):
    app = await create(sync_admin)
    response = await sync_admin.post(
        f"{PATH}/{app['id']}/rotate",
        json={
            "previous_expires_at": (datetime.now(UTC) + timedelta(days=offset)).isoformat(),
            "revision": app["revision"],
        },
    )
    assert response.status_code == 422 and response.json()["code"] == "integration_app_invalid"
    assert (await sync_admin.get(f"{PATH}/{app['id']}")).json()["app_secret"] == app["app_secret"]


async def test_update_and_status_preserve_credentials_and_replace_grant_pairs(
    sync_admin, grant, db
):
    app = await create(sync_admin, grants=[grant])
    data = {k: v for k, v in body(name="Changed", grants=[], revision=1).items() if k != "enabled"}
    response = await sync_admin.put(f"{PATH}/{app['id']}", json=data)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["grants"] == [] and saved["name"] == "Changed"
    assert saved["app_secret"] == app["app_secret"] and saved["appid"] == app["appid"]
    assert (await sync_admin.put(f"{PATH}/{app['id']}", json=data)).status_code == 409
    disabled = await sync_admin.post(
        f"{PATH}/{app['id']}/status", json={"enabled": False, "revision": 2}
    )
    assert disabled.status_code == 200 and not disabled.json()["enabled"]
    assert disabled.json()["app_secret"] == app["app_secret"]
    actions = str((await db.execute(text("SELECT action FROM audit_log"))).all())
    assert "integration.app.save" in actions and "integration.app.status" in actions


async def test_invalid_update_keeps_original_and_last_call_includes_failure(sync_admin, grant, db):
    app = await create(sync_admin, grants=[grant])
    data = {
        k: v
        for k, v in body(
            revision=1, grants=[{"tenant_id": 99999, "rule_id": grant["rule_id"]}]
        ).items()
        if k != "enabled"
    }
    response = await sync_admin.put(f"{PATH}/{app['id']}", json=data)
    assert response.status_code == 422
    await db.execute(
        text(
            "INSERT INTO integration_query_logs "
            "(request_id,replica,app_id,duration_ms,status_code) "
            "VALUES ('failure','test',:a,1,403)"
        ),
        {"a": app["id"]},
    )
    await db.commit()
    after = (await sync_admin.get(f"{PATH}/{app['id']}")).json()
    assert after["revision"] == 1 and after["grants"] == app["grants"]
    assert after["last_called_at"] is not None
    assert app["app_secret"] not in json.dumps(response.json())
