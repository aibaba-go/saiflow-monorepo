import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.integration.test_integration_apps import create
from tests.integration.test_integration_consumption_query import po_target as _po_target
from tests.integration.test_integration_consumption_query import query_api_case as _query_api_case
from tests.integration.test_integration_consumption_query import query_case as _query_case
from tests.integration.test_integration_consumption_query import reader_case as _reader_case
from tests.integration.test_integration_consumption_query import report, report_body, retry
from tests.integration.test_integration_consumption_query import rule_case as _rule_case
from tests.integration.test_integration_consumption_query import sync_admin as _sync_admin
from tests.integration.test_integration_query_api import call

pytestmark = pytest.mark.integration
po_target, reader_case, rule_case = _po_target, _reader_case, _rule_case
sync_admin, query_case, query_api_case = _sync_admin, _query_case, _query_api_case


async def metadata(case, *, retried=False):
    response = await retry(case) if retried else await call(case)
    assert response.status_code == 200, response.text
    return response.json()["processing"][0]


async def test_initial_failure_then_three_retries(query_api_case):
    case = query_api_case
    attempt = await metadata(case)
    results = []
    for number in range(4):
        assert attempt["attemptNumber"] == number
        response = await report(case, attempt)
        assert response.status_code == 200, response.text
        results.append(response.json())
        assert (await call(case)).json()["items"] == []
        if number < 3:
            attempt = await metadata(case, retried=True)
    assert [r["retryCount"] for r in results] == [0, 1, 2, 3]
    assert [r["status"] for r in results] == ["RETRY_PENDING"] * 3 + ["EXHAUSTED"]
    assert (await retry(case)).json()["items"] == []


async def test_retry_success_counts_once(query_api_case):
    case = query_api_case
    await report(case, await metadata(case))
    await report(case, await metadata(case, retried=True))
    second = await metadata(case, retried=True)
    response = await report(case, second, success=True)
    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["retryCount"]) == ("SUCCEEDED", 2)
    duplicate = await report(case, second, success=True, index=1)
    assert duplicate.status_code == 200 and duplicate.json()["duplicate"]
    assert duplicate.json()["retryCount"] == 2
    assert (await call(case)).json()["items"] == (await retry(case)).json()["items"] == []


async def test_duplicate_report_on_two_replicas(query_api_case, db):
    case = query_api_case
    await report(case, await metadata(case))
    attempt = await metadata(case, retried=True)
    before = await db.scalar(text("SELECT count(*) FROM integration_consumption_changes"))
    responses = await asyncio.gather(report(case, attempt), report(case, attempt, index=1))
    assert [r.status_code for r in responses] == [200, 200]
    assert sorted(r.json()["duplicate"] for r in responses) == [False, True]
    assert [r.json()["retryCount"] for r in responses] == [1, 1]
    assert (
        await db.scalar(text("SELECT count(*) FROM integration_consumption_changes")) == before + 1
    )


async def test_opposite_result_conflicts(query_api_case, db):
    case = query_api_case
    attempt = await metadata(case)
    response = await report(case, attempt, success=True)
    assert response.status_code == 200, response.text
    conflict = await report(case, attempt)
    assert conflict.status_code == 409, conflict.text
    assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "SUCCEEDED"


async def test_old_failure_cannot_overwrite_success_or_deleted(query_api_case, db):
    case = query_api_case
    old = await metadata(case)
    assert (await report(case, old)).status_code == 200
    assert (await report(case, await metadata(case, retried=True), success=True)).status_code == 200
    duplicate = await report(case, old, index=1)
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["duplicate"] and duplicate.json()["status"] == "SUCCEEDED"
    assert duplicate.json()["retryCount"] == 1
    await db.execute(text("UPDATE integration_consumptions SET status='DELETED'"))
    await db.commit()
    assert (await report(case, old)).status_code == 409
    assert await db.scalar(text("SELECT retry_count FROM integration_consumptions")) == 1


@pytest.mark.parametrize(
    "changes", [{"recordId": str(uuid4())}, {"attemptId": str(uuid4())}, {"version": "f" * 64}]
)
async def test_report_reference_mismatch_uniform_forbidden(query_api_case, changes):
    attempt = await metadata(query_api_case)
    response = await report(query_api_case, attempt, **changes)
    assert response.status_code == 403 and response.json()["code"] == "integration_forbidden"


async def test_report_other_app_forbidden(query_api_case, sync_admin):
    case = query_api_case
    attempt = await metadata(case)
    other = await create(
        sync_admin,
        name="Other",
        grants=[{"tenant_id": int(case["body"]["tenantId"]), "rule_id": case["rule"]["id"]}],
    )
    response = await case["clients"][1].post(
        "/api/integration/v1/confirm",
        headers={"appid": other["appid"], "appSecret": other["app_secret"]},
        json=report_body(case, attempt),
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("operation", ["query", "retry-query", "confirm", "fail"])
@pytest.mark.parametrize(
    "change,status",
    [
        ("UPDATE integration_apps SET enabled=false", 401),
        ("DELETE FROM integration_app_grants", 403),
        ("UPDATE sync_rules SET api_published=false", 404),
    ],
)
async def test_report_scope_auth_and_entry(query_api_case, db, operation, change, status):
    case = query_api_case
    attempt = await metadata(case)
    await db.execute(text(change))
    await db.commit()
    body = case["body"] if operation in {"query", "retry-query"} else report_body(case, attempt)
    response = await case["clients"][1].post(
        "/api/integration/v1/" + operation, headers=case["headers"], json=body
    )
    assert response.status_code == status, response.text
    assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "PENDING"


async def test_zero_retry_limit_exhausts_on_initial_failure(query_api_case, db):
    await db.execute(text("UPDATE integration_apps SET retry_limit=0"))
    await db.commit()
    response = await report(query_api_case, await metadata(query_api_case))
    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["retryCount"]) == ("EXHAUSTED", 0)
    assert (await retry(query_api_case)).json()["items"] == []


