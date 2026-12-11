import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.clock import utcnow
from app.models import (
    OcrJob,
    ResultVersion,
    SyncEvent,
    SyncRule,
    SyncRuleVersion,
    SyncState,
    SyncTarget,
)
from app.services import sync_rule_service, sync_service
from app.services.sync_service import on_results_deleted
from tests.integration.test_sync_api_events import event_case as _event_case
from tests.integration.test_sync_api_events import failed_event, process
from tests.integration.test_sync_api_rules import rule_body
from tests.integration.test_sync_api_rules import rule_case as _rule_case
from tests.integration.test_sync_api_targets import PREFIX
from tests.integration.test_sync_api_targets import sync_admin as _sync_admin
from tests.integration.test_sync_executor import po_target as _po_target
from tests.integration.test_sync_retry import unused_port

pytestmark = pytest.mark.integration
event_case = _event_case
rule_case = _rule_case
sync_admin = _sync_admin
po_target = _po_target


async def delete_rule(sync_admin, rule_id, revision):
    return await sync_admin.delete(f"{PREFIX}/rules/{rule_id}", params={"revision": revision})


async def rows(conn):
    return (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0]


async def count(db, model, *where):
    return await db.scalar(select(func.count()).select_from(model).where(*where))


async def revision(db, rule_id):
    return await db.scalar(
        select(SyncRule.revision)
        .where(SyncRule.id == rule_id)
        .execution_options(populate_existing=True)
    )


async def assert_gone(sync_admin, db, rule_id):
    assert (await sync_admin.get(f"{PREFIX}/rules/{rule_id}")).status_code == 404
    assert await count(db, SyncRule, SyncRule.id == rule_id) == 0
    assert await count(db, SyncRuleVersion, SyncRuleVersion.rule_id == rule_id) == 0
    assert await count(db, SyncEvent, SyncEvent.rule_id == rule_id) == 0
    assert await count(db, SyncState, SyncState.rule_id == rule_id) == 0


async def break_target(db, target_id):
    target = await db.get(SyncTarget, target_id)
    original = target.port
    target.port, target.revision = unused_port(), target.revision + 1
    await db.commit()
    return target, original


async def restore_target(db, target, port):
    target.port, target.revision = port, target.revision + 1
    await db.commit()


async def test_delete_never_synced_rule_immediately(sync_admin, event_case):
    case, _, rule, _ = event_case
    response = await delete_rule(sync_admin, rule.id, rule.revision)
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": True, "jobs": 0}
    await assert_gone(sync_admin, case.db, rule.id)
    audit = "SELECT count(*) FROM audit_log WHERE action='sync.rule.delete'"
    assert await case.db.scalar(text(audit)) == 1


async def test_delete_synced_rule_cascades(sync_admin, event_case):
    case, _, rule, conn = event_case
    jobs = [await case.job(), await case.job()]
    jobs_query = (
        select(OcrJob.__table__).where(OcrJob.id.in_([job.id for job in jobs])).order_by(OcrJob.id)
    )
    results_query = select(ResultVersion.__table__).order_by(ResultVersion.id)
    original_jobs = (await case.db.execute(jobs_query)).all()
    original_results = (await case.db.execute(results_query)).all()
    assert await process(case) == 2
    assert await rows(conn) == 2
    assert (await (await conn.execute("SELECT count(*) FROM po_lines")).fetchone())[0] == 4
    response = await delete_rule(sync_admin, rule.id, rule.revision)
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": False, "jobs": 2}
    deleting = (await sync_admin.get(f"{PREFIX}/rules/{rule.id}")).json()
    assert deleting["status"] == "DELETING" and deleting["revision"] == rule.revision + 1
    listed = await sync_admin.get(f"{PREFIX}/rules", params={"status": "DELETING"})
    assert [item["id"] for item in listed.json()["items"]] == [rule.id]
    assert await process(case) == 2
    assert await rows(conn) == 0
    assert (await (await conn.execute("SELECT count(*) FROM po_lines")).fetchone())[0] == 0
    await assert_gone(sync_admin, case.db, rule.id)
    assert (await case.db.execute(jobs_query)).all() == original_jobs
    assert (await case.db.execute(results_query)).all() == original_results
    audit = "SELECT count(*) FROM audit_log WHERE action='sync.rule.delete'"
    assert await case.db.scalar(text(audit)) == 1


