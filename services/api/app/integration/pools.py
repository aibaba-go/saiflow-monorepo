import asyncio
import logging
from contextlib import asynccontextmanager

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.errors import AppError
from app.sync.connection import connect_reader


class _PoolLogFilter(logging.Filter):
    def filter(self, record):
        record.msg, record.args = "connection pool diagnostic", ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


class ReaderPools:
    def __init__(self):
        logger = logging.getLogger("psycopg.pool")
        if not any(isinstance(f, _PoolLogFilter) for f in logger.filters):
            logger.addFilter(_PoolLogFilter())
        self._pools: dict[int, tuple[tuple, AsyncConnectionPool]] = {}
        self._lock = asyncio.Lock()

    async def _pool(self, settings, target, rt):
        key = (
            target.revision,
            rt.query_timeout_seconds,
            rt.pool_max_per_target,
            rt.pool_wait_seconds,
        )
        async with self._lock:
            entry = self._pools.get(target.id)
            if entry and entry[0] == key:
                return entry[1]
            options = await connect_reader(settings, target, rt)
            if entry:
                await entry[1].close()
            pool = AsyncConnectionPool(
                kwargs={**options, "autocommit": True},
                min_size=0,
                max_size=rt.pool_max_per_target,
                timeout=rt.pool_wait_seconds,
                open=False,
                name=f"query-target-{target.id}",
            )
            await pool.open()
            self._pools[target.id] = (key, pool)
            return pool

    @asynccontextmanager
    async def connection(self, settings, target, rt):
        try:
            pool = await self._pool(settings, target, rt)
            async with pool.connection() as conn:
                try:
                    yield conn
                except (TimeoutError, asyncio.CancelledError):
                    try:
                        await asyncio.shield(conn.cancel_safe())
                    finally:
                        await conn.close()
                    raise
        except (PoolTimeout, psycopg.Error):
            raise AppError(
                503, "integration_unavailable", "error.integration_unavailable"
            ) from None

    async def close_all(self):
        async with self._lock:
            entries, self._pools = self._pools, {}
            for _, pool in entries.values():
                await pool.close()
