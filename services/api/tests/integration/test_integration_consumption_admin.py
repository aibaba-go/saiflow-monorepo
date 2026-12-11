import pytest
from sqlalchemy import text

from tests.integration.test_integration_apps import create
from tests.integration.test_integration_consumption_query import po_target as _po_target
from tests.integration.test_integration_consumption_query import query_api_case as _query_api_case
from tests.integration.test_integration_consumption_query import query_case as _query_case
from tests.integration.test_integration_consumption_query import reader_case as _reader_case
from tests.integration.test_integration_consumption_query import report, retry
from tests.integration.test_integration_consumption_query import rule_case as _rule_case
from tests.integration.test_integration_consumption_query import sync_admin as _sync_admin
from tests.integration.test_integration_query_api import call

pytestmark = pytest.mark.integration
po_target, reader_case, rule_case = _po_target, _reader_case, _rule_case
sync_admin, query_case, query_api_case = _sync_admin, _query_case, _query_api_case
PATH = "/api/v1/admin/integration/consumptions"


async def record(client, record_id):
    response = await client.get(f"{PATH}/{record_id}")
    assert response.status_code == 200, response.text
    return response.json()["record"]


async def test_admin_success_note_failure_and_conflict(query_api_case, sync_admin):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    saved = await record(sync_admin, metadata["recordId"])
    updated = await sync_admin.put(
        f"{PATH}/{saved['id']}",
        json={
            "revision": saved["revision"],
            "status": "PENDING",
            "note_code": "MANUAL_CHECK_REQUIRED",
        },
    )
    assert updated.status_code == 200, updated.text
    saved = updated.json()
    assert saved["retry_count"] == 0 and saved["note_code"] == "MANUAL_CHECK_REQUIRED"
    failed = await sync_admin.post(
        f"{PATH}/{saved['id']}/fail",
        json={"revision": saved["revision"], "error_code": "EXTERNAL_DEPENDENCY_FAILED"},
    )
    assert failed.status_code == 200, failed.text
    assert (failed.json()["status"], failed.json()["retry_count"]) == ("RETRY_PENDING", 0)
    conflict = await sync_admin.put(
        f"{PATH}/{saved['id']}",
        json={"revision": saved["revision"], "status": "SUCCEEDED", "note_code": "NONE"},
    )
    assert conflict.status_code == 409
    saved = failed.json()
    note = await sync_admin.put(
        f"{PATH}/{saved['id']}",
        json={"revision": saved["revision"], "status": "RETRY_PENDING", "note_code": "NONE"},
    )
    assert note.status_code == 200 and note.json()["retry_count"] == 0
    failed_again = await sync_admin.post(
        f"{PATH}/{saved['id']}/fail", json={"revision": note.json()["revision"]}
    )
    assert failed_again.status_code == 200 and failed_again.json()["retry_count"] == 1
    attempt = (await retry(case)).json()["processing"][0]
    saved = await record(sync_admin, saved["id"])
    success = await sync_admin.put(
        f"{PATH}/{saved['id']}",
        json={
            "revision": saved["revision"],
            "status": "SUCCEEDED",
            "note_code": "MANUAL_CHECK_COMPLETED",
        },
    )
    assert success.status_code == 200 and success.json()["retry_count"] == 1
    assert (await report(case, attempt)).status_code == 409
    assert (await call(case)).json()["items"] == (await retry(case)).json()["items"] == []


async def test_exhausted_manual_success_keeps_count(query_api_case, sync_admin):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    saved = await record(sync_admin, metadata["recordId"])
    for number in range(4):
        failed = await sync_admin.post(
            f"{PATH}/{saved['id']}/fail", json={"revision": saved["revision"]}
        )
        assert failed.status_code == 200, failed.text
        saved = failed.json()
        assert saved["retry_count"] == number
    assert saved["status"] == "EXHAUSTED"
    assert (
        await sync_admin.post(f"{PATH}/{saved['id']}/fail", json={"revision": saved["revision"]})
    ).status_code == 409
    reversed_state = await sync_admin.put(
        f"{PATH}/{saved['id']}", json={"revision": saved["revision"], "status": "RETRY_PENDING"}
    )
    assert reversed_state.status_code == 409
    success = await sync_admin.put(
        f"{PATH}/{saved['id']}", json={"revision": saved["revision"], "status": "SUCCEEDED"}
    )
    assert success.status_code == 200, success.text
    assert success.json()["retry_count"] == 3


async def test_delete_is_version_scoped_tombstone(query_api_case, sync_admin, db):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    saved = await record(sync_admin, metadata["recordId"])
    deleted = await sync_admin.post(
        f"{PATH}/{saved['id']}/delete", json={"revision": saved["revision"]}
    )
    assert deleted.status_code == 200 and deleted.json()["status"] == "DELETED"
    repeated = await sync_admin.post(
        f"{PATH}/{saved['id']}/delete", json={"revision": saved["revision"]}
    )
    assert repeated.status_code == 200 and repeated.json()["revision"] == deleted.json()["revision"]
    assert (await report(case, metadata, success=True)).status_code == 409
    await db.execute(text("DELETE FROM integration_query_logs"))
    await db.commit()
    assert (await call(case)).json()["items"] == (await retry(case)).json()["items"] == []
    other = await create(
        sync_admin,
        name="Other",
        grants=[{"tenant_id": int(case["body"]["tenantId"]), "rule_id": case["rule"]["id"]}],
    )
    independent = await case["clients"][1].post(
        "/api/integration/v1/query",
        headers={"appid": other["appid"], "appSecret": other["app_secret"]},
        json=case["body"],
    )
    assert independent.status_code == 200 and len(independent.json()["items"]) == 1
    assert (
        await (
            await case["writer"].execute("SELECT doc_no FROM header WHERE job_id='j1'")
        ).fetchone()
    )[0] == "PO-1024"
    await case["writer"].execute("UPDATE lines SET sku='New' WHERE tenant_id=1 AND row_no=2")
    current = await call(case)
    assert len(current.json()["items"]) == 1
    assert current.json()["processing"][0]["version"] != metadata["version"]


