from copy import deepcopy

import pytest
from sqlalchemy import text

from tests.integration.test_sync_api_rules import (
    PREFIX,
    create_rule,
)
from tests.integration.test_sync_api_rules import (
    po_target as _po_target,
)
from tests.integration.test_sync_api_rules import (
    rule_case as _rule_case,
)
from tests.integration.test_sync_api_rules import (
    sync_admin as _sync_admin,
)

pytestmark = pytest.mark.integration
po_target = _po_target
rule_case = _rule_case
sync_admin = _sync_admin


async def config_case(client, case):
    context, target = case
    saved = await create_rule(client, context, target)
    path = f"{PREFIX}/rules/{saved['id']}/query-config"
    return saved, path


async def test_get_returns_derived_then_saved(sync_admin, rule_case, db):
    saved, path = await config_case(sync_admin, rule_case)
    response = await sync_admin.get(path)
    assert response.status_code == 200, response.text
    initial = response.json()
    assert initial["derived"]
    assert initial["config"]["children"][0]["name"] == "lines"
    assert initial["tables"]["po_header"]["uniques"] == [["saiflow_job_id"]]
    assert await db.scalar(text("SELECT query_config FROM sync_rules")) is None
    cfg = deepcopy(initial["config"])
    cfg["children"][0]["name"] = "items"
    put = await sync_admin.put(path, json={"config": cfg, "revision": saved["revision"]})
    assert put.status_code == 200, put.text
    after = (await sync_admin.get(path)).json()
    assert not after["derived"]
    assert after["config"]["children"][0]["name"] == "items"
    rule = (await sync_admin.get(f"{PREFIX}/rules/{saved['id']}")).json()
    assert rule["revision"] == saved["revision"] + 1
    assert (
        await db.scalar(
            text("SELECT count(*) FROM audit_log WHERE action='sync.rule.query_config'")
        )
        == 1
    )


async def test_put_invalid_config_returns_422_and_keeps_old(sync_admin, rule_case):
    saved, path = await config_case(sync_admin, rule_case)
    response = await sync_admin.get(path)
    assert response.status_code == 200, response.text
    cfg = response.json()["config"]
    valid = await sync_admin.put(path, json={"config": cfg, "revision": saved["revision"]})
    assert valid.status_code == 200, valid.text
    bad = deepcopy(cfg)
    bad["children"][0]["link_column"] = "not_a_column"
    invalid = await sync_admin.put(path, json={"config": bad, "revision": saved["revision"] + 1})
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "integration_config_invalid"
    assert any(
        i["code"] == "integration_column_missing" for i in invalid.json()["details"]["issues"]
    )
    assert (await sync_admin.get(path)).json()["config"] == cfg


async def test_query_config_stale_revision_and_deleting(sync_admin, rule_case, db):
    saved, path = await config_case(sync_admin, rule_case)
    response = await sync_admin.get(path)
    assert response.status_code == 200, response.text
    body = {"config": response.json()["config"], "revision": saved["revision"]}
    assert (await sync_admin.put(path, json=body)).status_code == 200
    assert (await sync_admin.put(path, json=body)).status_code == 409
    await db.execute(text("UPDATE sync_rules SET status='DELETING'"))
    await db.commit()
    body["revision"] += 1
    deleting = await sync_admin.put(path, json=body)
    assert deleting.status_code == 409
    assert deleting.json()["code"] == "sync_rule_deleting"


async def test_catalog_includes_nonunique_indexes_but_not_partial_or_expression(sync_conn):
    from app.sync.catalog import read_tables

    await sync_conn.execute(
        "CREATE TABLE indexed_sample (tenant_id bigint, at timestamptz, value text)"
    )
    await sync_conn.execute("CREATE INDEX ON indexed_sample (tenant_id, at)")
    await sync_conn.execute("CREATE INDEX ON indexed_sample (at) WHERE tenant_id = 1")
    await sync_conn.execute("CREATE INDEX ON indexed_sample ((lower(value)))")
    table = (await read_tables(sync_conn, "public"))["indexed_sample"]
    assert table.indexes == [("tenant_id", "at")]
    assert table.uniques == []


async def test_query_config_requires_admin(api, line):
    from tests.integration.db_fixtures import login

    await login(api, line)
    assert (await api.get(f"{PREFIX}/rules/1/query-config")).status_code == 401
