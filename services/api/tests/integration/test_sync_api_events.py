import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.models import OcrJob, ResultVersion, SyncEvent, SyncRule, SyncState, SyncTarget
from app.services.sync_service import enqueue
from app.sync.jobdata import load_context
from app.sync.sources import REVOKE_SYS_VARS
from app.sync.worker import TargetPool, run_once
from tests.integration.test_sync_api_rules import create_rule
from tests.integration.test_sync_api_rules import rule_case as _rule_case
from tests.integration.test_sync_api_targets import PREFIX
from tests.integration.test_sync_api_targets import sync_admin as _sync_admin
from tests.integration.test_sync_executor import po_target as _po_target
from tests.integration.test_sync_retry import unused_port

pytestmark = pytest.mark.integration
rule_case = _rule_case
sync_admin = _sync_admin
po_target = _po_target


@pytest.fixture
async def event_case(sync_admin, rule_case, po_target, db):
    case, target = rule_case
    saved = await create_rule(sync_admin, case, target)
    rule = await db.get(SyncRule, saved["id"])
    return case, target, rule, po_target[0]


async def process(case, *, now=utcnow):
    pool = TargetPool(case.settings)
    try:
        return await run_once(case.maker, case.settings, pool, now=now)
    finally:
        await pool.close_all()


async def failed_event(case, rule, *, message="Constraint failed", created_at=None):
    job = await case.job(register=False)
    event = SyncEvent(
        job_id=job.id,
        tenant_id=job.tenant_id,
        target_id=rule.target_id,
        rule_id=rule.id,
        trigger="CONFIRM",
        action="WRITE",
        status="FAILED",
        rule_version=1,
        attempts=9,
        last_error={"step": "header", "sqlstate": "23502", "message": message},
        finished_at=utcnow(),
        created_at=created_at or utcnow(),
    )
    case.db.add(event)
    await case.db.commit()
    return event


