from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.integration.test_integration_apps import create
from tests.integration.test_integration_consumption_admin import PATH
from tests.integration.test_integration_consumption_admin import po_target as _po_target
from tests.integration.test_integration_consumption_admin import query_api_case as _query_api_case
from tests.integration.test_integration_consumption_admin import query_case as _query_case
from tests.integration.test_integration_consumption_admin import reader_case as _reader_case
from tests.integration.test_integration_consumption_admin import rule_case as _rule_case
from tests.integration.test_integration_consumption_admin import sync_admin as _sync_admin
from tests.integration.test_integration_consumption_query import add_documents, report
from tests.integration.test_integration_query_api import call, runtime

pytestmark = pytest.mark.integration
po_target, reader_case, rule_case = _po_target, _reader_case, _rule_case
sync_admin, query_case, query_api_case = _sync_admin, _query_case, _query_api_case
MONITOR = "/api/v1/admin/integration/consumption-monitor"


async def test_observed_ten_records_six_three_one(query_api_case, sync_admin, db):
    case = query_api_case
    await add_documents(case, 9)
    first, repeated = await call(case), await call(case, 1)
    assert first.status_code == repeated.status_code == 200
    assert len(first.json()["processing"]) == 10
    assert first.json()["processing"] == repeated.json()["processing"]
    for index, metadata in enumerate(first.json()["processing"][:9]):
        assert (await report(case, metadata, success=index < 6)).status_code == 200
    assert (await report(case, first.json()["processing"][6], index=1)).json()["duplicate"]
    response = await sync_admin.get(MONITOR)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["observed_total"] == 10
    assert data["by_status"] == {
        "PENDING": 1,
        "RETRY_PENDING": 3,
        "SUCCEEDED": 6,
        "EXHAUSTED": 0,
        "DELETED": 0,
    }
    assert data["observed_retry_count"] == data["current_retry_count"] == 3
    assert data["verification"] == "complete" and data["checked_at"]
    assert data["exhausted_count"] == 0
    assert await db.scalar(text("SELECT count(*) FROM integration_query_logs")) == 12
    assert (await sync_admin.get("/api/v1/admin/integration/monitor")).json()["total"] == 12
    assert case["app"]["app_secret"] not in response.text


async def test_current_retry_live_validation(query_api_case, sync_admin):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    assert (await report(case, metadata)).status_code == 200
    assert (await sync_admin.get(MONITOR)).json()["current_retry_count"] == 1
    detail = await sync_admin.get(f"{PATH}/{metadata['recordId']}")
    assert detail.json()["current_version"] is True
    await case["writer"].execute(
        "UPDATE lines SET sku='New version' WHERE tenant_id=1 AND row_no=2"
    )
    changed = await sync_admin.get(MONITOR)
    assert (
        changed.json()["observed_retry_count"] == 1 and changed.json()["current_retry_count"] == 0
    )
    assert (await sync_admin.get(f"{PATH}/{metadata['recordId']}")).json()[
        "current_version"
    ] is False
    new = (await call(case)).json()["processing"][0]
    assert (await report(case, new)).status_code == 200
    data = (await sync_admin.get(MONITOR)).json()
    assert data["observed_retry_count"] == 2 and data["current_retry_count"] == 1
    await case["writer"].execute("DELETE FROM header WHERE job_id='j1'")
    assert (await sync_admin.get(MONITOR)).json()["current_retry_count"] == 0
    assert (await sync_admin.get(PATH)).json()["total"] == 2


async def test_unavailable_is_null_and_recovery_does_not_write(query_api_case, sync_admin, db):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    assert (await report(case, metadata)).status_code == 200
    await runtime(db, query_timeout_seconds=1)
    async with case["writer"].transaction():
        await case["writer"].execute("LOCK TABLE header IN ACCESS EXCLUSIVE MODE")
        failed = await sync_admin.get(MONITOR)
        assert failed.status_code == 200, failed.text
        assert failed.json()["current_retry_count"] is None
        assert (
            failed.json()["checked_at"] is None and failed.json()["verification"] == "unavailable"
        )
        detail = await sync_admin.get(f"{PATH}/{metadata['recordId']}")
        assert detail.json()["current_version"] is None and detail.json()["checked_at"] is None
        assert (await report(case, metadata, success=True)).status_code == 409
    recovered = await sync_admin.get(MONITOR)
    assert (
        recovered.json()["current_retry_count"] == 1
        and recovered.json()["verification"] == "complete"
    )
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_attempts")) == 1
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == 2


