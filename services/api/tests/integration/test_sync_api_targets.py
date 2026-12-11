import re

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from app.models import SyncTarget
from app.sync.runtime import DEFAULTS
from tests.integration.sync_fixtures import (
    SYNC_DB,
    SYNC_DB_B,
    SYNC_PASSWORD,
    SYNC_USER,
    SYNC_USER_B,
)
from tests.integration.sync_helpers import build_case
from tests.integration.tenancy_helpers import admin_client, approved_org

pytestmark = pytest.mark.integration
PREFIX = "/api/v1/admin/sync"


@pytest.fixture
async def sync_admin(api, db, sync_db):
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"data_source_key": SecretStr("a" * 64)},
    )
    client = await admin_client(api, db)
    try:
        yield client
    finally:
        await client.aclose()


def target_body(settings):
    return {
        "name": "PO",
        "description": "Purchase orders",
        "host": settings.db_host,
        "port": settings.db_port,
        "database": SYNC_DB,
        "schema": "public",
        "username": SYNC_USER,
        "password": SYNC_PASSWORD,
        "ssl_mode": "disable",
    }


async def create_target(client, settings):
    response = await client.post(f"{PREFIX}/targets", json=target_body(settings))
    assert response.status_code == 201, response.text
    return response.json()


async def test_reader_password_never_returned(sync_admin, sync_db, db, caplog):
    body = {
        **target_body(sync_db),
        "reader_username": "saiflow_sync_test_reader",
        "reader_password": "local-reader",
    }
    created = await sync_admin.post(f"{PREFIX}/targets", json=body)
    assert created.status_code == 201, created.text
    target = created.json()
    assert target["reader_username"] == body["reader_username"]
    assert target["reader_configured"] is True
    detail = await sync_admin.get(f"{PREFIX}/targets/{target['id']}")
    listing = await sync_admin.get(f"{PREFIX}/targets")
    assert "local-reader" not in created.text + detail.text + listing.text + caplog.text
    assert "reader_password_cipher" not in detail.text
    assert "local-reader" not in str(await db.scalar(text("SELECT last_check FROM sync_targets")))
    assert "local-reader" not in str(
        (await db.execute(text("SELECT row_to_json(audit_log) FROM audit_log"))).all()
    )


async def test_add_default_target_flow(sync_admin, sync_db):
    defaults = await sync_admin.get(f"{PREFIX}/targets/defaults")
    assert defaults.status_code == 200
    assert defaults.json()["host"] == sync_db.db_host
    assert defaults.json()["port"] == sync_db.db_port
    assert defaults.json()["database"] == "saiflow_sync"
    assert defaults.json()["username"] == "saiflow_sync_writer"
    assert "password" not in defaults.json()
    tested = await sync_admin.post(f"{PREFIX}/targets/test", json=target_body(sync_db))
    assert tested.status_code == 200 and tested.json()["ok"]
    assert all(item["ok"] for item in tested.json()["items"])
    assert tested.json()["server_version"].startswith("PostgreSQL")
    target = await create_target(sync_admin, sync_db)
    detail = await sync_admin.get(f"{PREFIX}/targets/{target['id']}")
    listing = await sync_admin.get(f"{PREFIX}/targets")
    assert detail.status_code == listing.status_code == 200
    assert detail.json()["password_configured"] is True
    assert detail.json()["rule_count"] == 0
    assert len(listing.json()["items"]) == 1
    assert SYNC_PASSWORD not in detail.text + listing.text
    assert "password_cipher" not in detail.text


async def test_rejected_target_422_keeps_saved(sync_admin, sync_db):
    saved = await create_target(sync_admin, sync_db)
    body = {**target_body(sync_db), "database": sync_db.db_name, "revision": saved["revision"]}
    tested = await sync_admin.post(f"{PREFIX}/targets/test", json=body)
    assert tested.status_code == 422
    assert tested.json()["details"]["items"][1]["code"] == "not_business"
    updated = await sync_admin.put(f"{PREFIX}/targets/{saved['id']}", json=body)
    assert updated.status_code == 422
    detail = (await sync_admin.get(f"{PREFIX}/targets/{saved['id']}")).json()
    assert detail["database"] == SYNC_DB and detail["revision"] == saved["revision"]


