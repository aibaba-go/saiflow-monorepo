from copy import deepcopy

import psycopg
import pytest
from sqlalchemy import select, text

from app.models import (
    DocumentTemplateVersion,
    Organization,
    SyncEvent,
    SyncRule,
    SyncRuleVersion,
    Tenant,
)
from app.sync.worker import TargetPool, run_once
from tests.integration.sync_fixtures import SYNC_DB_B, SYNC_USER_B, conninfo
from tests.integration.sync_helpers import build_case
from tests.integration.test_sync_api_targets import PREFIX, create_target
from tests.integration.test_sync_api_targets import sync_admin as _sync_admin
from tests.integration.test_sync_executor import po_target as _po_target
from tests.unit.sync.helpers import po_config

pytestmark = pytest.mark.integration
sync_admin = _sync_admin
po_target = _po_target


@pytest.fixture
async def other_po_target(sync_db):
    async with await psycopg.AsyncConnection.connect(
        **conninfo(sync_db, SYNC_DB_B),
        autocommit=True,
    ) as conn:
        await conn.execute(
            "CREATE TABLE po_header (saiflow_job_id text PRIMARY KEY, tenant_id bigint NOT NULL, "
            "po_no varchar(50) NOT NULL, order_date date, vendor varchar(200), "
            "total_amount numeric(14,2), pay_status char(1), official_at timestamptz NOT NULL, "
            "erp_status text)"
        )
        await conn.execute(
            "CREATE TABLE po_lines (saiflow_job_id text NOT NULL REFERENCES po_header, "
            "row_no int NOT NULL, po_no varchar(50), sku varchar(50) NOT NULL, "
            "qty numeric(12,3), unit_price numeric(14,2), PRIMARY KEY (saiflow_job_id, row_no))"
        )
        try:
            yield conn
        finally:
            await conn.execute("DROP TABLE po_lines, po_header")


@pytest.fixture
async def rule_case(sync_admin, po_target, db, db_engine, sync_db):
    case = await build_case(db, db_engine, sync_db)
    target = await create_target(sync_admin, sync_db)
    return case, target


def rule_body(case, target, **changes):
    return {
        "name": "PO rule",
        "description": "Purchase order synchronization",
        "target_id": target["id"],
        "template_id": case.template.id,
        "tenant_id": None,
        "config": po_config(),
        **changes,
    }


async def create_rule(client, case, target, **changes):
    response = await client.post(f"{PREFIX}/rules", json=rule_body(case, target, **changes))
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_two_step_rule_version_1(sync_admin, rule_case, db):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    assert saved["version"] == saved["revision"] == 1
    assert saved["status"] == "ACTIVE" and saved["step_count"] == 2
    assert saved["last_success_at"] is saved["last_failure_at"] is None
    assert saved["failed_count"] == 0
    versions = (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}/versions")).json()["items"]
    assert len(versions) == 1 and versions[0]["config"] == saved["config"]
    assert (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json() == saved
    listing = await sync_admin.get(f"{PREFIX}/rules", params={"target_id": target["id"]})
    assert listing.status_code == 200 and listing.json()["items"] == [saved]
    assert (
        await db.scalar(text("SELECT count(*) FROM audit_log WHERE action='sync.rule.save'")) == 1
    )


async def test_save_paused_status_atomically_and_preserve_it_on_plain_edit(
    sync_admin, rule_case, db
):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target, status="PAUSED")
    assert saved["status"] == "PAUSED" and saved["revision"] == 1
    stored = await db.get(SyncRule, saved["id"])
    assert stored.status == "PAUSED"
    edited = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}",
        json=rule_body(case, target, revision=1, name="Paused edit"),
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "PAUSED"
    resumed = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}",
        json=rule_body(case, target, revision=2, status="ACTIVE"),
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "ACTIVE"


