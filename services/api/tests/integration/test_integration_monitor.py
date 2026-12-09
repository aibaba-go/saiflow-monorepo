import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.models import IntegrationNode, IntegrationQueryLog
from tests.integration.test_integration_apps import create
from tests.integration.test_integration_apps import grant as _grant
from tests.integration.test_integration_executor import query_case as _query_case
from tests.integration.test_integration_publish import po_target as _po_target
from tests.integration.test_integration_publish import reader_case as _reader_case
from tests.integration.test_integration_publish import rule_case as _rule_case
from tests.integration.test_integration_publish import sync_admin as _sync_admin
from tests.integration.test_integration_query_api import call
from tests.integration.test_integration_query_api import query_api_case as _query_api_case

pytestmark = pytest.mark.integration
po_target = _po_target
reader_case = _reader_case
rule_case = _rule_case
sync_admin = _sync_admin
grant = _grant
query_case = _query_case
query_api_case = _query_api_case
PATH = "/api/v1/admin/integration"


@pytest.fixture
async def monitor_case(sync_admin, grant, db):
    apps = [await create(sync_admin, name=name, grants=[grant]) for name in ("ERP", "Warehouse")]
    now = datetime.now(UTC)
    code = await db.scalar(
        text("SELECT rule_code FROM sync_rules WHERE id=:id"), {"id": grant["rule_id"]}
    )
    for index in range(100):
        status = 200 if index < 95 else 429 if index < 98 else 503
        db.add(
            IntegrationQueryLog(
                request_id=f"req-{index:03}",
                replica=f"query-{index % 2 + 1}",
                app_id=apps[index % 2]["id"],
                tenant_id=grant["tenant_id"],
                rule_code=code,
                created_at=now - timedelta(hours=1, seconds=100 - index),
                page=1,
                page_size=100,
                item_count=1 if status == 200 else None,
                duration_ms=index,
                status_code=status,
                error_code=None
                if status == 200
                else "integration_rate_limited"
                if status == 429
                else "integration_unavailable",
            )
        )
    await db.commit()
    return (
        apps,
        grant,
        code,
        {
            "from": (now - timedelta(hours=2)).isoformat(),
            "to": (now + timedelta(minutes=1)).isoformat(),
        },
    )


async def test_merged_stats_100_requests(sync_admin, monitor_case):
    response = await sync_admin.get(PATH + "/monitor", params=monitor_case[3])
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total"], body["success"], body["success_rate"], body["rate_limited"]) == (
        100,
        95,
        0.95,
        3,
    )
    assert body["p95_ms"] == pytest.approx(94.05)
    assert body["non_success_by_code"] == {
        "integration_rate_limited": 3,
        "integration_unavailable": 2,
    }
    assert sum(item["total"] for item in body["trend"]) == 100
    assert {item["app_name"] for item in body["by_app"]} == {"ERP", "Warehouse"}
    assert sum(item["total"] for item in body["by_app"]) == 100
    assert body["by_rule"][0]["rule_code"] == monitor_case[2]
    assert body["by_rule"][0]["total"] == 100
    assert all(app["app_secret"] not in response.text for app in monitor_case[0])


async def test_find_by_request_id_and_outcome(sync_admin, monitor_case):
    response = await sync_admin.get(
        PATH + "/logs", params={"request_id": "req-095", "outcome": "rate_limited"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == len(body["items"]) == 1
    item = body["items"][0]
    assert item["request_id"] == "req-095" and item["status_code"] == 429
    assert item["app_name"] == "Warehouse"
    assert (await sync_admin.get(PATH + "/logs", params={"outcome": "success"})).json()[
        "total"
    ] == 95
    assert (await sync_admin.get(PATH + "/logs", params={"outcome": "server_error"})).json()[
        "total"
    ] == 2
    response = await sync_admin.get(
        PATH + "/logs",
        params={
            "tenant_id": monitor_case[1]["tenant_id"],
            "rule_code": monitor_case[2],
            "app_id": monitor_case[0][0]["id"],
            "status_code": 200,
            "page": 2,
            "page_size": 10,
        },
    )
    assert response.json()["total"] == 48 and len(response.json()["items"]) == 10


async def test_auth_log_has_no_app_name(sync_admin, db):
    db.add(
        IntegrationQueryLog(request_id="unknown", replica="query-1", duration_ms=1, status_code=401)
    )
    await db.commit()
    response = await sync_admin.get(PATH + "/logs", params={"outcome": "auth"})
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["app_id"] is None
    assert response.json()["items"][0]["app_name"] is None


async def test_health_shows_backlog_and_unreachable_target_while_queries_succeed(
    query_api_case, reader_case, sync_admin, db
):
    assert (await call(query_api_case)).status_code == 200
    async with asyncio.timeout(5):
        while set(await db.scalars(select(IntegrationNode.replica))) != {"query-1", "query-2"}:
            await asyncio.sleep(0.01)
    await reader_case[0].job()
    now = datetime.now(UTC)
    db.add(
        IntegrationNode(
            replica="query-outage",
            version="test-sha",
            started_at=now,
            heartbeat_at=now,
            db_ok=True,
            targets={
                str(query_api_case["rule"]["target_id"]): {
                    "reachable": False,
                    "checked_at": (now + timedelta(seconds=1)).isoformat(),
                }
            },
        )
    )
    await db.commit()
    response = await sync_admin.get(PATH + "/monitor")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] == 1
    assert body["health"]["backlog"]["count"] == 1
    assert body["health"]["backlog"]["oldest_at"] is not None
    assert body["health"]["backlog"]["oldest_age_seconds"] >= 0
    assert body["health"]["targets"][0]["reachable"] is False
    assert len(body["health"]["nodes"]) == 3


async def test_stale_node_marked_not_alive(sync_admin, db):
    now = datetime.now(UTC)
    db.add(
        IntegrationNode(
            replica="dead",
            version="old",
            started_at=now - timedelta(days=1),
            heartbeat_at=now - timedelta(seconds=60),
            db_ok=True,
            targets={},
        )
    )
    await db.commit()
    response = await sync_admin.get(PATH + "/monitor")
    assert response.status_code == 200, response.text
    assert response.json()["health"]["nodes"][0]["alive"] is False


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-01-01T00:00:00Z", "to": "2026-03-01T00:00:00Z"},
        {"from": "2026-12-05T00:00:00Z", "to": "2026-12-04T00:00:00Z"},
        {"from": "2026-12-04T00:00:00"},
    ],
)
async def test_monitor_invalid_time_range_returns_422(sync_admin, params):
    response = await sync_admin.get(PATH + "/monitor", params=params)
    assert response.status_code == 422


async def test_log_filter_limits_and_empty_monitor(sync_admin):
    assert (await sync_admin.get(PATH + "/logs", params={"page_size": 101})).status_code == 422
    assert (await sync_admin.get(PATH + "/logs", params={"outcome": "invalid"})).status_code == 422
    response = await sync_admin.get(PATH + "/monitor")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == body["success"] == 0 and body["success_rate"] == 0
    assert body["p95_ms"] is None and body["health"]["backlog"]["count"] == 0


async def test_user_session_401(api, line):
    from tests.integration.db_fixtures import login

    await login(api, line)
    for suffix in ("/logs", "/monitor"):
        response = await api.get(PATH + suffix)
        assert response.status_code == 401
