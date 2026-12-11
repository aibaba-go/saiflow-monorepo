# ruff: noqa: F811
import asyncio

import psycopg
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResultVersion, SyncEvent, SyncState
from app.services import sync_service
from app.sync.runtime import DEFAULTS, save_runtime
from tests.integration.sync_fixtures import SYNC_DB_B, SYNC_USER_B, conninfo
from tests.integration.sync_helpers import build_case
from tests.integration.test_sync_executor import po_target  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
async def worker_case(db, db_engine, sync_db, po_target):
    case = await build_case(db, db_engine, sync_db)
    target = await case.target()
    rule = await case.rule(target)
    await db.commit()
    return case, target, rule, po_target[0]


@pytest.fixture
async def sync_pool(worker_case):
    from app.sync.worker import TargetPool

    pool = TargetPool(worker_case[0].settings)
    try:
        yield pool
    finally:
        await pool.close_all()


async def event_rows(db):
    return list(
        (
            await db.scalars(
                select(SyncEvent).order_by(SyncEvent.id).execution_options(populate_existing=True)
            )
        ).all()
    )


async def test_confirm_writes_within_one_pass(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, target, rule, conn = worker_case
    job = await case.job()
    assert await run_once(case.maker, case.settings, sync_pool) == 1
    rows = await event_rows(case.db)
    assert (rows[0].status, rows[0].action, rows[0].rule_version) == ("SUCCEEDED", "WRITE", 1)
    state = await case.db.get(SyncState, (job.id, rule.id))
    assert state.target_id == target.id and state.template_code == "sync_po"
    assert state.tenant_name == "PO Owner"
    assert await (await conn.execute("SELECT po_no FROM po_header")).fetchone() == ("PO-0012",)
    assert rows[0].step_rows == {
        "header": {"deleted": 0, "written": 1},
        "lines": {"deleted": 0, "written": 2},
    }


async def test_two_targets_each_written(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, _, conn = worker_case
    target_b = await case.target(name="PO B", database=SYNC_DB_B, username=SYNC_USER_B)
    cfg = {
        "steps": [
            {
                "key": "header",
                "table": "po_sink",
                "link_column": "saiflow_job_id",
                "columns": [
                    {"column": "saiflow_job_id", "source": {"kind": "sys", "name": "job_id"}},
                    {"column": "po_no", "source": {"kind": "field", "path": "header.po_no"}},
                ],
            }
        ]
    }
    await case.rule(target_b, name="PO B rule", config=cfg)
    async with await psycopg.AsyncConnection.connect(
        **conninfo(case.settings, SYNC_DB_B),
        autocommit=True,
    ) as second:
        await second.execute("CREATE TABLE po_sink(saiflow_job_id text PRIMARY KEY, po_no text)")
        try:
            await case.job()
            assert await run_once(case.maker, case.settings, sync_pool) == 2
            assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
            row = await (await second.execute("SELECT po_no FROM po_sink")).fetchone()
            assert row == ("PO-0012",)
            assert [e.status for e in await event_rows(case.db)] == ["SUCCEEDED", "SUCCEEDED"]
        finally:
            await sync_pool.close_all()
            await second.execute("DROP TABLE po_sink")


async def test_master_switch_off_keeps_pending(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, _, conn = worker_case
    await case.job()
    await save_runtime(case.db, DEFAULTS.model_copy(update={"enabled": False}), case.admin.id)
    assert await run_once(case.maker, case.settings, sync_pool) == 0
    assert [e.status for e in await event_rows(case.db)] == ["PENDING"]
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0


async def test_disabled_target_keeps_pending_then_writes(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, target, _, _ = worker_case
    await case.job()
    target.status = "DISABLED"
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 0
    target.status = "ENABLED"
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 1


async def test_reconfirm_replaces_lines(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, _, conn = worker_case
    three = [{"sku": key, "qty": "1"} for key in ("A", "B", "C")]
    job = await case.job(goods=three)
    await run_once(case.maker, case.settings, sync_pool)
    version = await case.db.get(ResultVersion, job.confirmed_version_id)
    content = dict(version.structured)
    content["items"] = {"goods": three[:2]}
    version.structured = content
    await sync_service.on_official(case.db, job)
    await case.db.commit()
    await run_once(case.maker, case.settings, sync_pool)
    assert (await (await conn.execute("SELECT count(*) FROM po_lines")).fetchone())[0] == 2


@pytest.mark.parametrize("revoke", ["DELETE", "KEEP"])
async def test_delete_results_revokes(worker_case, sync_pool, revoke):
    from app.sync.worker import run_once

    case, _, rule, conn = worker_case
    if revoke == "KEEP":
        from app.models import SyncRuleVersion

        rule.config = {**rule.config, "revoke": "KEEP"}
        snapshot = await case.db.get(SyncRuleVersion, (rule.id, 1))
        snapshot.config = rule.config
    job = await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    await sync_service.on_results_deleted(case.db, job)
    job.confirmed_version_id = None
    job.review_status = "UNREVIEWED"
    job.official_at = None
    await case.db.commit()
    await run_once(case.maker, case.settings, sync_pool)
    assert not await case.db.get(SyncState, (job.id, rule.id))
    assert (await event_rows(case.db))[-1].action == "REVOKE"
    expected = int(revoke == "KEEP")
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == expected


async def test_confirm_then_delete_before_worker_runs(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, rule, conn = worker_case
    job = await case.job()
    await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "BACKFILL")
    job.review_status = "UNREVIEWED"
    job.confirmed_version_id = None
    job.official_at = None
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 2
    rows = await event_rows(case.db)
    assert rows[0].action == "NONE" and rows[0].note == "无需处理"
    assert rows[1].status == "SUCCEEDED" and rows[1].note == "已合并"
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0


async def test_purge_deletes_rows_then_records(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, rule, conn = worker_case
    job = await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "RECORD_DELETE", "PURGE")
    await case.db.commit()
    await run_once(case.maker, case.settings, sync_pool)
    assert await event_rows(case.db) == []
    assert not await case.db.get(SyncState, (job.id, rule.id))
    assert job.review_status == "CONFIRMED" and job.confirmed_version_id is not None
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0


async def test_purge_is_a_barrier(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, rule, conn = worker_case
    job = await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "RECORD_DELETE", "PURGE")
    after = await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "CONFIRM")
    after_id = after.id
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 2
    rows = await event_rows(case.db)
    assert [(e.id, e.action) for e in rows] == [(after_id, "WRITE")]
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1


async def test_registered_before_target_enabled_is_processed_later(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, target, _, _ = worker_case
    target.status = "DISABLED"
    await case.job()
    assert await run_once(case.maker, case.settings, sync_pool) == 0
    target.status = "ENABLED"
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 1


async def test_crash_after_target_commit_is_idempotent(worker_case, sync_pool, monkeypatch):
    from app.sync.worker import run_once

    case, _, _, conn = worker_case
    await case.job()
    real_commit = AsyncSession.commit

    async def crash(db):
        count = (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0]
        if count:
            raise RuntimeError("crash after target commit")
        await real_commit(db)

    monkeypatch.setattr(AsyncSession, "commit", crash)
    with pytest.raises(RuntimeError, match="crash after target commit"):
        await run_once(case.maker, case.settings, sync_pool)
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
    monkeypatch.setattr(AsyncSession, "commit", real_commit)
    assert await run_once(case.maker, case.settings, sync_pool) == 1
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
    assert (await (await conn.execute("SELECT count(*) FROM po_lines")).fetchone())[0] == 2


async def test_crash_then_result_deletion_removes_unrecorded_target_write(
    worker_case,
    sync_pool,
    monkeypatch,
):
    from app.sync.worker import run_once

    case, _, _, conn = worker_case
    job = await case.job()
    real_commit = AsyncSession.commit

    async def crash_after_write(db):
        count = (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0]
        if count:
            raise RuntimeError("crash after target commit")
        await real_commit(db)

    monkeypatch.setattr(AsyncSession, "commit", crash_after_write)
    with pytest.raises(RuntimeError, match="crash after target commit"):
        await run_once(case.maker, case.settings, sync_pool)
    monkeypatch.setattr(AsyncSession, "commit", real_commit)
    await sync_service.on_results_deleted(case.db, job)
    job.confirmed_version_id = None
    job.review_status, job.official_at = "UNREVIEWED", None
    await case.db.commit()
    await run_once(case.maker, case.settings, sync_pool)
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0


async def test_backfill_events_after_confirm_events(worker_case, sync_pool):
    from app.sync.worker import run_once

    case, _, rule, _ = worker_case
    first = await case.job(register=False)
    backfill = await sync_service.enqueue(case.db, first.id, first.tenant_id, rule, "BACKFILL")
    await case.db.commit()
    await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    rows = await event_rows(case.db)
    assert rows[0].id == backfill.id and rows[0].finished_at >= rows[1].finished_at


async def test_delete_during_first_write_cannot_lose_revocation(
    worker_case,
    sync_pool,
    monkeypatch,
    store,
):
    from app.permissions import ALL
    from app.services import job_service
    from app.services.session_service import Principal
    from app.services.tenant_access import TenantContext
    from app.sync import worker

    case, _, _, conn = worker_case
    job = await case.job()
    entered, release = asyncio.Event(), asyncio.Event()
    real_write = worker.write_job

    async def blocked_write(*args, **kwargs):
        entered.set()
        await release.wait()
        return await real_write(*args, **kwargs)

    monkeypatch.setattr(worker, "write_job", blocked_write)
    running = asyncio.create_task(worker.run_once(case.maker, case.settings, sync_pool))
    await asyncio.wait_for(entered.wait(), 3)

    async def delete():
        async with case.maker() as db:
            ctx = TenantContext(
                case.tenant.id,
                "personal",
                case.tenant.owner_user_id,
                True,
                None,
                ALL,
            )
            principal = Principal("user", 0, case.tenant.id, case.tenant.owner_user_id)
            await job_service.delete_results(db, store, ctx, principal, job.id)
            await db.commit()

    deleting = asyncio.create_task(delete())
    try:
        done, _ = await asyncio.wait({deleting}, timeout=0.1)
        assert not done
    finally:
        release.set()
        await running
        await deleting
    monkeypatch.setattr(worker, "write_job", real_write)
    await worker.run_once(case.maker, case.settings, sync_pool)
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0
    assert (await event_rows(case.db))[-1].action == "REVOKE"


async def test_real_notification_wakes_worker_before_poll(worker_case, monkeypatch):
    from app.sync import worker

    case, _, _, conn = worker_case
    await save_runtime(case.db, DEFAULTS.model_copy(update={"poll_seconds": 60}), case.admin.id)
    ready, processed, stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
    real_once = worker.run_once

    async def observed(*args, **kwargs):
        count = await real_once(*args, **kwargs)
        ready.set()
        if count:
            processed.set()
        return count

    monkeypatch.setattr(worker, "run_once", observed)
    running = asyncio.create_task(worker.loop(case.maker, case.settings, stop))
    try:
        await asyncio.wait_for(ready.wait(), 3)
        await case.job()
        await asyncio.wait_for(processed.wait(), 3)
        assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
    finally:
        stop.set()
        await asyncio.wait_for(running, 3)


async def test_runtime_timeout_change_reconfigures_cached_connection(worker_case, sync_pool):
    case, target, _, _ = worker_case
    before = await sync_pool.get(target, DEFAULTS)
    after = await sync_pool.get(
        target,
        DEFAULTS.model_copy(update={"statement_timeout_seconds": 2}),
    )
    value = (await (await after.execute("SHOW statement_timeout")).fetchone())[0]
    assert value == "2s"
    assert after is not before and before.closed
    await after.rollback()


async def test_target_revision_change_rebuilds_connection(worker_case, sync_pool):
    case, target, _, _ = worker_case
    before = await sync_pool.get(target, DEFAULTS)
    target.revision += 1
    await case.db.commit()
    after = await sync_pool.get(target, DEFAULTS)
    assert after is not before and before.closed
    assert not after.closed
    await after.rollback()