async def test_concurrent_edit_conflict_and_worker_uses_version_2(sync_admin, rule_case, db):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    edited = deepcopy(saved["config"])
    edited["steps"][0]["columns"][2]["source"] = {"kind": "const", "value": "PO-V2"}
    body = rule_body(case, target, config=edited, revision=saved["revision"])
    updated = await sync_admin.put(f"{PREFIX}/rules/{saved['id']}", json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == updated.json()["revision"] == 2
    assert (await sync_admin.put(f"{PREFIX}/rules/{saved['id']}", json=body)).status_code == 409
    previous = await db.get(SyncRuleVersion, (saved["id"], 1))
    assert previous.config == saved["config"]
    job = await case.job()
    pool = TargetPool(case.settings)
    try:
        assert await run_once(case.maker, case.settings, pool) == 1
    finally:
        await pool.close_all()
    event = await db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    assert event.status == "SUCCEEDED" and event.rule_version == 2
    summary = (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json()
    assert summary["last_success_at"] is not None and summary["failed_count"] == 0


async def test_header_lines_preset_and_sql_example_api(sync_admin, rule_case):
    case, target = rule_case
    body = {
        "target_id": target["id"],
        "template_id": case.template.id,
        "preset": "HEADER_LINES",
        "mode": "FIELDS",
        "step_tables": ["po_header", "po_lines"],
        "detail_table": "items.goods",
    }
    response = await sync_admin.post(f"{PREFIX}/rules/presets", json=body)
    assert response.status_code == 200, response.text
    header, lines = response.json()["config"]["steps"]
    assert header["grain"]["kind"] == "DOCUMENT"
    assert lines["grain"]["kind"] == "LINE" and lines["grain"]["table"] == "items.goods"
    assert header["link_column"] == lines["link_column"] == "saiflow_job_id"
    assert lines["row_no_column"] == "row_no"
    assert next(c for c in header["columns"] if c["column"] == "po_no")["source"] == {
        "kind": "field",
        "path": "header.po_no",
    }
    example = await sync_admin.post(
        f"{PREFIX}/rules/sql-example",
        json={
            "target_id": target["id"],
            "template_id": case.template.id,
            "table": "po_lines",
            "detail_table": "items.goods",
        },
    )
    assert example.status_code == 200
    assert "src_items__goods" in example.json()["write"]
    assert "sys__job_id" in example.json()["delete"]
    sql_preset = await sync_admin.post(f"{PREFIX}/rules/presets", json={**body, "mode": "SQL"})
    validation = await sync_admin.post(
        f"{PREFIX}/rules/validate",
        json={
            "target_id": target["id"],
            "template_id": case.template.id,
            "config": sql_preset.json()["config"],
        },
    )
    assert validation.status_code == 200 and validation.json()["errors"] == []


async def test_preview_shows_raw_value_and_error_without_target_connection(
    sync_admin,
    rule_case,
    monkeypatch,
):
    case, target = rule_case
    job = await case.job(register=False)
    table = (await sync_admin.get(f"{PREFIX}/targets/{target['id']}/tables/po_header")).json()

    async def forbidden(*args, **kwargs):
        raise AssertionError("Offline preview must not connect to the target")

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", forbidden)
    body = {
        "template_id": case.template.id,
        "config": po_config(),
        "job_id": job.id,
        "step_key": "header",
        "table_columns": table,
    }
    preview = await sync_admin.post(f"{PREFIX}/rules/preview", json=body)
    assert preview.status_code == 200, preview.text
    cells = preview.json()["steps"][0]["rows"][0]
    amount = next(c for c in cells if c["column"] == "total_amount")
    assert amount == {
        "column": "total_amount",
        "raw": "฿1,234.505",
        "value": "1234.51",
        "error": None,
    }
    column = next(c for c in table["columns"] if c["name"] == "total_amount")
    column.update(data_type="integer", precision=32, scale=0)
    failed = await sync_admin.post(f"{PREFIX}/rules/preview", json=body)
    amount = next(c for c in failed.json()["steps"][0]["rows"][0] if c["column"] == "total_amount")
    assert amount["error"] and amount["value"] is None


async def test_ddl_suggestion_creates_nothing(sync_admin, rule_case, po_target):
    case, _ = rule_case
    conn, _ = po_target
    count_sql = "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
    before = await (await conn.execute(count_sql)).fetchone()
    response = await sync_admin.get(f"{PREFIX}/templates/{case.template.id}/ddl-suggestion")
    assert response.status_code == 200 and "saiflow_job_id" in response.json()["sql"]
    assert "CREATE TABLE" in response.json()["sql"]
    assert await (await conn.execute(count_sql)).fetchone() == before


async def test_upsert_without_unique_422_fix(sync_admin, rule_case, po_target):
    case, target = rule_case
    conn, _ = po_target
    await conn.execute("ALTER TABLE po_lines DROP CONSTRAINT po_lines_pkey")
    response = await sync_admin.post(f"{PREFIX}/rules", json=rule_body(case, target))
    assert response.status_code == 422, response.text
    issue = next(
        e for e in response.json()["details"]["errors"] if e["code"] == "sync_unique_missing"
    )
    assert issue["fix"] == "ALTER TABLE po_lines ADD UNIQUE (saiflow_job_id, row_no)"


async def test_invalid_mapping_422_rule_unchanged_and_validation_200(sync_admin, rule_case):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    bad = deepcopy(saved["config"])
    bad["steps"][0]["columns"][2]["source"]["path"] = "header.foo"
    validation = await sync_admin.post(
        f"{PREFIX}/rules/validate",
        json={
            "target_id": target["id"],
            "template_id": case.template.id,
            "config": bad,
        },
    )
    assert validation.status_code == 200
    assert validation.json()["errors"][0]["code"] == "sync_source_missing"
    response = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}",
        json=rule_body(
            case,
            target,
            config=bad,
            revision=saved["revision"],
        ),
    )
    assert response.status_code == 422
    assert (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json() == saved


async def test_no_enabled_target_409(sync_admin, rule_case):
    case, target = rule_case
    await sync_admin.post(
        f"{PREFIX}/targets/{target['id']}/status",
        json={
            "status": "DISABLED",
            "revision": target["revision"],
        },
    )
    for path, body in (
        ("rules", rule_body(case, target)),
        (
            "rules/presets",
            {
                "target_id": target["id"],
                "template_id": case.template.id,
                "preset": "BLANK",
                "mode": "FIELDS",
                "step_tables": [],
            },
        ),
    ):
        response = await sync_admin.post(f"{PREFIX}/{path}", json=body)
        assert response.status_code == 409 and response.json()["code"] == "sync_no_target"


async def test_copy_to_other_target(sync_admin, rule_case, other_po_target):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    other = await case.target(name="Other", database=SYNC_DB_B, username=SYNC_USER_B)
    await case.db.commit()
    response = await sync_admin.post(
        f"{PREFIX}/rules/{saved['id']}/copy",
        json={
            "name": "PO copy",
            "target_id": other.id,
        },
    )
    assert response.status_code == 201, response.text
    copied = response.json()
    assert copied["id"] != saved["id"] and copied["target_id"] == other.id
    assert copied["version"] == copied["revision"] == 1 and copied["config"] == saved["config"]


async def test_target_id_immutable(sync_admin, rule_case):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    response = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}",
        json=rule_body(
            case,
            target,
            target_id=target["id"] + 100,
            revision=1,
        ),
    )
    assert response.status_code == 422 and response.json()["code"] == "sync_rule_target_immutable"


