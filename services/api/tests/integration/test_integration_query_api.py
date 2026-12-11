import json
from contextlib import AsyncExitStack
from datetime import UTC, datetime

import httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr
from sqlalchemy import text

from app.integration.runtime import IntegrationRuntime
from tests.integration.test_integration_apps import create
from tests.integration.test_integration_executor import query_case as _query_case
from tests.integration.test_integration_publish import po_target as _po_target
from tests.integration.test_integration_publish import publish
from tests.integration.test_integration_publish import reader_case as _reader_case
from tests.integration.test_integration_publish import rule_case as _rule_case
from tests.integration.test_integration_publish import sync_admin as _sync_admin
from tests.integration.test_sync_api_rules import PREFIX, create_rule

pytestmark = pytest.mark.integration
po_target = _po_target
reader_case = _reader_case
rule_case = _rule_case
sync_admin = _sync_admin
query_case = _query_case
PATH = "/api/integration/v1/query"


@pytest.fixture
async def query_api_case(sync_admin, reader_case, query_case, api, db):
    from app.query_main import create_query_app

    saved = await create_rule(sync_admin, *reader_case)
    configured = await sync_admin.put(
        f"{PREFIX}/rules/{saved['id']}/query-config",
        json={
            "config": query_case[2].model_dump(),
            "revision": saved["revision"],
        },
    )
    assert configured.status_code == 200, configured.text
    saved["revision"] += 1
    published = await publish(sync_admin, saved)
    assert published.status_code == 200, published.text
    rule = published.json()
    tenant_id = reader_case[0].tenant.id
    saved_app = await create(sync_admin, grants=[{"tenant_id": tenant_id, "rule_id": rule["id"]}])
    async with AsyncExitStack() as stack:
        clients, apps = [], []
        for replica in ("query-1", "query-2"):
            settings = api.app.state.settings.model_copy(
                update={
                    "db_user": "saiflow_v3_query",
                    "db_password": SecretStr("local-query"),
                    "query_replica": replica,
                }
            )
            app = create_query_app(settings)
            manager = await stack.enter_async_context(LifespanManager(app))
            client = await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=manager.app, raise_app_exceptions=False),
                    base_url="https://test",
                )
            )
            clients.append(client)
            apps.append(app)
        yield {
            "clients": clients,
            "apps": apps,
            "rule": rule,
            "app": saved_app,
            "body": {
                "ruleCode": rule["rule_code"],
                "tenantId": str(tenant_id),
                "from": "2026-12-01 00:00:00",
                "page": 1,
                "pageSize": 100,
            },
            "headers": {"APPID": saved_app["appid"], "appsecret": saved_app["app_secret"]},
            "writer": query_case[0],
        }


async def call(case, index=0, **changes):
    return await case["clients"][index].post(
        PATH, headers=case["headers"], json={**case["body"], **changes}
    )


async def runtime(db, **changes):
    value = IntegrationRuntime(**changes).model_dump()
    await db.execute(
        text(
            "INSERT INTO system_settings (key,value) "
            "VALUES ('integration.runtime',CAST(:v AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=excluded.value"
        ),
        {"v": json.dumps(value)},
    )
    await db.commit()


async def test_header_post_returns_nested_json_case_insensitive_headers(query_api_case):
    response = await call(query_api_case)
    assert response.status_code == 200, response.text
    body = response.json()
    assert list(body) == [
        "requestId",
        "ruleCode",
        "page",
        "pageSize",
        "hasMore",
        "items",
        "processing",
    ]
    assert len(body["processing"]) == len(body["items"])
    assert body["requestId"] == response.headers["X-Request-ID"]
    assert body["ruleCode"] == query_api_case["rule"]["rule_code"]
    assert body["items"] == [
        {
            "doc_no": "PO-1024",
            "amount": "1234.50",
            "flag": True,
            "payload": {"a": [1]},
            "lines": [{"row_no": 1, "sku": "A"}, {"row_no": 2, "sku": "B"}],
        }
    ]
    assert body["hasMore"] is False and response.headers["Cache-Control"] == "no-store"


async def test_get_does_not_query(query_api_case):
    response = await query_api_case["clients"][0].get(PATH, headers=query_api_case["headers"])
    assert response.status_code == 405


