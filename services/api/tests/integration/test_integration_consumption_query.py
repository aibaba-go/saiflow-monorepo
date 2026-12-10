import asyncio
from uuid import UUID

import pytest
from sqlalchemy import text

from tests.integration.test_integration_query_api import call, runtime
from tests.integration.test_integration_query_api import po_target as _po_target
from tests.integration.test_integration_query_api import query_api_case as _query_api_case
from tests.integration.test_integration_query_api import query_case as _query_case
from tests.integration.test_integration_query_api import reader_case as _reader_case
from tests.integration.test_integration_query_api import rule_case as _rule_case
from tests.integration.test_integration_query_api import sync_admin as _sync_admin

pytestmark = pytest.mark.integration
po_target, reader_case, rule_case = _po_target, _reader_case, _rule_case
sync_admin, query_case, query_api_case = _sync_admin, _query_case, _query_api_case
RETRY = "/api/integration/v1/retry-query"


async def retry(case, index=0, **changes):
    return await case["clients"][index].post(
        RETRY, headers=case["headers"], json={**case["body"], **changes}
    )


def report_body(case, metadata):
    return {
        "ruleCode": case["body"]["ruleCode"],
        "tenantId": case["body"]["tenantId"],
        **{key: metadata[key] for key in ("recordId", "version", "attemptId")},
    }


async def report(case, metadata, *, success=False, index=0, **changes):
    return await case["clients"][index].post(
        "/api/integration/v1/confirm" if success else "/api/integration/v1/fail",
        headers=case["headers"],
        json={**report_body(case, metadata), **changes},
    )


async def add_documents(case, number):
    await case["writer"].execute(
        "INSERT INTO header(job_id,tenant_id,doc_no,synced_at) "
        "SELECT 'job-'||lpad(n::text,5,'0'),1,'PO-'||n,'2026-12-01 00:00+07'::timestamptz "
        "FROM generate_series(1,%s) n",
        (number,),
    )


async def test_effective_pages_after_confirmed_prefix(query_api_case, db):
    case = query_api_case
    await add_documents(case, 200)
    issued = await call(case)
    assert issued.status_code == 200, issued.text
    assert len(issued.json()["processing"]) == 100
    await db.execute(text("UPDATE integration_consumptions SET status='SUCCEEDED'"))
    await db.commit()
    first, second = await call(case), await call(case, page=2)
    assert first.status_code == second.status_code == 200
    a, b = first.json(), second.json()
    assert (len(a["items"]), a["hasMore"]) == (100, True)
    assert (len(b["items"]), b["hasMore"]) == (1, False)
    assert len(a["processing"]) == 100 and len(b["processing"]) == 1
    assert not {item["doc_no"] for item in a["items"]} & {item["doc_no"] for item in b["items"]}


async def test_repeated_queries_share_open_attempt(query_api_case, db):
    a, b = await asyncio.gather(call(query_api_case), call(query_api_case, 1))
    assert a.status_code == b.status_code == 200, (a.text, b.text)
    assert a.json()["processing"] == b.json()["processing"]
    metadata = a.json()["processing"][0]
    assert UUID(metadata["recordId"]) and UUID(metadata["attemptId"])
    assert metadata["retryCount"] == metadata["attemptNumber"] == 0
    assert metadata["retryLimit"] == 3
    assert len(metadata["documentId"]) == len(metadata["version"]) == 64
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 1
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_attempts")) == 1
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == 1
    assert (await retry(query_api_case)).json()["items"] == []


async def test_lookahead_and_failed_response_not_observed(query_api_case, db):
    case = query_api_case
    await add_documents(case, 1)
    response = await call(case, pageSize=1)
    assert response.status_code == 200, response.text
    assert response.json()["hasMore"]
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 1
    await case["writer"].execute(
        "UPDATE header SET doc_no=repeat('x',120000) WHERE job_id='job-00001'"
    )
    await runtime(db, max_response_bytes=100000)
    failed = await call(case, page=2, pageSize=1)
    assert failed.status_code == 413, failed.text
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 1
    await runtime(db)
    await case["writer"].execute("UPDATE header SET doc_no='Fixed' WHERE job_id='job-00001'")
    recovered = await call(case, page=2, pageSize=1)
    assert recovered.status_code == 200 and recovered.json()["items"][0]["doc_no"] == "Fixed"


