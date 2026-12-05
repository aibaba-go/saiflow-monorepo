import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.clock import utcnow
from app.integration.runtime import load_integration_runtime
from app.models import IntegrationNode, IntegrationQueryLog, SyncRule, SyncTarget

logger = logging.getLogger("app.integration.heartbeat")


async def heartbeat_once(settings, session_factory, pools, started_at: datetime) -> None:
    async with session_factory() as db:
        async with asyncio.timeout(2):
            await db.execute(select(1))
            rt = await load_integration_runtime(db)
            targets = list(
                (
                    await db.scalars(
                        select(SyncTarget)
                        .join(SyncRule, SyncRule.target_id == SyncTarget.id)
                        .where(SyncRule.api_published.is_(True), SyncRule.status != "DELETING")
                        .distinct()
                    )
                ).all()
            )
            await db.commit()
    results = {}
    for target in targets:
        reachable = False
        if target.status == "ENABLED" and target.reader_username and target.reader_password_cipher:
            try:
                async with asyncio.timeout(3):
                    async with pools.connection(settings, target, rt) as conn:
                        await conn.execute("SELECT 1")
                        reachable = True
            except Exception:
                pass
        results[str(target.id)] = {"reachable": reachable, "checked_at": utcnow().isoformat()}
    async with asyncio.timeout(2):
        async with session_factory() as db, db.begin():
            values = {
                "replica": settings.query_replica,
                "version": settings.app_version,
                "started_at": started_at,
                "heartbeat_at": func.now(),
                "db_ok": True,
                "targets": results,
            }
            await db.execute(
                insert(IntegrationNode)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[IntegrationNode.replica],
                    set_={key: value for key, value in values.items() if key != "replica"},
                )
            )
            expired = (
                select(IntegrationQueryLog.id)
                .where(
                    IntegrationQueryLog.created_at
                    < func.now() - timedelta(days=rt.log_retention_days)
                )
                .order_by(IntegrationQueryLog.created_at)
                .limit(1000)
            )
            await db.execute(delete(IntegrationQueryLog).where(IntegrationQueryLog.id.in_(expired)))


async def heartbeat_loop(settings, session_factory, pools, started_at: datetime) -> None:
    while True:
        try:
            await heartbeat_once(settings, session_factory, pools, started_at)
        except Exception as exc:
            logger.warning("query heartbeat unavailable: %s", type(exc).__name__)
        await asyncio.sleep(15)
