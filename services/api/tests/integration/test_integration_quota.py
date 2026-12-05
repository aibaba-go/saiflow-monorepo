import asyncio
from contextlib import AsyncExitStack
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.db import create_engine, create_sessionmaker
from app.errors import AppError
from app.integration.runtime import IntegrationRuntime
from app.models import IntegrationApp
from tests.integration.test_integration_apps import create
from tests.integration.test_sync_api_targets import sync_admin as _sync_admin

pytestmark = pytest.mark.integration
sync_admin = _sync_admin


@pytest.fixture
async def quota_case(sync_admin, db, migrated_db):
    saved = await create(sync_admin, rate_per_minute=10, max_concurrency=2)
    app = await db.get(IntegrationApp, saved["id"])
    await db.commit()
    settings = migrated_db.model_copy(
        update={
            "db_user": "saiflow_v3_query",
            "db_password": SecretStr("local-query"),
        }
    )
    engines = [create_engine(settings), create_engine(settings)]
    try:
        yield app, [create_sessionmaker(engine) for engine in engines]
    finally:
        for engine in engines:
            await engine.dispose()


async def test_rate_is_shared_across_two_replicas(quota_case, db):
    from app.integration.quota import check_rate

    app, makers = quota_case
    for index in range(10):
        async with makers[index % 2]() as session:
            await check_rate(session, app)
    async with makers[1]() as session:
        with pytest.raises(AppError) as caught:
            await check_rate(session, app)
    assert caught.value.status == 429 and caught.value.code == "integration_rate_limited"
    assert 1 <= int(caught.value.headers["Retry-After"]) <= 60
    assert await db.scalar(text("SELECT max(count) FROM integration_rate_windows")) == 10


async def test_simultaneous_rate_checks_cannot_exceed_limit(quota_case):
    from app.integration.quota import check_rate

    app, makers = quota_case

    async def attempt(index):
        async with makers[index % 2]() as session:
            try:
                await check_rate(session, app)
                return 200
            except AppError as exc:
                return exc.status

    statuses = await asyncio.gather(*(attempt(i) for i in range(20)))
    assert statuses.count(200) == statuses.count(429) == 10


async def test_concurrency_limit_and_release(quota_case, db):
    from app.integration.quota import lease

    app, makers = quota_case
    async with AsyncExitStack() as stack:
        first = AsyncExitStack()
        await stack.enter_async_context(first)
        await first.enter_async_context(lease(makers[0], app, IntegrationRuntime(), "query-1"))
        await stack.enter_async_context(lease(makers[1], app, IntegrationRuntime(), "query-2"))
        with pytest.raises(AppError) as caught:
            async with lease(makers[0], app, IntegrationRuntime(), "query-1"):
                pytest.fail("Third request must not enter")
        assert caught.value.status == 429 and caught.value.code == "integration_concurrency_limited"
        assert caught.value.headers["Retry-After"] == "1"
        await first.aclose()
        async with lease(makers[0], app, IntegrationRuntime(), "query-1"):
            assert await db.scalar(text("SELECT count(*) FROM integration_leases")) == 2
    assert await db.scalar(text("SELECT count(*) FROM integration_leases")) == 0


async def test_other_app_unaffected(quota_case, sync_admin, db):
    from app.integration.quota import check_rate, lease

    first, makers = quota_case
    saved = await create(sync_admin, name="Other", rate_per_minute=1, max_concurrency=1)
    other = await db.get(IntegrationApp, saved["id"])
    await db.commit()
    async with lease(makers[0], first, IntegrationRuntime(), "query-1"):
        async with lease(makers[1], other, IntegrationRuntime(), "query-2"):
            async with makers[1]() as session:
                await check_rate(session, other)
    async with makers[0]() as session:
        await check_rate(session, first)


async def test_expired_lease_is_reclaimed(quota_case, db):
    from app.integration.quota import lease

    app, makers = quota_case
    for _ in range(2):
        await db.execute(
            text(
                "INSERT INTO integration_leases (id,app_id,replica,expires_at) "
                "VALUES (:id,:app,'dead',now()-interval '1s')"
            ),
            {"id": uuid4(), "app": app.id},
        )
    await db.commit()
    async with lease(makers[0], app, IntegrationRuntime(query_timeout_seconds=3), "query-1"):
        assert await db.scalar(text("SELECT count(*) FROM integration_leases")) == 1
        assert await db.scalar(
            text("SELECT expires_at>now()+interval '5s' FROM integration_leases")
        )


async def test_coordinator_failure_returns_503(quota_case, db_engine):
    from app.integration.quota import lease

    app, makers = quota_case
    async with db_engine.begin() as locker:
        await locker.execute(text("LOCK TABLE integration_leases IN ACCESS EXCLUSIVE MODE"))
        started = monotonic()
        with pytest.raises(AppError) as caught:
            async with lease(makers[0], app, IntegrationRuntime(), "query-1"):
                pytest.fail("Unavailable coordinator must not fail open")
        assert caught.value.status == 503 and caught.value.code == "integration_quota_unavailable"
        assert monotonic() - started < 4
    async with lease(makers[1], app, IntegrationRuntime(), "query-2"):
        pass


async def test_rate_coordinator_failure_returns_503(quota_case, db_engine):
    from app.integration.quota import check_rate

    app, makers = quota_case
    async with db_engine.begin() as locker:
        await locker.execute(text("LOCK TABLE integration_rate_windows IN ACCESS EXCLUSIVE MODE"))
        async with makers[0]() as session:
            with pytest.raises(AppError) as caught:
                await check_rate(session, app)
        assert caught.value.status == 503 and caught.value.code == "integration_quota_unavailable"


async def test_cancelled_request_releases_lease(quota_case, db):
    from app.integration.quota import lease

    app, makers = quota_case
    entered = asyncio.Event()

    async def query():
        async with lease(makers[0], app, IntegrationRuntime(), "query-1"):
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(query())
    await asyncio.wait_for(entered.wait(), timeout=3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await db.scalar(text("SELECT count(*) FROM integration_leases")) == 0


async def test_bigint_app_id_uses_safe_lock_key(quota_case, db):
    from app.integration.quota import lease

    app, makers = quota_case
    old_id, new_id = app.id, 2**31 + 3
    await db.execute(
        text("UPDATE integration_apps SET id=:new WHERE id=:old"), {"new": new_id, "old": old_id}
    )
    await db.commit()
    identity = SimpleNamespace(id=new_id, max_concurrency=1)
    async with lease(makers[0], identity, IntegrationRuntime(), "query-1"):
        assert await db.scalar(text("SELECT app_id FROM integration_leases")) == new_id


async def test_old_rate_windows_are_purged(quota_case, db):
    from app.integration.quota import check_rate

    app, makers = quota_case
    await db.execute(
        text(
            "INSERT INTO integration_rate_windows (app_id,window_start,count) "
            "VALUES (:app,now()-interval '2 hours',1)"
        ),
        {"app": app.id},
    )
    await db.commit()
    async with makers[0]() as session:
        await check_rate(session, app)
    assert await db.scalar(text("SELECT count(*) FROM integration_rate_windows")) == 1