async def test_sensitive_input_and_operation_logs(query_api_case, db, caplog):
    case = query_api_case
    attempt = await metadata(case)
    bad = await report(case, attempt, errorCode="connection-secret-sensitive")
    assert bad.status_code == 400, bad.text
    unknown = await report(case, attempt, **{"sensitive-field-name": "business-sensitive"})
    assert unknown.status_code == 400 and unknown.json()["fields"] == ["body"]
    assert "sensitive" not in bad.text + unknown.text
    success = await report(case, attempt, success=True)
    assert success.status_code == 200, success.text
    assert success.json()["requestId"] == success.headers["X-Request-ID"]
    await retry(case)
    rows = (
        await db.execute(
            text("SELECT operation,item_count FROM integration_query_logs ORDER BY id")
        )
    ).all()
    assert rows == [
        ("query", 1),
        ("fail", None),
        ("fail", None),
        ("confirm", None),
        ("retry_query", 0),
    ]
    stored = str(
        (
            await db.execute(
                text("SELECT row_to_json(integration_consumptions) FROM integration_consumptions")
            )
        ).all()
    )
    changes = str(
        (
            await db.execute(
                text(
                    "SELECT row_to_json(integration_consumption_changes) "
                    "FROM integration_consumption_changes"
                )
            )
        ).all()
    )
    for sensitive in (
        case["app"]["app_secret"],
        "PO-1024",
        "connection-secret-sensitive",
        "business-sensitive",
    ):
        assert sensitive not in stored + changes + caplog.text


async def test_commit_failure_and_report_timeout_are_not_success(query_api_case, db):
    case = query_api_case
    attempt = await metadata(case)
    await db.execute(text("REVOKE UPDATE ON integration_consumptions FROM saiflow_v3_query"))
    await db.commit()
    try:
        response = await report(case, attempt, success=True)
        assert response.status_code == 503, response.text
        assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "PENDING"
        assert await db.scalar(text("SELECT outcome FROM integration_consumption_attempts")) is None
    finally:
        await db.execute(text("GRANT UPDATE ON integration_consumptions TO saiflow_v3_query"))
        await db.commit()
    await db.execute(text("SELECT id FROM integration_consumptions FOR UPDATE"))
    try:
        timed_out = await report(case, attempt, success=True)
        assert timed_out.status_code == 504, timed_out.text
    finally:
        await db.rollback()
    recovered = await report(case, attempt, success=True)
    assert recovered.status_code == 200 and recovered.json()["status"] == "SUCCEEDED"


async def test_reports_share_query_quota(query_api_case, db):
    await db.execute(text("UPDATE integration_apps SET rate_per_minute=2"))
    await db.commit()
    attempt = await metadata(query_api_case)
    assert (await report(query_api_case, attempt, success=True)).status_code == 200
    limited = await report(query_api_case, attempt, success=True)
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) >= 1


async def test_two_applications_exhaust_at_their_own_retry_limits(query_api_case, sync_admin, db):
    case = query_api_case
    cases = []
    for name, limit in (("Two retries", 2), ("Three retries", 3)):
        app = await create(
            sync_admin,
            name=name,
            retry_limit=limit,
            grants=[{"tenant_id": int(case["body"]["tenantId"]), "rule_id": case["rule"]["id"]}],
        )
        cases.append({**case, "headers": {"appid": app["appid"], "appSecret": app["app_secret"]}})
    initial = [await metadata(current) for current in cases]
    assert initial[0]["recordId"] != initial[1]["recordId"]
    assert initial[0]["documentId"] == initial[1]["documentId"]
    assert initial[0]["version"] == initial[1]["version"]
    for current, attempt, limit in zip(cases, initial, (2, 3), strict=True):
        assert attempt["retryLimit"] == limit and attempt["attemptNumber"] == 0
        failed = await report(current, attempt)
        assert failed.status_code == 200, failed.text
        assert (failed.json()["status"], failed.json()["retryCount"]) == ("RETRY_PENDING", 0)
    for number in (1, 2, 3):
        for current, limit in zip(cases, (2, 3), strict=True):
            issued = await retry(current, 1)
            assert issued.status_code == 200, issued.text
            if number > limit:
                assert issued.json()["items"] == []
                continue
            attempt = issued.json()["processing"][0]
            assert (attempt["attemptNumber"], attempt["retryCount"]) == (number, number - 1)
            failed = await report(current, attempt)
            assert failed.status_code == 200, failed.text
            expected = "EXHAUSTED" if number == limit else "RETRY_PENDING"
            assert (failed.json()["status"], failed.json()["retryCount"]) == (expected, number)
            duplicate = await report(current, attempt, index=1)
            assert duplicate.status_code == 200 and duplicate.json()["duplicate"]
            assert duplicate.json()["retryCount"] == number
            assert (await call(current)).json()["items"] == []
    for current in cases:
        assert (await retry(current)).json()["items"] == []
    rows = (
        await db.execute(
            text(
                "SELECT status,retry_count,retry_limit FROM integration_consumptions "
                "ORDER BY retry_limit"
            )
        )
    ).all()
    assert rows == [("EXHAUSTED", 2, 2), ("EXHAUSTED", 3, 3)]