async def test_auth_checked_before_body(query_api_case, db):
    response = await query_api_case["clients"][0].post(PATH, content="not json")
    assert response.status_code == 401 and response.json()["code"] == "integration_unauthorized"
    row = (
        await db.execute(
            text(
                "SELECT app_id,tenant_id,rule_code FROM integration_query_logs WHERE request_id=:id"
            ),
            {"id": response.headers["X-Request-ID"]},
        )
    ).one()
    assert row == (None, None, None)


async def test_revoke_then_disable_on_two_instances(query_api_case, db):
    assert (await call(query_api_case)).status_code == 200
    await db.execute(text("DELETE FROM integration_app_grants"))
    await db.commit()
    assert [(await call(query_api_case, i)).status_code for i in range(2)] == [403, 403]
    await db.execute(text("UPDATE integration_apps SET enabled=false"))
    await db.commit()
    assert [(await call(query_api_case, i)).status_code for i in range(2)] == [401, 401]


async def test_disable_app_does_not_touch_sync(query_api_case, sync_admin, db):
    case = query_api_case
    grant = {"tenant_id": int(case["body"]["tenantId"]), "rule_id": case["rule"]["id"]}
    other = await create(sync_admin, name="Other", grants=[grant])
    await db.execute(
        text("UPDATE integration_apps SET enabled=false WHERE id=:id"), {"id": case["app"]["id"]}
    )
    await db.commit()
    assert (await call(case)).status_code == 401
    response = await case["clients"][1].post(
        PATH,
        headers={
            "appid": other["appid"],
            "appSecret": other["app_secret"],
        },
        json=case["body"],
    )
    assert response.status_code == 200, response.text
    assert (await (await case["writer"].execute("SELECT count(*) FROM header")).fetchone())[0] == 2


async def test_unpublish_blocks_both_instances_and_keeps_rows(query_api_case, db):
    await db.execute(text("UPDATE sync_rules SET api_published=false"))
    await db.commit()
    assert [(await call(query_api_case, i)).status_code for i in range(2)] == [404, 404]
    assert (
        await (await query_api_case["writer"].execute("SELECT count(*) FROM header")).fetchone()
    )[0] == 2


async def test_rate_shared_on_two_application_instances(query_api_case, db):
    await db.execute(text("UPDATE integration_apps SET rate_per_minute=3"))
    await db.commit()
    for index in range(3):
        response = await call(query_api_case, index % 2)
        assert response.status_code == 200, response.text
    response = await call(query_api_case, 1)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1


async def test_every_outcome_logged_safely(query_api_case, db, caplog):
    case = query_api_case
    responses = [await call(case), await call(case, timestemp=1796058000000)]
    responses.append(
        await case["clients"][0].post(
            PATH,
            headers={
                "appid": case["app"]["appid"],
                "appSecret": "wrong-secret-sensitive",
            },
            json=case["body"],
        )
    )
    responses.extend([await call(case, tenantId="99999"), await call(case, ruleCode="R_00000000")])
    await runtime(db, max_child_rows_per_document=1)
    responses.append(await call(case))
    await runtime(db)
    await db.execute(text("UPDATE integration_rate_windows SET count=60"))
    await db.commit()
    responses.append(await call(case))
    await db.execute(text("DELETE FROM integration_rate_windows"))
    await db.execute(text("UPDATE sync_targets SET status='DISABLED'"))
    await db.commit()
    responses.append(await call(case))
    await db.execute(text("UPDATE sync_targets SET status='ENABLED'"))
    await db.commit()
    await runtime(db, query_timeout_seconds=1)
    async with case["writer"].transaction():
        await case["writer"].execute("LOCK TABLE header IN ACCESS EXCLUSIVE MODE")
        responses.append(await call(case))
    assert [r.status_code for r in responses] == [200, 400, 401, 403, 404, 413, 429, 503, 504]
    for response in responses:
        row = (
            await db.execute(
                text(
                    "SELECT status_code,item_count,app_id,tenant_id,rule_code "
                    "FROM integration_query_logs WHERE request_id=:id"
                ),
                {"id": response.headers["X-Request-ID"]},
            )
        ).one()
        assert row[0] == response.status_code
        assert (row[1] == 1) if response.status_code == 200 else row[1] is None
        if response.status_code == 401:
            assert row[2] is None
        if response.status_code in (400, 401):
            assert row[3:] == (None, None)
    raw = str(
        (
            await db.execute(
                text("SELECT row_to_json(integration_query_logs) FROM integration_query_logs")
            )
        ).all()
    )
    for secret in (
        case["app"]["app_secret"],
        "wrong-secret-sensitive",
        "PO-1024",
        "1234.50",
        "appSecret",
    ):
        assert secret not in raw + caplog.text