async def test_query_failed_by_rule_and_pagination(sync_admin, event_case):
    case, target, rule, _ = event_case
    first = await failed_event(case, rule)
    await failed_event(case, rule)
    await case.job()
    assert await process(case) == 1
    response = await sync_admin.get(
        f"{PREFIX}/events",
        params={
            "rule_id": rule.id,
            "status": "FAILED",
            "page_size": 1,
            "page": 1,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2 and len(response.json()["items"]) == 1
    record = response.json()["items"][0]
    assert record["rule_version"] == 1 and record["last_error"]["sqlstate"] == "23502"
    assert record["rule_name"] == rule.name and record["target_name"] == target["name"]
    assert record["tenant_name"] == "PO Owner" and "write_intents" not in record
    by_job = await sync_admin.get(f"{PREFIX}/events", params={"job_id": first.job_id})
    assert by_job.json()["total"] == 1


async def test_query_exact_ids_for_purge_progress(sync_admin, event_case):
    case, _, rule, _ = event_case
    first = await failed_event(case, rule)
    await failed_event(case, rule)
    response = await sync_admin.get(
        f"{PREFIX}/events", params=[("ids", first.id), ("ids", 2**63 - 1), ("page_size", 100)]
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [row["id"] for row in response.json()["items"]] == [first.id]


@pytest.mark.parametrize("ids", [[0], [-1], [2**63], [1] * 101])
async def test_progress_ids_bounded(sync_admin, ids):
    response = await sync_admin.get(f"{PREFIX}/events", params=[("ids", id) for id in ids])
    assert response.status_code == 422


async def test_delete_by_filter_300(sync_admin, event_case):
    case, target, rule, conn = event_case
    old = datetime(2026, 10, 31, 1, tzinfo=UTC)
    for _ in range(300):
        job = await case.job(register=False)
        ctx = await load_context(case.db, job.id, now=utcnow())
        case.db.add(
            SyncState(
                rule_id=rule.id,
                target_id=target["id"],
                rule_version=1,
                synced_at=ctx.sys["synced_at"],
                **{key: ctx.sys[key] for key in REVOKE_SYS_VARS},
            )
        )
        case.db.add(
            SyncEvent(
                job_id=job.id,
                tenant_id=job.tenant_id,
                target_id=target["id"],
                rule_id=rule.id,
                trigger="CONFIRM",
                action="WRITE",
                rule_version=1,
                status="SUCCEEDED",
                created_at=old,
                finished_at=old,
            )
        )
        await conn.execute(
            "INSERT INTO po_header(saiflow_job_id,tenant_id,po_no,official_at) "
            "VALUES (%s,%s,%s,%s)",
            (job.id, job.tenant_id, "OLD", job.official_at),
        )
    await case.db.commit()
    await failed_event(case, rule, created_at=old)
    await failed_event(case, rule, created_at=old)
    body = {"filter": {"status": "SUCCEEDED", "before": "2026-11-01"}, "preview": True}
    preview = await sync_admin.post(f"{PREFIX}/events/delete", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json() == {
        "records": 300,
        "jobs": 300,
        "targets": [{"id": target["id"], "name": target["name"], "jobs": 300}],
    }
    deleted = await sync_admin.post(f"{PREFIX}/events/delete", json={**body, "preview": False})
    assert deleted.status_code == 202, deleted.text
    assert deleted.json()["records"] == 300 and len(deleted.json()["purge_event_ids"]) == 300
    assert await process(case) == 100
    assert await process(case) == 100
    assert await process(case) == 100
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 2
    assert await case.db.scalar(select(func.count()).select_from(OcrJob)) == 302
    assert (
        await case.db.scalar(
            text(
                "SELECT count(*) FROM audit_log WHERE action='sync.events.delete'",
            )
        )
        == 1
    )


async def test_delete_with_retrying_409_retains_all(sync_admin, event_case):
    case, _, rule, conn = event_case
    job = await case.job()
    await process(case)
    succeeded = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    retrying = SyncEvent(
        job_id=job.id,
        tenant_id=job.tenant_id,
        rule_id=rule.id,
        target_id=rule.target_id,
        trigger="RETRY",
        status="RETRYING",
        next_attempt_at=utcnow() + timedelta(minutes=1),
    )
    case.db.add(retrying)
    await case.db.commit()
    for preview in (True, False):
        response = await sync_admin.post(
            f"{PREFIX}/events/delete",
            json={
                "ids": [succeeded.id],
                "preview": preview,
            },
        )
        assert response.status_code == 409 and response.json()["code"] == "sync_events_busy"
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 2
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (1,)


async def test_delete_then_backfill_restores(sync_admin, event_case):
    case, _, rule, conn = event_case
    job = await case.job()
    await process(case)
    event = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    response = await sync_admin.post(
        f"{PREFIX}/events/delete",
        json={
            "ids": [event.id],
            "preview": False,
        },
    )
    assert response.status_code == 202
    await process(case)
    await case.db.refresh(job)
    assert job.review_status == "CONFIRMED" and job.confirmed_version_id is not None
    assert await case.db.get(ResultVersion, job.confirmed_version_id) is not None
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)
    day = (job.official_at + timedelta(hours=7)).date().isoformat()
    backfill = await sync_admin.post(
        f"{PREFIX}/rules/{rule.id}/backfill",
        json={
            "date_from": day,
            "date_to": day,
        },
    )
    assert backfill.status_code == 200 and backfill.json()["registered"] == 1
    await process(case)
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (1,)


async def test_retry_failed_record_keeps_original(sync_admin, event_case):
    case, _, rule, _ = event_case
    failed = await failed_event(case, rule)
    response = await sync_admin.post(f"{PREFIX}/events/retry", json={"ids": [failed.id]})
    assert response.status_code == 200 and response.json()["retried"] == 1
    await case.db.refresh(failed)
    assert failed.status == "FAILED" and failed.attempts == 9
    assert await process(case) == 1
    new = await case.db.scalar(select(SyncEvent).where(SyncEvent.trigger == "RETRY"))
    assert new.status == "SUCCEEDED" and new.rule_version == 1
    assert response.json()["event_ids"] == [new.id]
    assert (
        await case.db.scalar(
            text(
                "SELECT count(*) FROM audit_log WHERE action='sync.events.retry'",
            )
        )
        == 1
    )


async def test_backfill_limits_and_bangkok_dates(sync_admin, event_case):
    case, _, rule, _ = event_case
    for i in range(40):
        job = await case.job(register=False)
        job.official_at = datetime(2026, 10, 31, 17, tzinfo=UTC) + timedelta(days=i % 10)
    await case.db.commit()
    body = {"date_from": "2026-11-01", "date_to": "2026-11-10"}
    response = await sync_admin.post(f"{PREFIX}/rules/{rule.id}/backfill", json=body)
    assert response.status_code == 200 and response.json()["registered"] == 40
    assert await process(case) == 40
    too_many_days = await sync_admin.post(
        f"{PREFIX}/rules/{rule.id}/backfill",
        json={
            **body,
            "date_to": "2026-12-15",
        },
    )
    assert too_many_days.status_code == 422
    assert too_many_days.json()["code"] == "sync_backfill_too_large"
    runtime = (await sync_admin.get(f"{PREFIX}/settings/runtime")).json()
    await sync_admin.put(f"{PREFIX}/settings/runtime", json={**runtime, "backfill_max_jobs": 39})
    too_many_jobs = await sync_admin.post(f"{PREFIX}/rules/{rule.id}/backfill", json=body)
    assert (
        too_many_jobs.status_code == 422
        and too_many_jobs.json()["code"] == "sync_backfill_too_large"
    )
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 40


async def test_overview_failed_count(sync_admin, event_case):
    case, target, rule, _ = event_case
    await failed_event(case, rule)
    overview = await sync_admin.get(f"{PREFIX}/overview")
    assert overview.status_code == 200, overview.text
    assert overview.json()["enabled"] is True
    assert overview.json()["failed"] == overview.json()["total_records"] == 1
    assert overview.json()["targets"][0]["id"] == target["id"]
    assert overview.json()["targets"][0]["last_check"]["ok"] is True


async def test_purge_failure_visible_and_retryable(sync_admin, event_case):
    case, target, _, conn = event_case
    job = await case.job()
    await process(case)
    succeeded = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    response = await sync_admin.post(
        f"{PREFIX}/events/delete",
        json={
            "ids": [succeeded.id],
            "preview": False,
        },
    )
    assert response.status_code == 202
    saved_target = await case.db.get(SyncTarget, target["id"])
    original_port = saved_target.port
    saved_target.port = unused_port()
    saved_target.revision += 1
    await case.db.commit()
    assert await process(case) == 1
    failed_delete = await case.db.scalar(select(SyncEvent).where(SyncEvent.action == "PURGE"))
    assert failed_delete.status == "RETRYING" and failed_delete.last_error
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (1,)
    busy = await sync_admin.post(
        f"{PREFIX}/events/delete",
        json={
            "ids": [succeeded.id],
            "preview": False,
        },
    )
    assert busy.status_code == 409
    saved_target.port = original_port
    saved_target.revision += 1
    await case.db.commit()
    assert await process(case, now=lambda: utcnow() + timedelta(seconds=20)) == 1
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 0
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)


async def test_failed_purge_manual_retry_clears_barrier(sync_admin, event_case):
    case, target, rule, conn = event_case
    runtime = (await sync_admin.get(f"{PREFIX}/settings/runtime")).json()
    await sync_admin.put(f"{PREFIX}/settings/runtime", json={**runtime, "max_retries": 0})
    job = await case.job()
    await process(case)
    succeeded = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    await sync_admin.post(f"{PREFIX}/events/delete", json={"ids": [succeeded.id], "preview": False})
    saved_target = await case.db.get(SyncTarget, target["id"])
    original_port = saved_target.port
    saved_target.port = unused_port()
    saved_target.revision += 1
    await case.db.commit()
    await process(case)
    failed_delete = await case.db.scalar(select(SyncEvent).where(SyncEvent.action == "PURGE"))
    assert failed_delete.status == "FAILED"
    saved_target.port = original_port
    saved_target.revision += 1
    await enqueue(case.db, job.id, job.tenant_id, rule, "CONFIRM")
    await case.db.commit()
    assert await process(case) == 0
    retry = await sync_admin.post(f"{PREFIX}/events/retry", json={"ids": [failed_delete.id]})
    assert retry.status_code == 200 and retry.json()["retried"] == 1
    retry_id = retry.json()["event_ids"][0]
    progress = await sync_admin.get(f"{PREFIX}/events", params={"ids": retry_id})
    assert progress.json()["items"][0]["action"] == "PURGE"
    await case.db.refresh(failed_delete)
    assert failed_delete.status == "FAILED"
    assert await process(case) == 1
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 0
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)


@pytest.mark.parametrize(
    "body",
    [
        {"preview": False},
        {"ids": [], "preview": False},
        {"ids": [1], "filter": {"status": "FINISHED", "before": "2026-11-01"}, "preview": False},
        {"ids": [True], "preview": False},
    ],
)
async def test_invalid_delete_selection_422(sync_admin, body):
    response = await sync_admin.post(f"{PREFIX}/events/delete", json=body)
    assert response.status_code == 422


async def test_backfill_disabled_target_409(sync_admin, event_case):
    _, target, rule, _ = event_case
    await sync_admin.post(
        f"{PREFIX}/targets/{target['id']}/status",
        json={
            "status": "DISABLED",
            "revision": target["revision"],
        },
    )
    response = await sync_admin.post(
        f"{PREFIX}/rules/{rule.id}/backfill",
        json={
            "date_from": "2026-11-01",
            "date_to": "2026-11-10",
        },
    )
    assert response.status_code == 409 and response.json()["code"] == "sync_target_disabled"


async def test_delete_preview_expands_whole_job_rule_pair(sync_admin, event_case):
    case, _, rule, conn = event_case
    job = await case.job()
    await process(case)
    succeeded = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    case.db.add(
        SyncEvent(
            job_id=job.id,
            tenant_id=job.tenant_id,
            target_id=rule.target_id,
            rule_id=rule.id,
            trigger="CONFIRM",
            status="FAILED",
            attempts=9,
        )
    )
    await case.db.commit()
    preview = await sync_admin.post(f"{PREFIX}/events/delete", json={"ids": [succeeded.id]})
    assert preview.status_code == 200
    assert preview.json()["records"] == 2 and preview.json()["jobs"] == 1
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 2
    await sync_admin.post(f"{PREFIX}/events/delete", json={"ids": [succeeded.id], "preview": False})
    assert await process(case) == 1
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 0
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (0,)


async def test_delete_rechecks_confirmation_registered_between_locks(
    sync_admin, event_case, monkeypatch
):
    case, _, rule, conn = event_case
    job = await case.job()
    await process(case)
    succeeded = await case.db.scalar(select(SyncEvent).where(SyncEvent.job_id == job.id))
    entered, release = asyncio.Event(), asyncio.Event()
    real_scalars = AsyncSession.scalars
    paused = False

    async def pause_after_event_lock(db, query, *args, **kwargs):
        nonlocal paused
        result = await real_scalars(db, query, *args, **kwargs)
        if (
            not paused
            and db is not case.db
            and query.column_descriptions[0].get("entity") is SyncEvent
            and query._for_update_arg is not None
        ):
            paused = True
            entered.set()
            await asyncio.wait_for(release.wait(), 5)
        return result

    monkeypatch.setattr(AsyncSession, "scalars", pause_after_event_lock)
    running = asyncio.create_task(
        sync_admin.post(
            f"{PREFIX}/events/delete",
            json={"ids": [succeeded.id], "preview": False},
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), 5)
        await case.db.execute(select(OcrJob.id).where(OcrJob.id == job.id).with_for_update())
        await enqueue(case.db, job.id, job.tenant_id, rule, "CONFIRM")
        await case.db.commit()
    finally:
        release.set()
    response = await asyncio.wait_for(running, 5)
    assert response.status_code == 409 and response.json()["code"] == "sync_events_busy"
    assert await case.db.scalar(select(func.count()).select_from(SyncEvent)) == 2
    assert await case.db.scalar(select(func.count()).where(SyncEvent.action == "PURGE")) == 0
    assert await (await conn.execute("SELECT count(*) FROM po_header")).fetchone() == (1,)