async def test_disable_enable_and_delete_in_use_409(sync_admin, sync_db, db, db_engine):
    saved = await create_target(sync_admin, sync_db)
    case = await build_case(db, db_engine, sync_db)
    target = await db.get(SyncTarget, saved["id"])
    rule = await case.rule(target)
    await db.commit()
    disabled = await sync_admin.post(
        f"{PREFIX}/targets/{target.id}/status",
        json={"status": "DISABLED", "revision": saved["revision"]},
    )
    assert disabled.status_code == 200 and disabled.json()["status"] == "DISABLED"
    assert disabled.json()["rule_count"] == 1
    enabled = await sync_admin.post(
        f"{PREFIX}/targets/{target.id}/status",
        json={"status": "ENABLED", "revision": disabled.json()["revision"]},
    )
    assert enabled.status_code == 200 and enabled.json()["status"] == "ENABLED"
    deleted = await sync_admin.delete(f"{PREFIX}/targets/{target.id}")
    assert deleted.status_code == 409
    assert deleted.json()["details"]["rules"] == [{"id": rule.id, "name": rule.name}]


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"database": SYNC_DB_B, "username": SYNC_USER_B}, "ACTIVE"),
        ({"host": "changed-sync.invalid"}, "PAUSED"),
        ({"port": 55433}, "DISABLED"),
        ({"schema": "missing_schema"}, "ACTIVE"),
    ],
)
async def test_referenced_target_location_cannot_redirect_cleanup(
    sync_admin, sync_db, db, db_engine, changes, status
):
    saved = await create_target(sync_admin, sync_db)
    case = await build_case(db, db_engine, sync_db)
    target = await db.get(SyncTarget, saved["id"])
    rule = await case.rule(target, status=status)
    await db.commit()
    references = [{"id": rule.id, "name": rule.name}]
    candidate = {**target_body(sync_db), **changes, "revision": saved["revision"]}
    assert any(candidate[key] != saved[key] for key in ("host", "port", "database", "schema"))
    response = await sync_admin.put(f"{PREFIX}/targets/{saved['id']}", json=candidate)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "sync_target_location_in_use"
    assert response.json()["details"]["rules"] == references
    unchanged = (await sync_admin.get(f"{PREFIX}/targets/{saved['id']}")).json()
    assert [unchanged[key] for key in ("host", "port", "database", "schema", "revision")] == [
        saved[key] for key in ("host", "port", "database", "schema", "revision")
    ]
    maintained = await sync_admin.put(
        f"{PREFIX}/targets/{saved['id']}",
        json={
            **target_body(sync_db),
            "name": "Maintained",
            "password": "",
            "revision": saved["revision"],
        },
    )
    assert maintained.status_code == 200, maintained.text
    assert maintained.json()["name"] == "Maintained"
    assert maintained.json()["revision"] == saved["revision"] + 1


