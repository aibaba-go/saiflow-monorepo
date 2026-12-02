from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OcrJob, ResultVersion, SyncEvent, SyncRule, SyncState, TemplateMapping


async def enqueue(
    db: AsyncSession,
    job_id: str,
    tenant_id: int,
    rule: SyncRule,
    trigger: str,
    action: str | None = None,
) -> SyncEvent:
    event = SyncEvent(
        job_id=job_id,
        tenant_id=tenant_id,
        target_id=rule.target_id,
        rule_id=rule.id,
        trigger=trigger,
        action=action,
    )
    db.add(event)
    await db.flush()
    await db.execute(text("SELECT pg_notify('saiflow_sync', '')"))
    return event


async def on_official(db: AsyncSession, job: OcrJob) -> int:
    template_id = await db.scalar(
        select(TemplateMapping.template_id)
        .join(ResultVersion, ResultVersion.mapping_id == TemplateMapping.id)
        .where(ResultVersion.id == job.confirmed_version_id)
    )
    if template_id is None:
        return 0
    rules = list(
        (
            await db.scalars(
                select(SyncRule)
                .where(
                    SyncRule.template_id == template_id,
                    SyncRule.status.in_(("ACTIVE", "PAUSED")),
                    or_(SyncRule.tenant_id.is_(None), SyncRule.tenant_id == job.tenant_id),
                )
                .order_by(SyncRule.id)
            )
        ).all()
    )
    for rule in rules:
        await enqueue(db, job.id, job.tenant_id, rule, "CONFIRM")
    return len(rules)


async def on_results_deleted(db: AsyncSession, job: OcrJob) -> int:
    rules = list(
        (
            await db.scalars(
                select(SyncRule)
                .where(
                    or_(
                        select(SyncState.rule_id)
                        .where(
                            SyncState.rule_id == SyncRule.id,
                            SyncState.job_id == job.id,
                        )
                        .exists(),
                        select(SyncEvent.id)
                        .where(
                            SyncEvent.rule_id == SyncRule.id,
                            SyncEvent.job_id == job.id,
                            SyncEvent.status.in_(("PENDING", "RETRYING", "FAILED")),
                            SyncEvent.write_intents != [],
                        )
                        .exists(),
                    )
                )
                .order_by(SyncRule.id)
            )
        ).all()
    )
    for rule in rules:
        await enqueue(db, job.id, job.tenant_id, rule, "RESULT_DELETED")
    return len(rules)
