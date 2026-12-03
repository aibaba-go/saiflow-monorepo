from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    OcrJob,
    ResultVersion,
    SyncEvent,
    SyncRule,
    SyncRuleVersion,
    SyncState,
    TemplateMapping,
)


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
                .with_for_update(read=True, key_share=True)
                .execution_options(populate_existing=True)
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
                    SyncRule.status != "DELETING",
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
                    ),
                )
                .order_by(SyncRule.id)
            )
        ).all()
    )
    for rule in rules:
        await enqueue(db, job.id, job.tenant_id, rule, "RESULT_DELETED")
    return len(rules)


async def finish_rule_delete(
    db: AsyncSession, rule_id: int, *, skip_locked: bool = False
) -> bool | None:
    # None preserves the PURGE event for retry when a concurrent transaction holds the rule.
    locked = await db.scalar(
        select(SyncRule.id).where(SyncRule.id == rule_id).with_for_update(skip_locked=skip_locked)
    )
    if locked is None:
        return None
    for model in (SyncEvent, SyncState):
        if await db.scalar(select(model.rule_id).where(model.rule_id == rule_id).limit(1)):
            return False
    await db.execute(delete(SyncRuleVersion).where(SyncRuleVersion.rule_id == rule_id))
    await db.execute(delete(SyncRule).where(SyncRule.id == rule_id))
    return True