async def test_unused_target_location_remains_editable(sync_admin, sync_db):
    saved = await create_target(sync_admin, sync_db)
    response = await sync_admin.put(
        f"{PREFIX}/targets/{saved['id']}",
        json={
            **target_body(sync_db),
            "database": SYNC_DB_B,
            "username": SYNC_USER_B,
            "revision": saved["revision"],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["database"] == SYNC_DB_B
    assert response.json()["revision"] == saved["revision"] + 1


async def test_delete_unused_target(sync_admin, sync_db):
    saved = await create_target(sync_admin, sync_db)
    assert (await sync_admin.delete(f"{PREFIX}/targets/{saved['id']}")).status_code == 204
    assert (await sync_admin.get(f"{PREFIX}/targets/{saved['id']}")).status_code == 404


async def test_blank_password_reuses_cipher_and_revision_conflicts(sync_admin, sync_db, db):
    saved = await create_target(sync_admin, sync_db)
    cipher = await db.scalar(select(SyncTarget.password_cipher).where(SyncTarget.id == saved["id"]))
    body = {**target_body(sync_db), "password": "", "revision": saved["revision"], "name": "PO 2"}
    updated = await sync_admin.put(f"{PREFIX}/targets/{saved['id']}", json=body)
    assert updated.status_code == 200 and updated.json()["revision"] == saved["revision"] + 1
    after = await db.scalar(
        select(SyncTarget.password_cipher).where(SyncTarget.id == saved["id"]),
    )
    assert after == cipher
    assert (await sync_admin.put(f"{PREFIX}/targets/{saved['id']}", json=body)).status_code == 409


async def test_runtime_validation_422(sync_admin):
    original = await sync_admin.get(f"{PREFIX}/settings/runtime")
    assert original.status_code == 200
    invalid = {**original.json(), "statement_timeout_seconds": 40, "job_timeout_seconds": 30}
    response = await sync_admin.put(f"{PREFIX}/settings/runtime", json=invalid)
    assert response.status_code == 422
    assert (await sync_admin.get(f"{PREFIX}/settings/runtime")).json() == DEFAULTS.model_dump()


async def test_runtime_revision_conflict_409(sync_admin):
    original = (await sync_admin.get(f"{PREFIX}/settings/runtime")).json()
    body = {**original, "poll_seconds": 2}
    response = await sync_admin.put(f"{PREFIX}/settings/runtime", json=body)
    assert response.status_code == 200 and response.json()["revision"] == 1
    conflict = await sync_admin.put(f"{PREFIX}/settings/runtime", json=body)
    assert conflict.status_code == 409
    assert (await sync_admin.get(f"{PREFIX}/settings/runtime")).json()["poll_seconds"] == 2


async def test_missing_key_returns_503(sync_admin, api, sync_db):
    api.app.state.settings = api.app.state.settings.model_copy(update={"data_source_key": None})
    for path in ("targets", "targets/test"):
        response = await sync_admin.post(f"{PREFIX}/{path}", json=target_body(sync_db))
        assert response.status_code == 503
        assert SYNC_PASSWORD not in response.text


async def test_every_sync_endpoint_requires_admin(api, db, line, mail):
    owner, _, _, admin = await approved_org(api, db, line, mail)
    try:
        routes = {
            path: operations
            for path, operations in api.app.openapi()["paths"].items()
            if path.startswith(PREFIX)
        }
        assert routes, "The sync router must be registered"
        for route, operations in routes.items():
            path = re.sub(r"\{[^}]+\}", "1", route)
            for method in operations.keys() & {"get", "post", "put", "patch", "delete"}:
                response = await owner.request(method.upper(), path, json={})
                assert response.status_code == 401, (method, path, response.text)
    finally:
        await owner.aclose()
        await admin.aclose()


async def test_audit_written_for_target_and_runtime(sync_admin, sync_db, db):
    await create_target(sync_admin, sync_db)
    response = await sync_admin.put(f"{PREFIX}/settings/runtime", json=DEFAULTS.model_dump())
    assert response.status_code == 200
    actions = list(await db.scalars(text("SELECT action FROM audit_log ORDER BY id")))
    assert actions.count("sync.target.save") == actions.count("sync.runtime.save") == 1
    audit = list(await db.scalars(text("SELECT row_to_json(a) FROM audit_log a")))
    assert SYNC_PASSWORD not in str(audit)


async def test_target_write_requires_csrf(sync_admin, sync_db):
    response = await sync_admin.post(
        f"{PREFIX}/targets",
        json=target_body(sync_db),
        headers={"X-Requested-With": ""},
    )
    assert response.status_code == 403
