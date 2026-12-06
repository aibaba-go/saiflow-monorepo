import json

import pytest
from sqlalchemy import text

from tests.integration.test_sync_api_rules import PREFIX, create_rule
from tests.integration.test_sync_api_rules import po_target as _po_target
from tests.integration.test_sync_api_rules import rule_case as _rule_case
from tests.integration.test_sync_api_rules import sync_admin as _sync_admin
from tests.integration.test_sync_api_targets import target_body

pytestmark = pytest.mark.integration
po_target = _po_target
rule_case = _rule_case
sync_admin = _sync_admin


@pytest.fixture
async def reader_case(sync_admin, rule_case, sync_db):
    case, target = rule_case
    result = await sync_admin.put(
        f"{PREFIX}/targets/{target['id']}",
        json={
            **target_body(sync_db),
            "revision": target["revision"],
            "reader_username": "saiflow_sync_test_reader",
            "reader_password": "local-reader",
        },
    )
    assert result.status_code == 200, result.text
    return case, result.json()


async def publish(client, rule, published=True):
    return await client.post(
        f"{PREFIX}/rules/{rule['id']}/publish",
        json={
            "published": published,
            "revision": rule["revision"],
        },
    )


async def test_publish_unpublish_republish_keeps_code(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    assert saved["api_published"] is False and saved["rule_code"] is None
    codes = []
    for state in (True, False, True):
        response = await publish(sync_admin, saved, state)
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["api_published"] is state
        codes.append(saved["rule_code"])
    assert len(set(codes)) == 1
    assert await db.scalar(text("SELECT count(*) FROM sync_rule_codes")) == 1
    assert (
        await db.scalar(
            text(
                "SELECT count(*) FROM audit_log "
                "WHERE action IN ('sync.rule.publish','sync.rule.unpublish')"
            )
        )
        == 3
    )


async def test_publish_stores_derived_config(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    cfg = await db.scalar(text("SELECT query_config FROM sync_rules"))
    assert cfg["main"]["table"] == "po_header"
    assert cfg["children"][0]["name"] == "lines"


async def test_publish_without_reader_uses_write_account(sync_admin, rule_case, db):
    saved = await create_rule(sync_admin, *rule_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    assert response.json()["api_published"] is True and response.json()["rule_code"]
    assert await db.scalar(text("SELECT count(*) FROM sync_rule_codes")) == 1


async def test_stale_revision_publish_returns_409_and_keeps_state(sync_admin, reader_case):
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    stale = await publish(sync_admin, saved, False)
    assert stale.status_code == 409
    assert (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json()["api_published"]


async def test_deleting_rule_publish_returns_409(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    await db.execute(text("UPDATE sync_rules SET status='DELETING'"))
    await db.commit()
    response = await publish(sync_admin, saved)
    assert response.status_code == 409 and response.json()["code"] == "sync_rule_deleting"


@pytest.mark.parametrize("status", ["PAUSED", "DISABLED"])
async def test_pause_or_disable_keeps_published(sync_admin, reader_case, status):
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    saved = response.json()
    changed = await sync_admin.post(
        f"{PREFIX}/rules/{saved['id']}/status",
        json={
            "status": status,
            "revision": saved["revision"],
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["api_published"] and changed.json()["rule_code"] == saved["rule_code"]


async def test_filter_by_api_status(sync_admin, reader_case):
    saved = await create_rule(sync_admin, *reader_case)
    assert (await publish(sync_admin, saved)).status_code == 200
    other = await create_rule(sync_admin, *reader_case, name="Unpublished")
    for status, id in (("PUBLISHED", saved["id"]), ("UNPUBLISHED", other["id"])):
        response = await sync_admin.get(f"{PREFIX}/rules", params={"api_status": status})
        assert response.status_code == 200
        assert [r["id"] for r in response.json()["items"]] == [id]


async def test_copy_gets_new_code_and_no_grants(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    saved = response.json()
    app = await db.scalar(
        text(
            "INSERT INTO integration_apps "
            "(appid,name,secret_cipher,created_by_admin_id,updated_by_admin_id) "
            "SELECT 'copy-app','Copy app','fixture',created_by_admin_id,updated_by_admin_id "
            "FROM sync_rules RETURNING id"
        )
    )
    tenant = await db.scalar(text("SELECT id FROM tenants LIMIT 1"))
    await db.execute(
        text("INSERT INTO integration_app_grants(app_id,tenant_id,rule_id) VALUES(:a,:t,:r)"),
        {"a": app, "t": tenant, "r": saved["id"]},
    )
    await db.commit()
    copied = await sync_admin.post(f"{PREFIX}/rules/{saved['id']}/copy", json={"name": "Copy"})
    assert copied.status_code == 201, copied.text
    copy = copied.json()
    assert copy["api_published"] is False and copy["rule_code"] is None
    assert (
        await db.scalar(text("SELECT query_config FROM sync_rules WHERE id=:r"), {"r": copy["id"]})
        is None
    )
    assert (
        await db.scalar(
            text("SELECT count(*) FROM integration_app_grants WHERE rule_id=:r"), {"r": copy["id"]}
        )
        == 0
    )
    new = await publish(sync_admin, copy)
    assert new.status_code == 200, new.text
    assert new.json()["rule_code"] != saved["rule_code"]


async def test_code_collision_retries_and_deleted_code_is_not_reused(
    sync_admin, reader_case, db, monkeypatch
):
    import app.integration.codes as codes

    await db.execute(text("INSERT INTO sync_rule_codes(code) VALUES ('R_00000000')"))
    await db.commit()
    values = iter(["R_00000000", "R_00000001"])
    monkeypatch.setattr(codes, "new_rule_code", lambda: next(values))
    saved = await create_rule(sync_admin, *reader_case)
    response = await publish(sync_admin, saved)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["rule_code"] == "R_00000001"
    deleted = await sync_admin.delete(
        f"{PREFIX}/rules/{saved['id']}", params={"revision": saved["revision"]}
    )
    assert deleted.status_code == 200, deleted.text
    assert (
        await db.scalar(text("SELECT rule_id FROM sync_rule_codes WHERE code='R_00000001'")) is None
    )
    assert await db.scalar(text("SELECT count(*) FROM sync_rule_codes")) == 2


async def test_publish_invalid_saved_config_is_atomic(sync_admin, reader_case, db):
    saved = await create_rule(sync_admin, *reader_case)
    cfg = (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}/query-config")).json()["config"]
    cfg["main"]["table"] = "missing_table"
    await db.execute(
        text("UPDATE sync_rules SET query_config=CAST(:cfg AS jsonb)"), {"cfg": json.dumps(cfg)}
    )
    await db.commit()
    response = await publish(sync_admin, saved)
    assert response.status_code == 422
    assert response.json()["code"] == "integration_config_invalid"
    assert await db.scalar(text("SELECT count(*) FROM sync_rule_codes")) == 0
    assert not await db.scalar(text("SELECT api_published FROM sync_rules"))


async def test_publish_requires_independent_admin(api, line):
    from tests.integration.db_fixtures import login

    await login(api, line)
    assert (
        await api.post(f"{PREFIX}/rules/1/publish", json={"published": True, "revision": 1})
    ).status_code == 401