async def test_final_metadata_response_limit_rolls_back_issuance(query_api_case, db):
    case = query_api_case
    baseline = await call(case)
    assert baseline.status_code == 200, baseline.text
    length = 100001 - len(baseline.content) + len("PO-1024")
    await case["writer"].execute(
        "UPDATE header SET doc_no=repeat('x',%s) WHERE job_id='j1'", (length,)
    )
    await runtime(db, max_response_bytes=100000)
    failed = await call(case)
    assert failed.status_code == 413, failed.text[:300]
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 1
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_attempts")) == 1
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == 1


async def test_query_timeout_does_not_observe_and_connection_recovers(query_api_case, db):
    case = query_api_case
    await runtime(db, query_timeout_seconds=1)
    async with case["writer"].transaction():
        await case["writer"].execute("LOCK TABLE header IN ACCESS EXCLUSIVE MODE")
        timed_out = await call(case)
        assert timed_out.status_code == 504, timed_out.text
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 0
    recovered = await call(case)
    assert recovered.status_code == 200, recovered.text


async def test_scan_budget_fails_without_false_page(query_api_case, db):
    await add_documents(query_api_case, 5000)
    response = await call(query_api_case, page=51)
    assert response.status_code == 413, response.text
    assert response.json()["code"] == "integration_scan_limit"
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 0


async def test_final_state_race_is_conflict(query_api_case, db, monkeypatch):
    from app.services import integration_consumption_query_service as service

    first = await call(query_api_case)
    assert first.status_code == 200, first.text
    actual_read = service.read_documents

    async def raced_read(*args, **kwargs):
        items = await actual_read(*args, **kwargs)
        await db.execute(text("UPDATE integration_consumptions SET status='DELETED'"))
        await db.commit()
        return items

    monkeypatch.setattr(service, "read_documents", raced_read)
    response = await call(query_api_case)
    assert response.status_code == 409, response.text
    assert await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == 1
    assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "DELETED"


async def test_update_subrecords_and_old_version(query_api_case, db):
    case = query_api_case
    first = await call(case)
    assert first.status_code == 200, first.text
    old = first.json()["processing"][0]
    await db.execute(text("UPDATE integration_consumptions SET status='RETRY_PENDING'"))
    await db.commit()
    await case["writer"].execute("UPDATE lines SET sku='New' WHERE tenant_id=1 AND row_no=2")
    current = await call(case)
    assert current.status_code == 200, current.text
    new = current.json()["processing"][0]
    assert old["documentId"] == new["documentId"] and old["version"] != new["version"]
    assert old["recordId"] != new["recordId"]
    assert current.json()["items"][0]["lines"][1]["sku"] == "New"
    assert (await retry(case)).json()["items"] == []
    assert await db.scalar(text("SELECT count(*) FROM integration_consumptions")) == 2


async def test_first_issuance_snapshots_app_limit(query_api_case, db):
    case = query_api_case
    await db.execute(text("UPDATE integration_apps SET retry_limit=0"))
    await db.commit()
    first = await call(case)
    assert first.status_code == 200, first.text
    assert first.json()["processing"][0]["retryLimit"] == 0
    await db.execute(text("UPDATE integration_apps SET retry_limit=9"))
    await db.commit()
    assert (await call(case)).json()["processing"][0]["retryLimit"] == 0
    await case["writer"].execute("UPDATE lines SET sku='New' WHERE tenant_id=1 AND row_no=2")
    assert (await call(case)).json()["processing"][0]["retryLimit"] == 9


async def test_app_limit_at_actual_first_issuance(query_api_case, db, monkeypatch):
    from app.services import integration_consumption_query_service as service

    actual_read = service.read_documents

    async def change_limit(*args, **kwargs):
        items = await actual_read(*args, **kwargs)
        await db.execute(text("UPDATE integration_apps SET retry_limit=9"))
        await db.commit()
        return items

    monkeypatch.setattr(service, "read_documents", change_limit)
    response = await call(query_api_case)
    assert response.status_code == 200, response.text
    assert response.json()["processing"][0]["retryLimit"] == 9


async def test_confirm_page_then_query_first(query_api_case, db):
    case = query_api_case
    await add_documents(case, 100)
    await db.execute(text("UPDATE integration_apps SET rate_per_minute=100000"))
    await db.commit()
    first = await call(case)
    assert first.status_code == 200, first.text
    for metadata in first.json()["processing"]:
        response = await report(case, metadata, success=True)
        assert response.status_code == 200, response.text
    rest = await call(case)
    assert rest.status_code == 200, rest.text
    assert len(rest.json()["items"]) == 1 and not rest.json()["hasMore"]