async def test_query_openapi_uses_actual_request_schema(query_api_case):
    response = await query_api_case["clients"][0].get("/api/integration/v1/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    operation = spec["paths"][PATH]["post"]
    assert operation["operationId"] == "integrationQuery"
    props = operation["requestBody"]["content"]["application/json"]["schema"]["properties"]
    assert set(props) == {"ruleCode", "tenantId", "from", "timestemp", "page", "pageSize"}
    assert props["timestemp"]["anyOf"][0]["type"] == "integer"
    assert spec["components"]["securitySchemes"]["IntegrationAppSecret"]["name"] == "appSecret"
    assert operation["security"] == [{"IntegrationAppId": [], "IntegrationAppSecret": []}]


async def test_healthz_reports_db_down(query_api_case):
    client, app = query_api_case["clients"][0], query_api_case["apps"][0]
    response = await client.get("/api/integration/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok", "replica": "query-1"}
    engine, app.state.engine = app.state.engine, None
    try:
        assert (await client.get("/api/integration/healthz")).status_code == 503
    finally:
        app.state.engine = engine


@pytest.mark.parametrize("reader", [None, "saiflow_sync_test_writer"])
async def test_writer_queries_and_heartbeat_without_separate_reader(query_api_case, db, reader):
    from app.integration.heartbeat import heartbeat_once

    await db.execute(
        text(
            "UPDATE sync_targets SET reader_username=:reader, reader_password_cipher=NULL, "
            "revision=revision+1"
        ),
        {"reader": reader},
    )
    await db.commit()
    for index in (0, 1):
        response = await call(query_api_case, index)
        assert response.status_code == 200, response.text
        assert response.json()["items"]
        app = query_api_case["apps"][index]
        await heartbeat_once(
            app.state.settings, app.state.sessionmaker, app.state.pools, datetime.now(UTC)
        )
        targets = await db.scalar(
            text("SELECT targets FROM integration_nodes WHERE replica=:replica"),
            {"replica": f"query-{index + 1}"},
        )
        assert targets[str(query_api_case["rule"]["target_id"])]["reachable"]


async def test_heartbeat_upserts_node_and_purges_old_logs(query_api_case, db):
    from app.integration.heartbeat import heartbeat_once

    await db.execute(
        text(
            "INSERT INTO integration_query_logs "
            "(request_id,replica,duration_ms,status_code,created_at) "
            "VALUES ('old','query-1',1,200,now()-interval '31 days'),"
            "('recent','query-2',1,200,now())"
        )
    )
    await db.commit()
    app = query_api_case["apps"][0]
    await heartbeat_once(
        app.state.settings, app.state.sessionmaker, app.state.pools, datetime.now(UTC)
    )
    row = (
        await db.execute(
            text("SELECT db_ok,targets FROM integration_nodes WHERE replica='query-1'")
        )
    ).one()
    assert row[0] and row[1][str(query_api_case["rule"]["target_id"])]["reachable"]
    assert (
        await db.scalar(text("SELECT count(*) FROM integration_query_logs WHERE request_id='old'"))
        == 0
    )
    assert (
        await db.scalar(
            text("SELECT count(*) FROM integration_query_logs WHERE request_id='recent'")
        )
        == 1
    )


async def test_unexpected_exception_does_not_log_sensitive_exception(
    query_api_case, monkeypatch, caplog
):
    async def failed(*args, **kwargs):
        raise RuntimeError("password=secret-connection-value business-json-sensitive")

    monkeypatch.setattr("app.query_main.query_consumptions", failed)
    response = await call(query_api_case)
    assert response.status_code == 503
    assert "secret-connection-value" not in response.text + caplog.text
    assert "business-json-sensitive" not in response.text + caplog.text