async def test_sample_job_values_and_views_use_confirmed_template_version(
    sync_admin, rule_case, db
):
    case, _ = rule_case
    job = await case.job(register=False)
    version = DocumentTemplateVersion(
        template_id=case.template.id,
        version=2,
        name="PO v2",
        groups=[],
        content_hash="v2",
    )
    db.add(version)
    await db.flush()
    case.template.current_version_id = version.id
    await db.commit()
    samples = await sync_admin.get(f"{PREFIX}/templates/{case.template.id}/sample-jobs")
    assert samples.status_code == 200
    assert samples.json()["items"][0]["job_id"] == job.id
    assert samples.json()["items"][0]["template_version"] == 1
    response = await sync_admin.get(f"{PREFIX}/templates/{case.template.id}/sample-jobs/{job.id}")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["values"]["header.po_no"] == "PO-0012"
    assert len(result["values"]["items.goods"]) == 2
    document = next(v for v in result["views"] if v["name"] == "src_document")
    assert len(document["rows"]) == 1
    assert result["sys"]["template_version"] == 1
    job.review_status = "UNREVIEWED"
    job.official_at = None
    await db.commit()
    assert (
        await sync_admin.get(
            f"{PREFIX}/templates/{case.template.id}/sample-jobs/{job.id}",
        )
    ).status_code == 404


