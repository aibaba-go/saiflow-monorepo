from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.models import (
    IntegrationApp,
    IntegrationNode,
    IntegrationQueryLog,
    SyncEvent,
    SyncRule,
    SyncTarget,
)

Log = IntegrationQueryLog


@dataclass(frozen=True)
class LogFilter:
    created_from: datetime | None = None
    created_to: datetime | None = None
    app_id: int | None = None
    tenant_id: int | None = None
    rule_code: str | None = None
    outcome: str | None = None
    status_code: int | None = None
    request_id: str | None = None
    page: int = 1
    page_size: int = 50


def _range_error() -> AppError:
    return AppError(422, "validation_error", "error.validation", ["from", "to"])


async def logs(db: AsyncSession, filters: LogFilter) -> dict:
    conditions = []
    if filters.created_from is not None:
        conditions.append(Log.created_at >= filters.created_from)
    if filters.created_to is not None:
        conditions.append(Log.created_at < filters.created_to)
    if (
        filters.created_from is not None
        and filters.created_to is not None
        and filters.created_from >= filters.created_to
    ):
        raise _range_error()
    for name in ("app_id", "tenant_id", "rule_code", "status_code", "request_id"):
        value = getattr(filters, name)
        if value is not None:
            conditions.append(getattr(Log, name) == value)
    outcomes = {
        "success": Log.status_code == 200,
        "client_error": (Log.status_code >= 400)
        & (Log.status_code < 500)
        & Log.status_code.not_in([401, 403, 429]),
        "auth": Log.status_code.in_([401, 403]),
        "rate_limited": Log.status_code == 429,
        "server_error": Log.status_code >= 500,
    }
    if filters.outcome is not None:
        conditions.append(outcomes[filters.outcome])
    total = await db.scalar(select(func.count()).select_from(Log).where(*conditions))
    columns = [getattr(Log, name) for name in Log.__table__.columns.keys()]
    query = (
        select(*columns, IntegrationApp.name.label("app_name"))
        .outerjoin(IntegrationApp, IntegrationApp.id == Log.app_id)
        .where(*conditions)
        .order_by(Log.created_at.desc(), Log.id.desc())
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    )
    return {"items": [dict(row) for row in (await db.execute(query)).mappings()], "total": total}


def _aggregates():
    return [
        func.count().label("total"),
        func.count().filter(Log.status_code == 200).label("success"),
        func.count().filter(Log.status_code == 429).label("rate_limited"),
        func.percentile_cont(0.95).within_group(Log.duration_ms).label("p95_ms"),
    ]


async def _health(db: AsyncSession, now: datetime) -> dict:
    nodes = list(
        (await db.scalars(select(IntegrationNode).order_by(IntegrationNode.replica))).all()
    )
    target_rows = list((await db.scalars(select(SyncTarget).order_by(SyncTarget.id))).all())
    targets = []
    for target in target_rows:
        latest = None
        reachable = None
        for node in nodes:
            result = node.targets.get(str(target.id))
            if result is not None:
                checked = datetime.fromisoformat(result["checked_at"])
                if latest is None or checked > latest:
                    latest, reachable = checked, result["reachable"]
        targets.append(
            {
                "id": target.id,
                "name": target.name,
                "status": target.status,
                "reachable": reachable,
                "checked_at": latest,
            }
        )
    count, oldest = (
        await db.execute(
            select(func.count(), func.min(SyncEvent.created_at)).where(
                SyncEvent.status.in_(["PENDING", "RETRYING"])
            )
        )
    ).one()
    return {
        "nodes": [
            {
                "replica": node.replica,
                "alive": node.heartbeat_at > now - timedelta(seconds=45),
                "heartbeat_at": node.heartbeat_at,
                "version": node.version,
                "db_ok": node.db_ok,
            }
            for node in nodes
        ],
        "targets": targets,
        "backlog": {
            "count": count,
            "oldest_at": oldest,
            "oldest_age_seconds": max(0, int((now - oldest).total_seconds())) if oldest else None,
        },
    }


async def monitor(db: AsyncSession, since: datetime | None, until: datetime | None) -> dict:
    now = await db.scalar(select(func.now()))
    until = until or now
    since = since or until - timedelta(hours=24)
    span = until - since
    if span <= timedelta(0) or span > timedelta(days=31):
        raise _range_error()
    conditions = [Log.created_at >= since, Log.created_at < until]
    overview = dict((await db.execute(select(*_aggregates()).where(*conditions))).mappings().one())
    overview["success_rate"] = overview["success"] / overview["total"] if overview["total"] else 0
    code = func.coalesce(Log.error_code, cast(Log.status_code, String))
    failures = (
        await db.execute(
            select(code, func.count()).where(*conditions, Log.status_code != 200).group_by(code)
        )
    ).all()
    overview["non_success_by_code"] = dict(failures)
    interval = timedelta(hours=1) if span <= timedelta(hours=48) else timedelta(days=1)
    bucket = func.date_bin(interval, Log.created_at, datetime(1970, 1, 1, tzinfo=UTC))
    trend = (
        (
            await db.execute(
                select(bucket.label("bucket"), *_aggregates())
                .where(*conditions)
                .group_by(bucket)
                .order_by(bucket)
            )
        )
        .mappings()
        .all()
    )
    by_app = (
        (
            await db.execute(
                select(Log.app_id, IntegrationApp.name.label("app_name"), *_aggregates())
                .outerjoin(IntegrationApp, IntegrationApp.id == Log.app_id)
                .where(*conditions)
                .group_by(Log.app_id, IntegrationApp.name)
                .order_by(func.count().desc(), Log.app_id)
                .limit(20)
            )
        )
        .mappings()
        .all()
    )
    by_rule = (
        (
            await db.execute(
                select(Log.rule_code, SyncRule.name.label("rule_name"), *_aggregates())
                .outerjoin(SyncRule, SyncRule.rule_code == Log.rule_code)
                .where(*conditions)
                .group_by(Log.rule_code, SyncRule.name)
                .order_by(func.count().desc(), Log.rule_code)
                .limit(20)
            )
        )
        .mappings()
        .all()
    )
    return {
        **overview,
        "trend": [dict(row) for row in trend],
        "by_app": [dict(row) for row in by_app],
        "by_rule": [dict(row) for row in by_rule],
        "health": await _health(db, now),
    }