async def test_delete_revision_conflict_409(sync_admin, event_case):
    case, _, rule, conn = event_case
    await case.job()
    assert await process(case) == 1
    original = (await sync_admin.get(f"{PREFIX}/rules/{rule.id}")).json()
    events_query = select(SyncEvent.__table__).order_by(SyncEvent.id)
    original_events = (await case.db.execute(events_query)).all()
    response = await delete_rule(sync_admin, rule.id, rule.revision + 1)
    assert response.status_code == 409 and response.json()["code"] == "sync_revision_conflict"
    assert (await sync_admin.get(f"{PREFIX}/rules/{rule.id}")).json() == original
    assert (await case.db.execute(events_query)).all() == original_events
    assert await rows(conn) == 1
    assert (await (await conn.execute("SELECT count(*) FROM po_lines")).fetchone())[0] == 2


async def test_deleting_rule_not_registered_and_blocks_operations(sync_admin, event_case):
    case, target, rule, conn = event_case
    job = await case.job()
    await process(case)
    response = await delete_rule(sync_admin, rule.id, rule.revision)
    assert response.json() == {"deleted": False, "jobs": 1}
    current = await revision(case.db, rule.id)
    later = await case.job()
    assert await count(case.db, SyncEvent, SyncEvent.job_id == later.id) == 0
    assert await on_results_deleted(case.db, job) == 0
    await case.db.commit()
    calls = [
        sync_admin.put(f"{PREFIX}/rules/{rule.id}", json=rule_body(case, target, revision=current)),
        sync_admin.post(
            f"{PREFIX}/rules/{rule.id}/status", json={"status": "ACTIVE", "revision": current}
        ),
        sync_admin.post(f"{PREFIX}/rules/{rule.id}/copy", json={"name": "Copy"}),
        sync_admin.post(
            f"{PREFIX}/rules/{rule.id}/backfill",
            json={"date_from": "2026-11-01", "date_to": "2026-11-02"},
        ),
    ]
    for call in calls:
        blocked = await call
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["code"] == "sync_rule_deleting"
    assert await count(case.db, SyncRule) == 1
    assert await process(case) == 1
    assert await rows(conn) == 0
    await assert_gone(sync_admin, case.db, rule.id)


async def test_delete_retry_after_target_failure(sync_admin, event_case):
    case, target, rule, conn = event_case
    runtime = (await sync_admin.get(f"{PREFIX}/settings/runtime")).json()
    await sync_admin.put(f"{PREFIX}/settings/runtime", json={**runtime, "max_retries": 0})
    await case.job()
    await process(case)
    await delete_rule(sync_admin, rule.id, rule.revision)
    saved, port = await break_target(case.db, target["id"])
    assert await process(case) == 1
    purge = await case.db.scalar(select(SyncEvent).where(SyncEvent.action == "PURGE"))
    assert purge.status == "FAILED"
    deleting = (await sync_admin.get(f"{PREFIX}/rules/{rule.id}")).json()
    assert deleting["status"] == "DELETING" and deleting["failed_count"] >= 1
    assert await rows(conn) == 1
    await restore_target(case.db, saved, port)
    again = await delete_rule(sync_admin, rule.id, await revision(case.db, rule.id))
    assert again.status_code == 200, again.text
    assert again.json() == {"deleted": False, "jobs": 1}
    assert await process(case) == 1
    assert await rows(conn) == 0
    await assert_gone(sync_admin, case.db, rule.id)


async def test_delete_with_retrying_write_not_blocked(sync_admin, event_case):
    case, _, rule, conn = event_case
    job = await case.job()
    await process(case)
    case.db.add(
        SyncEvent(
            job_id=job.id,
            tenant_id=job.tenant_id,
            rule_id=rule.id,
            target_id=rule.target_id,
            trigger="RETRY",
            status="RETRYING",
            next_attempt_at=utcnow() + timedelta(hours=1),
        )
    )
    await case.db.commit()
    response = await delete_rule(sync_admin, rule.id, rule.revision)
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": False, "jobs": 1}
    assert await process(case) == 1
    assert await rows(conn) == 0
    await assert_gone(sync_admin, case.db, rule.id)