async def test_sources_and_table_metadata(sync_admin, rule_case):
    case, target = rule_case
    response = await sync_admin.get(f"{PREFIX}/templates/{case.template.id}/sources")
    assert response.status_code == 200, response.text
    sources = response.json()
    assert any(f["path"] == "header.po_no" for f in sources["fields"])
    assert sources["tables"][0]["path"] == "items.goods"
    assert any(s["name"] == "job_id" for s in sources["sys"])
    assert any(v["name"] == "src_items__goods" for v in sources["views"])
    tables = await sync_admin.get(f"{PREFIX}/targets/{target['id']}/tables")
    assert tables.status_code == 200 and {t["name"] for t in tables.json()["items"]} == {
        "po_header",
        "po_lines",
    }
    detail = await sync_admin.get(f"{PREFIX}/targets/{target['id']}/tables/po_lines")
    assert detail.status_code == 200
    assert detail.json()["uniques"] == [["saiflow_job_id", "row_no"]]


async def test_pause_resume_and_rule_status_revision_conflict(sync_admin, rule_case):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    response = await sync_admin.post(
        f"{PREFIX}/rules/{saved['id']}/status",
        json={
            "status": "PAUSED",
            "revision": saved["revision"],
        },
    )
    assert response.status_code == 200 and response.json()["status"] == "PAUSED"
    assert response.json()["version"] == 1 and response.json()["revision"] == 2
    stale = await sync_admin.post(
        f"{PREFIX}/rules/{saved['id']}/status",
        json={
            "status": "ACTIVE",
            "revision": 1,
        },
    )
    assert stale.status_code == 409


async def test_invalid_tenant_422_not_database_error(sync_admin, rule_case, db):
    case, target = rule_case
    response = await sync_admin.post(
        f"{PREFIX}/rules", json=rule_body(case, target, tenant_id=999999)
    )
    assert response.status_code == 422
    assert await db.scalar(select(SyncRule.id)) is None


async def test_preview_invalid_column_returns_actionable_422(sync_admin, rule_case):
    case, target = rule_case
    job = await case.job(register=False)
    table = (await sync_admin.get(f"{PREFIX}/targets/{target['id']}/tables/po_header")).json()
    bad = po_config()
    bad["steps"][0]["columns"][0]["column"] = "missing"
    response = await sync_admin.post(
        f"{PREFIX}/rules/preview",
        json={
            "template_id": case.template.id,
            "config": bad,
            "job_id": job.id,
            "step_key": "header",
            "table_columns": table,
        },
    )
    assert response.status_code == 422
    assert any(e["code"] == "sync_column_missing" for e in response.json()["details"]["errors"])


