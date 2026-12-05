import asyncio
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import AppError
from app.integration.runtime import IntegrationRuntime
from app.locks import xact_lock
from app.models import IntegrationApp

logger = logging.getLogger("app.integration.quota")


def _unavailable() -> AppError:
    return AppError(503, "integration_quota_unavailable", "error.integration_quota_unavailable")


def _limited(kind: str, retry: int) -> AppError:
    return AppError(
        429,
        f"integration_{kind}_limited",
        f"error.integration_{kind}_limited",
        headers={"Retry-After": str(retry)},
    )


async def check_rate(db: AsyncSession, app: IntegrationApp) -> None:
    try:
        async with asyncio.timeout(2):
            await db.execute(
                text(
                    "DELETE FROM integration_rate_windows "
                    "WHERE app_id=:app AND window_start<now()-interval '1 hour'"
                ),
                {"app": app.id},
            )
            count = await db.scalar(
                text(
                    "INSERT INTO integration_rate_windows (app_id,window_start,count) "
                    "VALUES (:app,date_trunc('minute',now()),1) "
                    "ON CONFLICT (app_id,window_start) DO UPDATE "
                    "SET count=integration_rate_windows.count+1 "
                    "WHERE integration_rate_windows.count<:limit RETURNING count"
                ),
                {"app": app.id, "limit": app.rate_per_minute},
            )
            retry = (
                await db.scalar(
                    text(
                        "SELECT greatest(1,ceil(extract(epoch FROM "
                        "date_trunc('minute',now())+interval '1 minute'-now())))::int"
                    )
                )
                if count is None
                else 1
            )
            await db.commit()
    except (SQLAlchemyError, TimeoutError):
        await db.rollback()
        raise _unavailable() from None
    if count is None:
        raise _limited("rate", retry)


@asynccontextmanager
async def lease(
    session_factory: async_sessionmaker[AsyncSession],
    app: IntegrationApp,
    rt: IntegrationRuntime,
    replica: str,
):
    ident = uuid4()
    try:
        async with asyncio.timeout(2):
            async with session_factory() as db, db.begin():
                await xact_lock(db, 4207102, app.id)
                await db.execute(
                    text("DELETE FROM integration_leases WHERE app_id=:app AND expires_at<=now()"),
                    {"app": app.id},
                )
                active = await db.scalar(
                    text("SELECT count(*) FROM integration_leases WHERE app_id=:app"),
                    {"app": app.id},
                )
                if active >= app.max_concurrency:
                    raise _limited("concurrency", 1)
                await db.execute(
                    text(
                        "INSERT INTO integration_leases (id,app_id,replica,expires_at) "
                        "VALUES (:id,:app,:replica,now()+:seconds*interval '1 second')"
                    ),
                    {
                        "id": ident,
                        "app": app.id,
                        "replica": replica,
                        "seconds": rt.query_timeout_seconds + 5,
                    },
                )
    except (SQLAlchemyError, TimeoutError):
        raise _unavailable() from None
    try:
        yield
    finally:
        try:
            async with asyncio.timeout(2):
                async with session_factory() as db, db.begin():
                    await db.execute(
                        text("DELETE FROM integration_leases WHERE id=:id"), {"id": ident}
                    )
        except (SQLAlchemyError, TimeoutError) as exc:
            logger.warning("lease cleanup failed: %s", type(exc).__name__)