async def test_admin_session_validation_and_append_audit(
    query_api_case, sync_admin, api, db, caplog
):
    case = query_api_case
    metadata = (await call(case)).json()["processing"][0]
    saved = await record(sync_admin, metadata["recordId"])
    for method, path, data in (
        ("get", PATH, None),
        ("get", f"{PATH}/{saved['id']}", None),
        ("put", f"{PATH}/{saved['id']}", {"revision": 1}),
        ("post", f"{PATH}/{saved['id']}/fail", {"revision": 1}),
        ("post", f"{PATH}/{saved['id']}/delete", {"revision": 1}),
        ("get", "/api/v1/admin/integration/consumption-monitor", None),
    ):
        response = await api.request(method, path, **({"json": data} if data else {}))
        assert response.status_code == 401, response.text
    invalid = await sync_admin.put(
        f"{PATH}/{saved['id']}",
        json={"revision": saved["revision"], "note_code": "business-sensitive"},
    )
    assert invalid.status_code == 422 and "business-sensitive" not in invalid.text
    success = await sync_admin.put(
        f"{PATH}/{saved['id']}", json={"revision": saved["revision"], "status": "SUCCEEDED"}
    )
    assert success.status_code == 200, success.text
    detail = await sync_admin.get(f"{PATH}/{saved['id']}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["chain_check"]["valid"] and data["chain_check"]["scope"] == "page_and_boundaries"
    assert data["change_total"] == 2 and data["record"]["tenant_id"] == case["body"]["tenantId"]
    assert data["record"]["app_name"] == case["app"]["name"]
    assert detail.headers["cache-control"] == "no-store"
    audit = str(
        (
            await db.execute(
                text(
                    "SELECT row_to_json(audit_log) FROM audit_log "
                    "WHERE action LIKE 'integration.consumption.%'"
                )
            )
        ).all()
    )
    assert "integration.consumption.update" in audit
    assert case["app"]["app_secret"] not in detail.text + audit + caplog.text
    assert "identity_cipher" not in detail.text and "PO-1024" not in detail.text


async def test_customer_owner_and_csrf_cannot_manage(query_api_case, sync_admin, api, line):
    from app.dependencies import CSRF_HEADER
    from tests.integration.db_fixtures import login

    metadata = (await call(query_api_case)).json()["processing"][0]
    await login(api, line)
    paths = (
        ("get", PATH),
        ("get", f"{PATH}/{metadata['recordId']}"),
        ("put", f"{PATH}/{metadata['recordId']}"),
        ("post", f"{PATH}/{metadata['recordId']}/fail"),
        ("post", f"{PATH}/{metadata['recordId']}/delete"),
        ("get", "/api/v1/admin/integration/consumption-monitor"),
    )
    for method, path in paths:
        response = await api.request(
            method, path, **({"json": {"revision": 1}} if method != "get" else {})
        )
        assert response.status_code == 401, response.text
    header = sync_admin.headers.pop(CSRF_HEADER)
    try:
        response = await sync_admin.post(
            f"{PATH}/{metadata['recordId']}/delete", json={"revision": 1}
        )
        assert response.status_code == 403
    finally:
        sync_admin.headers[CSRF_HEADER] = header


async def test_admin_audit_failure_rolls_back_state_and_history(
    query_api_case, sync_admin, db, monkeypatch
):
    from app.errors import AppError

    metadata = (await call(query_api_case)).json()["processing"][0]

    async def unavailable(*args, **kwargs):
        raise AppError(503, "integration_unavailable", "error.integration_unavailable")

    monkeypatch.setattr("app.services.integration_consumption_service.audit_record", unavailable)
    response = await sync_admin.put(
        f"{PATH}/{metadata['recordId']}", json={"revision": 1, "status": "SUCCEEDED"}
    )
    assert response.status_code == 503
    assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "PENDING"
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == 1
    assert (await call(query_api_case)).status_code == 200


async def test_history_page_and_adjacent_boundary_integrity(query_api_case, sync_admin, db):
    from uuid import UUID

    from app.integration.consumption_types import ConsumptionSnapshot
    from app.repositories.integration_consumption_repo import append_change, get_record

    metadata = (await call(query_api_case)).json()["processing"][0]
    saved = await get_record(db, UUID(metadata["recordId"]), lock=True)
    for _ in range(51):
        before = ConsumptionSnapshot(saved.status, saved.retry_count, saved.note_code)
        saved.revision += 1
        await append_change(db, saved, "system", None, "ADMIN_UPDATE", before, None)
    await db.commit()
    first = (await sync_admin.get(f"{PATH}/{saved.id}")).json()
    second = (await sync_admin.get(f"{PATH}/{saved.id}", params={"change_page": 2})).json()
    assert first["change_total"] == second["change_total"] == 52
    assert len(first["changes"]) == 50 and len(second["changes"]) == 2
    assert first["chain_check"]["valid"] and second["chain_check"]["valid"]
    await db.execute(
        text(
            "UPDATE integration_consumption_changes "
            "SET prev_hash=decode(repeat('ff',32),'hex') WHERE id=:id"
        ),
        {"id": first["changes"][-1]["id"]},
    )
    await db.commit()
    assert not (await sync_admin.get(f"{PATH}/{saved.id}")).json()["chain_check"]["valid"]
    assert not (await sync_admin.get(f"{PATH}/{saved.id}", params={"change_page": 2})).json()[
        "chain_check"
    ]["valid"]