@pytest.mark.parametrize("steps", [None, 42, "invalid", {}])
async def test_preview_malformed_steps_returns_422(sync_admin, rule_case, steps):
    case, target = rule_case
    job = await case.job(register=False)
    table = (await sync_admin.get(f"{PREFIX}/targets/{target['id']}/tables/po_header")).json()
    response = await sync_admin.post(
        f"{PREFIX}/rules/preview",
        json={
            "template_id": case.template.id,
            "config": {"steps": steps},
            "job_id": job.id,
            "step_key": "header",
            "table_columns": table,
        },
    )
    assert response.status_code == 422, response.text


async def test_copy_blank_name_returns_422(sync_admin, rule_case):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    response = await sync_admin.post(f"{PREFIX}/rules/{saved['id']}/copy", json={"name": " "})
    assert response.status_code == 422, response.text


@pytest.fixture
async def org_tenant(db):
    tenant = Tenant(kind="organization")
    db.add(tenant)
    await db.flush()
    db.add(Organization(tenant_id=tenant.id, name="Siam Parts", contact_phone="020000000"))
    await db.commit()
    return tenant


async def test_rule_out_shows_tenant_name(sync_admin, rule_case, org_tenant):
    case, target = rule_case
    org_rule = await create_rule(sync_admin, case, target, tenant_id=org_tenant.id)
    assert org_rule["tenant"] == {
        "tenant_id": org_tenant.id,
        "kind": "organization",
        "name": "Siam Parts",
        "email": None,
    }
    personal = await create_rule(
        sync_admin, case, target, name="Personal", tenant_id=case.tenant.id
    )
    assert personal["tenant"]["kind"] == "personal"
    assert personal["tenant"]["name"] == "PO Owner"
    everyone = await create_rule(sync_admin, case, target, name="Everyone")
    assert everyone["tenant"] is None
    items = (await sync_admin.get(f"{PREFIX}/rules")).json()["items"]
    assert [item["tenant"] for item in items] == [
        org_rule["tenant"],
        personal["tenant"],
        None,
    ]


async def test_copy_keeps_or_changes_tenant(sync_admin, rule_case, org_tenant):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target, tenant_id=case.tenant.id)
    copy = f"{PREFIX}/rules/{saved['id']}/copy"
    kept = await sync_admin.post(copy, json={"name": "Kept"})
    assert kept.status_code == 201, kept.text
    assert kept.json()["tenant_id"] == case.tenant.id
    changed = await sync_admin.post(copy, json={"name": "Changed", "tenant_id": org_tenant.id})
    assert changed.status_code == 201, changed.text
    assert changed.json()["tenant_id"] == org_tenant.id
    everyone = await sync_admin.post(copy, json={"name": "Everyone", "tenant_id": None})
    assert everyone.status_code == 201, everyone.text
    assert everyone.json()["tenant_id"] is None
    original = (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json()
    assert original["tenant_id"] == case.tenant.id
    missing = await sync_admin.post(copy, json={"name": "Missing", "tenant_id": 999999})
    assert missing.status_code == 422 and missing.json()["code"] == "sync_tenant_missing"


async def test_edit_tenant_only_affects_new_registrations(
    sync_admin, rule_case, org_tenant, po_target, db
):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target, tenant_id=case.tenant.id)
    synced = await case.job()
    pool = TargetPool(case.settings)
    try:
        assert await run_once(case.maker, case.settings, pool) == 1
    finally:
        await pool.close_all()
    response = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}",
        json={**rule_body(case, target, tenant_id=org_tenant.id), "revision": saved["revision"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2 and response.json()["tenant"]["name"] == "Siam Parts"
    await case.job()
    events = (await db.scalars(select(SyncEvent).where(SyncEvent.rule_id == saved["id"]))).all()
    assert [event.job_id for event in events] == [synced.id]
    conn = po_target[0]
    rows = await (await conn.execute("SELECT saiflow_job_id FROM po_header")).fetchall()
    assert rows == [(synced.id,)]
