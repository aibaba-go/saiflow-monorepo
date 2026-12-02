# ruff: noqa: F811
import socket
from datetime import timedelta

import psycopg
import pytest

from app.clock import utcnow
from app.models import SyncTarget
from app.services import sync_service
from app.sync.runtime import DEFAULTS, save_runtime
from app.sync.worker import run_once
from tests.integration.sync_fixtures import SYNC_DB_B, SYNC_USER_B, conninfo
from tests.integration.test_sync_executor import po_target  # noqa: F401
from tests.integration.test_sync_worker import event_rows, sync_pool, worker_case  # noqa: F401

pytestmark = pytest.mark.integration


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def test_unavailable_target_retries_others_succeed(worker_case, sync_pool):
    case, target, _, conn = worker_case
    target_b = await case.target(name="PO B", database=SYNC_DB_B, username=SYNC_USER_B)
    await case.rule(
        target_b,
        name="PO B rule",
        config={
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
        },
    )
    async with await psycopg.AsyncConnection.connect(
        **conninfo(case.settings, SYNC_DB_B),
        autocommit=True,
    ) as second:
        await second.execute("CREATE TABLE po_sink(saiflow_job_id text PRIMARY KEY, po_no text)")
        try:
            target.port = unused_port()
            await case.job()
            clock = utcnow() + timedelta(seconds=1)
            assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 2
            rows = await event_rows(case.db)
            assert [e.status for e in rows] == ["RETRYING", "SUCCEEDED"]
            assert rows[0].attempts == 1
            assert rows[0].next_attempt_at == clock + timedelta(seconds=10)
            assert await (await second.execute("SELECT po_no FROM po_sink")).fetchone() == (
                "PO-0012",
            )
            target.port = case.settings.db_port
            target.revision += 1
            await case.db.commit()
            assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 0
            clock += timedelta(seconds=10)
            assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 1
            assert [e.status for e in await event_rows(case.db)] == ["SUCCEEDED", "SUCCEEDED"]
            assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
        finally:
            await sync_pool.close_all()
            await second.execute("DROP TABLE po_sink")


async def test_retries_exhausted_marks_failed(worker_case, sync_pool):
    case, target, _, _ = worker_case
    target.port = unused_port()
    await case.job()
    clock = utcnow() + timedelta(seconds=1)
    for attempt in range(1, 10):
        assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 1
        event = (await event_rows(case.db))[0]
        assert event.attempts == attempt
        if attempt <= 8:
            assert event.status == "RETRYING"
            delay = min(10 * 2 ** (attempt - 1), 7200)
            assert event.next_attempt_at == clock + timedelta(seconds=delay)
        else:
            assert event.status == "FAILED" and event.finished_at == clock
        clock += timedelta(hours=3)
    assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 0


async def test_paused_rule_resumes_and_disabled_registers_nothing(worker_case, sync_pool):
    case, _, rule, conn = worker_case
    rule.status = "PAUSED"
    await case.job()
    assert await run_once(case.maker, case.settings, sync_pool) == 0
    assert [e.status for e in await event_rows(case.db)] == ["PENDING"]
    rule.status = "ACTIVE"
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool) == 1
    rule.status = "DISABLED"
    await case.job()
    assert await run_once(case.maker, case.settings, sync_pool) == 0
    assert len(await event_rows(case.db)) == 1
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1


async def test_record_delete_target_down_keeps_records(worker_case, sync_pool):
    case, target, rule, conn = worker_case
    job = await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "RECORD_DELETE", "PURGE")
    target.port, target.revision = unused_port(), target.revision + 1
    rule.status = "DISABLED"
    await case.db.commit()
    clock = utcnow() + timedelta(seconds=1)
    assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 1
    assert [e.status for e in await event_rows(case.db)] == ["SUCCEEDED", "RETRYING"]
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1
    target.port, target.revision = case.settings.db_port, target.revision + 1
    await case.db.commit()
    clock += timedelta(seconds=10)
    await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t)
    assert await event_rows(case.db) == []
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 0
    assert job.review_status == "CONFIRMED"


async def test_no_records_are_auto_deleted(worker_case, sync_pool):
    case, _, _, _ = worker_case
    await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    clock = utcnow() + timedelta(days=3650)
    for _ in range(3):
        assert await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t) == 0
    assert [e.status for e in await event_rows(case.db)] == ["SUCCEEDED"]


async def test_last_check_throttled(worker_case, sync_pool):
    case, target, _, _ = worker_case
    target.port = unused_port()
    await case.job()
    target_id = target.id
    clock = utcnow() + timedelta(seconds=1)
    await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t)
    current = await case.db.get(SyncTarget, target_id, populate_existing=True)
    first = current.last_check
    assert first["ok"] is False and first["at"] == clock.isoformat()
    clock += timedelta(seconds=10)
    await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t)
    current = await case.db.get(SyncTarget, target_id, populate_existing=True)
    assert current.last_check == first
    clock += timedelta(seconds=61)
    await run_once(case.maker, case.settings, sync_pool, now=lambda t=clock: t)
    current = await case.db.get(SyncTarget, target_id, populate_existing=True)
    assert current.last_check["at"] == clock.isoformat()


async def test_retrying_purge_blocks_later_confirm_until_deleted(worker_case, sync_pool):
    case, target, rule, conn = worker_case
    job = await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "RECORD_DELETE", "PURGE")
    target.port, target.revision = unused_port(), target.revision + 1
    await case.db.commit()
    clock = utcnow() + timedelta(seconds=1)
    await run_once(case.maker, case.settings, sync_pool, now=lambda: clock)
    target.port, target.revision = case.settings.db_port, target.revision + 1
    after = await sync_service.enqueue(case.db, job.id, job.tenant_id, rule, "CONFIRM")
    after.next_attempt_at = clock
    await case.db.commit()
    assert await run_once(case.maker, case.settings, sync_pool, now=lambda: clock) == 0
    assert [e.status for e in await event_rows(case.db)] == [
        "SUCCEEDED",
        "RETRYING",
        "PENDING",
    ]
    clock += timedelta(seconds=10)
    assert await run_once(case.maker, case.settings, sync_pool, now=lambda: clock) == 2
    assert [e.action for e in await event_rows(case.db)] == ["WRITE"]
    assert (await (await conn.execute("SELECT count(*) FROM po_header")).fetchone())[0] == 1


async def test_zero_retries_fails_first_attempt(worker_case, sync_pool):
    case, target, _, _ = worker_case
    await save_runtime(case.db, DEFAULTS.model_copy(update={"max_retries": 0}), case.admin.id)
    target.port = unused_port()
    await case.job()
    await run_once(case.maker, case.settings, sync_pool)
    event = (await event_rows(case.db))[0]
    assert event.status == "FAILED" and event.attempts == 1
