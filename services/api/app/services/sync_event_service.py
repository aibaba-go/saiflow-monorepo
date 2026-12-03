from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.models import (
    DocumentTemplateVersion,
    OcrJob,
    Organization,
    ResultVersion,
    SyncEvent,
    SyncRule,
    SyncTarget,
    TemplateMapping,
    Tenant,
    User,
)
from app.schemas.sync import SyncBackfillIn, SyncEventDeleteIn, SyncEventOut
from app.services.audit_service import record
from app.services.organization_service import Actor
from app.services.sync_rule_service import ensure_not_deleting, get_rule
from app.services.sync_service import enqueue
from app.services.sync_target_service import get_target
from app.sync.runtime import load_runtime

BANGKOK = ZoneInfo("Asia/Bangkok")


def backfill_bounds(date_from: date, date_to: date, max_days: int) -> tuple[datetime, datetime]:
    if (date_to - date_from).days + 1 > max_days:
        raise AppError(422, "sync_backfill_too_large", "error.sync_backfill_too_large")
    return (
        datetime.combine(date_from, time.min, BANGKOK).astimezone(UTC),
        datetime.combine(date_to, time.max, BANGKOK).astimezone(UTC),
    )


async def list_events(
    db: AsyncSession,
    *,
    target_id=None,
    rule_id=None,
    ids=None,
    status=None,
    job_id=None,
    tenant_id=None,
    created_from=None,
    created_to=None,
    page=1,
    page_size=50,
) -> dict:
    filters = []
    for name, value in (
        ("target_id", target_id),
        ("rule_id", rule_id),
        ("status", status),
        ("job_id", job_id),
        ("tenant_id", tenant_id),
    ):
        if value is not None:
            filters.append(getattr(SyncEvent, name) == value)
    if ids is not None:
        filters.append(SyncEvent.id.in_(ids))
    if created_from is not None:
        filters.append(SyncEvent.created_at >= created_from)
    if created_to is not None:
        filters.append(SyncEvent.created_at <= created_to)
    total = await db.scalar(select(func.count()).select_from(SyncEvent).where(*filters))
    rows = (
        await db.execute(
            select(
                SyncEvent,
                SyncRule.name,
                SyncTarget.name,
                func.coalesce(Organization.name, User.display_name, ""),
            )
            .select_from(SyncEvent)
            .join(SyncRule, SyncRule.id == SyncEvent.rule_id)
            .join(SyncTarget, SyncTarget.id == SyncEvent.target_id)
            .join(Tenant, Tenant.id == SyncEvent.tenant_id)
            .outerjoin(Organization, Organization.tenant_id == Tenant.id)
            .outerjoin(User, User.id == Tenant.owner_user_id)
            .where(*filters)
            .order_by(SyncEvent.created_at.desc(), SyncEvent.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    labels = {"rule_name", "target_name", "tenant_name"}
    return {
        "total": total,
        "items": [
            {
                **{
                    name: getattr(event, name)
                    for name in SyncEventOut.model_fields
                    if name not in labels
                },
                "rule_name": rule_name,
                "target_name": target_name,
                "tenant_name": tenant_name,
            }
            for event, rule_name, target_name, tenant_name in rows
        ],
    }


async def retry_events(db: AsyncSession, ids: list[int], admin_id: int) -> list[int]:
    rows = list(
        await db.scalars(
            select(SyncEvent)
            .where(SyncEvent.id.in_(ids), SyncEvent.status == "FAILED")
            .order_by(SyncEvent.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    registered = []
    for event in rows:
        rule = await get_rule(db, event.rule_id)
        if rule.status == "DELETING" and event.action != "PURGE":
            continue
        retry = await enqueue(
            db,
            event.job_id,
            event.tenant_id,
            rule,
            "RETRY",
            "PURGE" if event.action == "PURGE" else None,
        )
        registered.append(retry.id)
    await record(db, Actor("admin", admin_id).event("sync.events.retry", "sync_events", None))
    await db.commit()
    return registered


async def delete_events(db: AsyncSession, body: SyncEventDeleteIn, admin_id: int) -> dict:
    filters = []
    if body.ids is not None:
        filters.append(SyncEvent.id.in_(body.ids))
    else:
        selection = body.filter
        statuses = (
            ("SUCCEEDED", "FAILED") if selection.status == "FINISHED" else (selection.status,)
        )
        filters.extend(
            (
                SyncEvent.status.in_(statuses),
                SyncEvent.created_at < datetime.combine(selection.before, time.min, BANGKOK),
            )
        )
        if selection.target_id is not None:
            filters.append(SyncEvent.target_id == selection.target_id)
        if selection.rule_id is not None:
            filters.append(SyncEvent.rule_id == selection.rule_id)
    selected = (
        select(SyncEvent.job_id, SyncEvent.rule_id)
        .where(*filters)
        .distinct()
        .correlate(None)
        .subquery()
    )
    query = (
        select(SyncEvent)
        .where(
            tuple_(SyncEvent.job_id, SyncEvent.rule_id).in_(
                select(selected.c.job_id, selected.c.rule_id),
            ),
        )
        .order_by(SyncEvent.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    rows = list(await db.scalars(query))
    if rows:
        # Re-read under the task lock to include events registered by a concurrent confirmation.
        await db.execute(
            select(OcrJob.id)
            .where(OcrJob.id.in_(select(selected.c.job_id)))
            .order_by(OcrJob.id)
            .with_for_update(),
        )
        rows = list(await db.scalars(query))
    if any(event.status in ("PENDING", "RETRYING") for event in rows):
        raise AppError(409, "sync_events_busy", "error.sync_events_busy")
    pairs = {(event.job_id, event.rule_id): event for event in rows}
    summary = {"records": len(rows), "jobs": len({event.job_id for event in rows})}
    if body.preview:
        target_jobs = {}
        for event in rows:
            target_jobs.setdefault(event.target_id, set()).add(event.job_id)
        targets = await db.scalars(select(SyncTarget).where(SyncTarget.id.in_(target_jobs)))
        return {
            **summary,
            "targets": [
                {"id": target.id, "name": target.name, "jobs": len(target_jobs[target.id])}
                for target in sorted(targets, key=lambda target: target.id)
            ],
        }
    purge_ids = []
    for (job_id, rule_id), event in sorted(pairs.items()):
        rule = await get_rule(db, rule_id)
        purge = await enqueue(db, job_id, event.tenant_id, rule, "RECORD_DELETE", "PURGE")
        purge_ids.append(purge.id)
    await record(db, Actor("admin", admin_id).event("sync.events.delete", "sync_events", None))
    await db.commit()
    return {**summary, "purge_event_ids": purge_ids}


async def backfill(db: AsyncSession, id: int, body: SyncBackfillIn, admin_id: int) -> int:
    rule = await get_rule(db, id, lock=True)
    ensure_not_deleting(rule)
    target = await get_target(db, rule.target_id)
    if target.status != "ENABLED":
        raise AppError(409, "sync_target_disabled", "error.sync_target_disabled")
    runtime = await load_runtime(db)
    start, end = backfill_bounds(body.date_from, body.date_to, runtime.backfill_max_days)
    query = (
        select(OcrJob)
        .join(ResultVersion, ResultVersion.id == OcrJob.confirmed_version_id)
        .join(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
        .join(
            DocumentTemplateVersion,
            DocumentTemplateVersion.id == TemplateMapping.template_version_id,
        )
        .where(
            DocumentTemplateVersion.template_id == rule.template_id,
            OcrJob.review_status == "CONFIRMED",
            OcrJob.official_at.between(start, end),
        )
        .order_by(OcrJob.id)
        .limit(runtime.backfill_max_jobs + 1)
        .with_for_update(of=OcrJob)
    )
    if rule.tenant_id is not None:
        query = query.where(OcrJob.tenant_id == rule.tenant_id)
    jobs = list(await db.scalars(query))
    if len(jobs) > runtime.backfill_max_jobs:
        raise AppError(422, "sync_backfill_too_large", "error.sync_backfill_too_large")
    for job in jobs:
        await enqueue(db, job.id, job.tenant_id, rule, "BACKFILL")
    await record(db, Actor("admin", admin_id).event("sync.rule.backfill", "sync_rule", id))
    await db.commit()
    return len(jobs)


async def overview(db: AsyncSession) -> dict:
    runtime = await load_runtime(db)
    counts = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(SyncEvent.status == "FAILED"),
            ).select_from(SyncEvent)
        )
    ).one()
    targets = await db.scalars(select(SyncTarget).order_by(SyncTarget.id))
    return {
        "enabled": runtime.enabled,
        "total_records": counts[0],
        "failed": counts[1],
        "targets": [
            {
                "id": target.id,
                "name": target.name,
                "status": target.status,
                "last_check": target.last_check,
            }
            for target in targets
        ],
    }