async def test_retry_effective_pages(query_api_case, db):
    case = query_api_case
    await add_documents(case, 100)
    await db.execute(text("UPDATE integration_apps SET rate_per_minute=100000"))
    await db.commit()
    ordinary_pages = [await call(case, page=page) for page in (1, 2)]
    for ordinary in ordinary_pages:
        assert ordinary.status_code == 200, ordinary.text
        for metadata in ordinary.json()["processing"]:
            response = await report(case, metadata)
            assert response.status_code == 200, response.text
    first, second = await retry(case), await retry(case, page=2)
    assert first.status_code == second.status_code == 200
    assert (len(first.json()["items"]), first.json()["hasMore"]) == (100, True)
    assert (len(second.json()["items"]), second.json()["hasMore"]) == (1, False)
    assert all(m["attemptNumber"] == 1 and m["retryCount"] == 0 for m in first.json()["processing"])


async def test_republish_preserves_success_and_deleted_versions(query_api_case, sync_admin):
    from tests.integration.test_integration_consumption_admin import PATH, record
    from tests.integration.test_integration_publish import publish

    case = query_api_case
    await add_documents(case, 1)
    issued = await call(case)
    assert issued.status_code == 200, issued.text
    successful, suppressed = issued.json()["processing"]
    confirmed = await report(case, successful, success=True)
    assert confirmed.status_code == 200, confirmed.text
    saved = await record(sync_admin, suppressed["recordId"])
    deleted = await sync_admin.post(
        f"{PATH}/{saved['id']}/delete", json={"revision": saved["revision"]}
    )
    assert deleted.status_code == 200, deleted.text
    rule = case["rule"]
    for published in (False, True):
        response = await publish(sync_admin, rule, published)
        assert response.status_code == 200, response.text
        rule = response.json()
        if not published:
            assert (await call(case)).status_code == (await call(case, 1)).status_code == 404
    for replica in (0, 1):
        ordinary, retried = await call(case, replica), await retry(case, replica)
        assert ordinary.status_code == retried.status_code == 200
        assert ordinary.json()["items"] == retried.json()["items"] == []
    assert (await record(sync_admin, successful["recordId"]))["status"] == "SUCCEEDED"
    assert (await record(sync_admin, suppressed["recordId"]))["status"] == "DELETED"
    assert (await (await case["writer"].execute("SELECT count(*) FROM header")).fetchone())[0] == 3
    assert (
        await (
            await case["writer"].execute("SELECT count(*) FROM header WHERE tenant_id=1")
        ).fetchone()
    )[0] == 2


async def test_confirmation_isolated_between_two_authorized_rules(
    query_api_case, query_case, sync_admin
):
    from tests.integration.test_integration_apps import PATH as APP_PATH
    from tests.integration.test_integration_apps import body
    from tests.integration.test_integration_publish import publish
    from tests.integration.test_sync_api_rules import PREFIX

    case = query_api_case
    copied = await sync_admin.post(
        f"{PREFIX}/rules/{case['rule']['id']}/copy", json={"name": "Second processing rule"}
    )
    assert copied.status_code == 201, copied.text
    configured = await sync_admin.put(
        f"{PREFIX}/rules/{copied.json()['id']}/query-config",
        json={"config": query_case[2].model_dump(), "revision": copied.json()["revision"]},
    )
    assert configured.status_code == 200, configured.text
    saved = copied.json()
    saved["revision"] += 1
    published = await publish(sync_admin, saved)
    assert published.status_code == 200, published.text
    other_rule = published.json()
    data = body(
        grants=[
            {"tenant_id": int(case["body"]["tenantId"]), "rule_id": rule["id"]}
            for rule in (case["rule"], other_rule)
        ],
        revision=case["app"]["revision"],
    )
    data.pop("enabled")
    updated = await sync_admin.put(f"{APP_PATH}/{case['app']['id']}", json=data)
    assert updated.status_code == 200, updated.text
    other = {**case, "body": {**case["body"], "ruleCode": other_rule["rule_code"]}}
    first, second = await call(case), await call(other, 1)
    assert first.status_code == second.status_code == 200
    assert first.json()["items"] == second.json()["items"]
    a, b = first.json()["processing"][0], second.json()["processing"][0]
    assert a["recordId"] != b["recordId"]
    assert a["documentId"] == b["documentId"] and a["version"] == b["version"]
    confirmed = await report(case, a, success=True)
    assert confirmed.status_code == 200, confirmed.text
    assert (await call(case)).json()["items"] == []
    remaining = await call(other, 1)
    assert remaining.status_code == 200 and remaining.json()["processing"] == [b]
    assert (await report(other, b, success=True, index=1)).status_code == 200
    assert (await call(case)).json()["items"] == (await call(other)).json()["items"] == []