async def test_delete_again_skips_jobs_with_pending_purge(sync_admin, event_case):
    case, _, rule, conn = event_case
    await case.job()
    await case.job()
    await process(case)
    await delete_rule(sync_admin, rule.id, rule.revision)
    again = await delete_rule(sync_admin, rule.id, await revision(case.db, rule.id))
    assert again.status_code == 200, again.text
    assert again.json() == {"deleted": False, "jobs": 2}
    assert await count(case.db, SyncEvent, SyncEvent.action == "PURGE") == 2
    assert await process(case) == 2
    assert await rows(conn) == 0
    await assert_gone(sync_admin, case.db, rule.id)


async def test_confirm_during_immediate_delete_keeps_job(sync_admin, event_case, monkeypatch):
    case, _, rule, _ = event_case
    deleting, confirming, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    real_record, real_official = sync_rule_service.record, sync_service.on_official
    backend_pid = None

    async def pause_delete(*args, **kwargs):
        deleting.set()
        await asyncio.wait_for(release.wait(), 5)
        return await real_record(*args, **kwargs)

    async def observe_confirmation(db, job):
        nonlocal backend_pid
        backend_pid = await db.scalar(text("SELECT pg_backend_pid()"))
        confirming.set()
        return await real_official(db, job)

    async def wait_for_lock():
        async with case.maker() as observer:
            while True:
                await observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                waiting = await observer.scalar(
                    text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"),
                    {"pid": backend_pid},
                )
                if waiting == "Lock":
                    return

    monkeypatch.setattr(sync_rule_service, "record", pause_delete)
    monkeypatch.setattr(sync_service, "on_official", observe_confirmation)
    deletion = asyncio.create_task(delete_rule(sync_admin, rule.id, rule.revision))
    await asyncio.wait_for(deleting.wait(), 5)
    confirmation = asyncio.create_task(case.job())
    try:
        await asyncio.wait_for(confirming.wait(), 5)
        await asyncio.wait_for(wait_for_lock(), 5)
    finally:
        release.set()
    response = await asyncio.wait_for(deletion, 5)
    assert response.status_code == 200 and response.json()["deleted"] is True
    job = await asyncio.wait_for(confirmation, 5)
    assert job.review_status == "CONFIRMED"
    assert await count(case.db, ResultVersion, ResultVersion.job_id == job.id) == 1
    assert await count(case.db, SyncEvent, SyncEvent.job_id == job.id) == 0


async def test_delete_busy_confirmation_retries_without_deadlock(sync_admin, event_case):
    case, _, rule, _ = event_case
    job = await case.job()
    await process(case)
    await case.db.execute(select(OcrJob.id).where(OcrJob.id == job.id).with_for_update())
    try:
        response = await asyncio.wait_for(delete_rule(sync_admin, rule.id, rule.revision), 2)
        assert response.status_code == 409 and response.json()["code"] == "sync_events_busy"
    finally:
        await case.db.rollback()
    await case.db.refresh(rule)
    assert await revision(case.db, rule.id) == rule.revision
    retry = await delete_rule(sync_admin, rule.id, rule.revision)
    assert retry.status_code == 200 and retry.json()["deleted"] is False
    await process(case)
    await assert_gone(sync_admin, case.db, rule.id)


async def test_purge_retries_finalization_after_rule_lock_released(sync_admin, event_case):
    case, _, rule, conn = event_case
    rule_id = rule.id
    await case.job()
    await process(case)
    await delete_rule(sync_admin, rule_id, rule.revision)
    await case.db.execute(
        select(SyncRule.id).where(SyncRule.id == rule_id).with_for_update(read=True, key_share=True)
    )
    try:
        await process(case)
        assert await rows(conn) == 0
        assert await count(case.db, SyncEvent, SyncEvent.action == "PURGE") == 1
    finally:
        await case.db.rollback()
    assert await process(case) == 1
    await assert_gone(sync_admin, case.db, rule_id)


async def test_retry_skips_writes_of_deleting_rule(sync_admin, event_case):
    case, _, rule, _ = event_case
    failed = await failed_event(case, rule)
    response = await delete_rule(sync_admin, rule.id, rule.revision)
    assert response.json() == {"deleted": False, "jobs": 1}
    retry = await sync_admin.post(f"{PREFIX}/events/retry", json={"ids": [failed.id]})
    assert retry.status_code == 200 and retry.json()["retried"] == 0
    assert await process(case) == 1
    await assert_gone(sync_admin, case.db, rule.id)