async def test_filters_window_and_page(query_api_case, sync_admin):
    case = query_api_case
    await add_documents(case, 3)
    issued = (await call(case)).json()["processing"]
    assert (await report(case, issued[0])).status_code == 200
    filters = {
        "app_id": case["app"]["id"],
        "tenant_id": case["body"]["tenantId"],
        "rule_code": case["body"]["ruleCode"],
        "page": 2,
        "page_size": 2,
    }
    listed = await sync_admin.get(PATH, params=filters)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 4 and len(listed.json()["items"]) == 2
    exact = await sync_admin.get(
        PATH,
        params={
            "document_id": issued[0]["documentId"],
            "version": issued[0]["version"],
            "status": "RETRY_PENDING",
        },
    )
    assert exact.json()["total"] == 1
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await sync_admin.get(MONITOR, params={"from": future})).json()["observed_total"] == 0
    assert (await sync_admin.get(PATH, params={"first_issued_from": future})).json()["total"] == 0
    assert (await sync_admin.get(MONITOR, params={"app_id": 999999})).json()[
        "current_retry_count"
    ] == 0
    for parameters in (
        {"tenant_id": "0"},
        {"tenant_id": "9223372036854775808"},
        {"tenant_id": "01"},
        {"from": "2026-01-01T00:00:00"},
        {"from": "2026-01-01T00:00:00Z", "to": "2026-02-02T00:00:00Z"},
        {"from": "2026-01-02T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
    ):
        invalid = await sync_admin.get(MONITOR, params=parameters)
        assert invalid.status_code == 422, invalid.text


async def test_monitor_scan_limit_is_not_partial_zero(query_api_case, sync_admin, db):
    metadata = (await call(query_api_case)).json()["processing"][0]
    await db.execute(
        text(
            "INSERT INTO integration_consumptions(id,app_id,tenant_id,rule_id,rule_code,"
            "document_id,version,identity_cipher,status,retry_limit) "
            "SELECT gen_random_uuid(),app_id,tenant_id,rule_id,rule_code,"
            "lpad(n::text,64,'0'),version,identity_cipher,'RETRY_PENDING',3 "
            "FROM integration_consumptions CROSS JOIN generate_series(1,5001) n WHERE id=:id"
        ),
        {"id": metadata["recordId"]},
    )
    await db.commit()
    response = await sync_admin.get(MONITOR)
    assert response.status_code == 200, response.text
    assert response.json()["observed_retry_count"] == 5001
    assert (
        response.json()["current_retry_count"] is None
        and response.json()["verification"] == "unavailable"
    )


async def test_monitor_two_connections_and_scope(query_api_case, sync_admin, monkeypatch):
    import app.services.integration_consumption_monitor_service as service
    from tests.integration.test_integration_consumption_query import report_body

    case = query_api_case
    first = (await call(case)).json()["processing"][0]
    assert (await report(case, first)).status_code == 200
    others = []
    for name in ("A", "B"):
        application = await create(
            sync_admin,
            name=name,
            grants=[{"tenant_id": int(case["body"]["tenantId"]), "rule_id": case["rule"]["id"]}],
        )
        headers = {"appid": application["appid"], "appSecret": application["app_secret"]}
        response = await case["clients"][0].post(
            "/api/integration/v1/query", headers=headers, json=case["body"]
        )
        metadata = response.json()["processing"][0]
        assert (
            await case["clients"][0].post(
                "/api/integration/v1/fail", headers=headers, json=report_body(case, metadata)
            )
        ).status_code == 200
        others.append(application)
    probe = service.probe_documents
    active, peak = 0, 0

    async def traced(*args, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            return await probe(*args, **kwargs)
        finally:
            active -= 1

    monkeypatch.setattr(service, "probe_documents", traced)
    result = await sync_admin.get(MONITOR)
    assert result.json()["current_retry_count"] == result.json()["observed_total"] == 3
    assert peak <= 2 and active == 0
    result = await sync_admin.get(MONITOR, params={"app_id": others[0]["id"]})
    assert result.json()["observed_total"] == result.json()["current_retry_count"] == 1
    assert (await sync_admin.get(MONITOR, params={"tenant_id": "99999"})).json()[
        "observed_total"
    ] == 0


async def test_window_contains_start_excludes_end(query_api_case, sync_admin):
    metadata = (await call(query_api_case)).json()["processing"][0]
    detail = (await sync_admin.get(f"{PATH}/{metadata['recordId']}")).json()
    issued = detail["record"]["first_issued_at"]
    assert (await sync_admin.get(MONITOR, params={"from": issued})).json()["observed_total"] == 1
    assert (await sync_admin.get(MONITOR, params={"to": issued})).json()["observed_total"] == 0
    assert (await sync_admin.get(PATH, params={"first_issued_from": issued})).json()["total"] == 1
    assert (await sync_admin.get(PATH, params={"first_issued_to": issued})).json()["total"] == 0
