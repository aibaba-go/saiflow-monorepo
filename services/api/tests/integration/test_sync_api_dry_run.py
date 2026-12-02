import pytest
from sqlalchemy import func, select

from app.models import SyncEvent
from tests.integration.sync_fixtures import SYNC_PASSWORD
from tests.integration.test_sync_api_rules import rule_case as _rule_case
from tests.integration.test_sync_api_targets import PREFIX
from tests.integration.test_sync_api_targets import sync_admin as _sync_admin
from tests.integration.test_sync_executor import po_target as _po_target
from tests.unit.sync.helpers import po_config

pytestmark = pytest.mark.integration
rule_case = _rule_case
sync_admin = _sync_admin
po_target = _po_target


def dry_run_body(case, target, job, config=None):
    return {
        "target_id": target["id"],
        "template_id": case.template.id,
        "job_id": job.id,
        "config": config if config is not None else po_config(),
    }


async def test_dry_run_two_steps_rolls_back(sync_admin, rule_case, po_target, db):
    case, target = rule_case
    job = await case.job(register=False)
    conn, _ = po_target
    await conn.execute(
        "INSERT INTO po_header(saiflow_job_id,tenant_id,po_no,official_at) VALUES (%s,%s,%s,%s)",
        (job.id, job.tenant_id, "ORIGINAL", job.official_at),
    )
    await conn.execute(
        "INSERT INTO po_lines(saiflow_job_id,row_no,sku) VALUES (%s,1,'OLD')", (job.id,)
    )
    config = po_config()
    for step in config["steps"]:
        step["write"] = "REPLACE"
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run",
        json=dry_run_body(
            case,
            target,
            job,
            config,
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] and response.json()["error"] is None
    assert [
        (step["key"], step["deleted"], step["written"]) for step in response.json()["steps"]
    ] == [
        ("header", 1, 1),
        ("lines", 1, 2),
    ]
    assert await (await conn.execute("SELECT po_no FROM po_header")).fetchall() == [("ORIGINAL",)]
    assert await (await conn.execute("SELECT sku FROM po_lines")).fetchall() == [("OLD",)]
    assert await db.scalar(select(func.count()).select_from(SyncEvent)) == 0


async def test_dry_run_shows_constraint_error(sync_admin, rule_case, po_target):
    case, target = rule_case
    job = await case.job(register=False)
    conn, _ = po_target
    await conn.execute("ALTER TABLE po_lines ADD COLUMN required_extra text NOT NULL")
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run", json=dry_run_body(case, target, job)
    )
    assert response.status_code == 200, response.text
    assert not response.json()["ok"]
    assert response.json()["error"]["step"] == "lines"
    assert response.json()["error"]["sqlstate"] == "23502"
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)


async def test_example_sql_dry_run_succeeds(sync_admin, rule_case, po_target):
    case, target = rule_case
    job = await case.job(register=False)
    preset = await sync_admin.post(
        f"{PREFIX}/rules/presets",
        json={
            "target_id": target["id"],
            "template_id": case.template.id,
            "preset": "HEADER_LINES",
            "mode": "SQL",
            "step_tables": ["po_header", "po_lines"],
            "detail_table": "items.goods",
        },
    )
    assert preset.status_code == 200
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run",
        json=dry_run_body(
            case,
            target,
            job,
            preset.json()["config"],
        ),
    )
    assert response.status_code == 200 and response.json()["ok"], response.text
    header, lines = response.json()["steps"]
    assert header["written"] == 1 and lines["written"] == 2
    assert "INSERT INTO" in header["sql"]
    assert "params" in header and "views" in lines
    assert any(v["name"] == "src_items__goods" for v in lines["views"])
    conn, _ = po_target
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)
    assert await (
        await conn.execute(
            "SELECT count(*) FROM pg_tables WHERE tablename LIKE 'src_%'",
        )
    ).fetchone() == (0,)


async def test_dry_run_disabled_target_409(sync_admin, rule_case):
    case, target = rule_case
    job = await case.job(register=False)
    await sync_admin.post(
        f"{PREFIX}/targets/{target['id']}/status",
        json={
            "status": "DISABLED",
            "revision": target["revision"],
        },
    )
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run", json=dry_run_body(case, target, job)
    )
    assert response.status_code == 409 and response.json()["code"] == "sync_target_disabled"


async def test_dry_run_nonofficial_job_404(sync_admin, rule_case):
    case, target = rule_case
    job = await case.job(register=False)
    job.review_status = "UNREVIEWED"
    job.official_at = None
    await case.db.commit()
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run", json=dry_run_body(case, target, job)
    )
    assert response.status_code == 404


async def test_dry_run_invalid_rule_422(sync_admin, rule_case):
    case, target = rule_case
    job = await case.job(register=False)
    config = po_config()
    config["steps"][0]["columns"][0]["source"] = {"kind": "field", "path": "header.foo"}
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run",
        json=dry_run_body(
            case,
            target,
            job,
            config,
        ),
    )
    assert response.status_code == 422


async def test_dry_run_error_scrubs_password(sync_admin, rule_case, po_target):
    case, target = rule_case
    job = await case.job(po_no=SYNC_PASSWORD, register=False)
    conn, _ = po_target
    await conn.execute("ALTER TABLE po_header ADD COLUMN required_extra text NOT NULL")
    response = await sync_admin.post(
        f"{PREFIX}/rules/dry-run", json=dry_run_body(case, target, job)
    )
    assert response.status_code == 200 and not response.json()["ok"]
    assert SYNC_PASSWORD not in response.text
