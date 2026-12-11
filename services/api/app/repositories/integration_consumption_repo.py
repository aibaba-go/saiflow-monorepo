import hashlib
import json
from datetime import UTC
from typing import Literal
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.integration.consumption_types import ConsumptionScope, ConsumptionSnapshot
from app.models import IntegrationConsumption, IntegrationConsumptionChange


async def get_record(
    db: AsyncSession, record_id: UUID, *, lock: bool = False
) -> IntegrationConsumption | None:
    statement = select(IntegrationConsumption).where(IntegrationConsumption.id == record_id)
    if lock:
        statement = statement.with_for_update()
    return await db.scalar(statement.execution_options(populate_existing=True))


async def find_versions(
    db: AsyncSession, scope: ConsumptionScope, keys: list[tuple[str, str]]
) -> dict[tuple[str, str], IntegrationConsumption]:
    if not keys:
        return {}
    rows = await db.scalars(
        select(IntegrationConsumption).where(
            IntegrationConsumption.app_id == scope.app_id,
            IntegrationConsumption.tenant_id == scope.tenant_id,
            IntegrationConsumption.rule_code == scope.rule_code,
            tuple_(IntegrationConsumption.document_id, IntegrationConsumption.version).in_(keys),
        )
    )
    return {(row.document_id, row.version): row for row in rows}


async def insert_record(
    db: AsyncSession,
    record_id: UUID,
    scope: ConsumptionScope,
    document_id: str,
    version: str,
    identity_cipher: str,
    retry_limit: int,
) -> IntegrationConsumption:
    await db.execute(
        insert(IntegrationConsumption)
        .values(
            id=record_id,
            app_id=scope.app_id,
            tenant_id=scope.tenant_id,
            rule_id=scope.rule_id,
            rule_code=scope.rule_code,
            document_id=document_id,
            version=version,
            identity_cipher=identity_cipher,
            retry_limit=retry_limit,
        )
        .on_conflict_do_nothing(constraint="integration_consumptions_version")
    )
    return (
        await db.scalars(
            select(IntegrationConsumption)
            .where(
                IntegrationConsumption.app_id == scope.app_id,
                IntegrationConsumption.tenant_id == scope.tenant_id,
                IntegrationConsumption.rule_code == scope.rule_code,
                IntegrationConsumption.document_id == document_id,
                IntegrationConsumption.version == version,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()


def change_digest(change: IntegrationConsumptionChange) -> bytes:
    payload = {
        "record_id": str(change.record_id),
        "occurred_at": change.occurred_at.astimezone(UTC).isoformat(),
        "actor_type": change.actor_type,
        "actor_id": change.actor_id,
        "action": change.action,
        "before_status": change.before_status,
        "after_status": change.after_status,
        "before_retry_count": change.before_retry_count,
        "after_retry_count": change.after_retry_count,
        "before_note_code": change.before_note_code,
        "after_note_code": change.after_note_code,
        "record_revision": change.record_revision,
        "attempt_id": str(change.attempt_id) if change.attempt_id else None,
        "error_code": change.error_code,
    }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(change.prev_hash + data).digest()


async def append_change(
    db: AsyncSession,
    record: IntegrationConsumption,
    actor_type: Literal["application", "admin", "system"],
    actor_id: str | None,
    action: str,
    before: ConsumptionSnapshot | None,
    attempt_id: UUID | None,
) -> IntegrationConsumptionChange:
    await db.execute(
        select(IntegrationConsumption.id)
        .where(IntegrationConsumption.id == record.id)
        .with_for_update()
    )
    previous = await db.scalar(
        select(IntegrationConsumptionChange.hash)
        .where(
            IntegrationConsumptionChange.record_id == record.id,
        )
        .order_by(IntegrationConsumptionChange.id.desc())
        .limit(1)
    )
    change = IntegrationConsumptionChange(
        record_id=record.id,
        occurred_at=utcnow(),
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        before_status=before.status if before else None,
        after_status=record.status,
        before_retry_count=before.retry_count if before else None,
        after_retry_count=record.retry_count,
        before_note_code=before.note_code if before else None,
        after_note_code=record.note_code,
        record_revision=record.revision,
        attempt_id=attempt_id,
        error_code=record.error_code,
        prev_hash=previous or bytes(32),
    )
    change.hash = change_digest(change)
    db.add(change)
    await db.flush()
    return change
