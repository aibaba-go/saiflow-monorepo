from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.errors import AppError
from app.integration.consumption_types import ConsumptionScope, ConsumptionSnapshot
from app.models import (
    IntegrationApp,
    IntegrationConsumption,
    IntegrationConsumptionAttempt,
    IntegrationConsumptionChange,
    Organization,
    SyncRule,
    Tenant,
    User,
)
from app.repositories.integration_consumption_repo import append_change, change_digest, get_record
from app.schemas.integration_consumption import (
    ConfirmIn,
    ConsumptionChainCheck,
    ConsumptionChangeOut,
    ConsumptionDetailOut,
    ConsumptionFailIn,
    ConsumptionFilter,
    ConsumptionRecordOut,
    ConsumptionRecordsOut,
    ConsumptionUpdateIn,
    FailIn,
    ResultOut,
)
from app.services.audit_service import record as audit_record
from app.services.organization_service import Actor


def conflict() -> AppError:
    return AppError(409, "integration_state_conflict", "error.integration_state_conflict")


def forbidden() -> AppError:
    return AppError(403, "integration_forbidden", "error.integration_forbidden")


def accept_result(record, attempt, outcome, error_code):
    before = ConsumptionSnapshot(record.status, record.retry_count, record.note_code)
    now = utcnow()
    attempt.outcome, attempt.reported_at = outcome, now
    attempt.error_code = error_code if outcome == "FAILURE" else None
    if attempt.number > 0:
        record.retry_count += 1
    if outcome == "SUCCESS":
        record.status, record.error_code = "SUCCEEDED", None
    else:
        record.status = "RETRY_PENDING" if record.retry_count < record.retry_limit else "EXHAUSTED"
        record.error_code = error_code
    record.last_reported_at, record.updated_at = now, now
    record.revision += 1
    return before


async def report_result(
    db: AsyncSession,
    scope: ConsumptionScope,
    body: ConfirmIn | FailIn,
    outcome: Literal["SUCCESS", "FAILURE"],
    request_id: str,
) -> ResultOut:
    await db.execute(text("SET LOCAL lock_timeout = '2000ms'"))
    record = await get_record(db, body.recordId, lock=True)
    if record is None or (record.app_id, record.tenant_id, record.rule_code, record.version) != (
        scope.app_id,
        scope.tenant_id,
        scope.rule_code,
        body.version,
    ):
        raise forbidden()
    attempt = await db.scalar(
        select(IntegrationConsumptionAttempt)
        .where(
            IntegrationConsumptionAttempt.id == body.attemptId,
            IntegrationConsumptionAttempt.record_id == record.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if attempt is None:
        raise forbidden()
    if record.status == "DELETED":
        raise conflict()
    duplicate = attempt.outcome == outcome
    if attempt.outcome is not None:
        if not duplicate:
            raise conflict()
    else:
        if record.status not in {"PENDING", "RETRY_PENDING"} or attempt.number != (
            0 if record.status == "PENDING" else record.retry_count + 1
        ):
            raise conflict()
        error_code = body.errorCode if isinstance(body, FailIn) else None
        before = accept_result(record, attempt, outcome, error_code)
        await db.flush()
        await append_change(
            db,
            record,
            "application",
            str(scope.app_id),
            "RESULT_SUCCESS" if outcome == "SUCCESS" else "RESULT_FAILURE",
            before,
            attempt.id,
        )
    result = ResultOut(
        requestId=request_id,
        recordId=record.id,
        version=record.version,
        status=record.status,
        retryCount=record.retry_count,
        retryLimit=record.retry_limit,
        duplicate=duplicate,
    )
    await db.commit()
    return result


def record_statement():
    return (
        select(
            IntegrationConsumption,
            IntegrationApp.name,
            func.coalesce(Organization.name, User.display_name),
            SyncRule.name,
        )
        .join(IntegrationApp, IntegrationApp.id == IntegrationConsumption.app_id)
        .join(Tenant, Tenant.id == IntegrationConsumption.tenant_id)
        .outerjoin(Organization, Organization.tenant_id == Tenant.id)
        .outerjoin(User, User.id == Tenant.owner_user_id)
        .outerjoin(SyncRule, SyncRule.id == IntegrationConsumption.rule_id)
    )


def record_out(row) -> ConsumptionRecordOut:
    record, app_name, tenant_name, rule_name = row
    fields = {
        name: getattr(record, name)
        for name in ConsumptionRecordOut.model_fields
        if name not in {"app_name", "tenant_id", "tenant_name", "rule_name"}
    }
    return ConsumptionRecordOut(
        **fields,
        app_name=app_name,
        tenant_id=str(record.tenant_id),
        tenant_name=tenant_name,
        rule_name=rule_name,
    )


def filter_conditions(filters):
    conditions = []
    for name in ("app_id", "tenant_id", "rule_code", "document_id", "version", "status"):
        value = getattr(filters, name, None)
        if value is not None:
            conditions.append(
                getattr(IntegrationConsumption, name)
                == (int(value) if name == "tenant_id" else value)
            )
    start = getattr(filters, "first_issued_from", getattr(filters, "from_", None))
    end = getattr(filters, "first_issued_to", getattr(filters, "to", None))
    if start is not None:
        conditions.append(IntegrationConsumption.first_issued_at >= start)
    if end is not None:
        conditions.append(IntegrationConsumption.first_issued_at < end)
    return conditions


async def list_records(db: AsyncSession, filters: ConsumptionFilter) -> ConsumptionRecordsOut:
    conditions = filter_conditions(filters)
    total = await db.scalar(
        select(func.count()).select_from(IntegrationConsumption).where(*conditions)
    )
    rows = (
        await db.execute(
            record_statement()
            .where(*conditions)
            .order_by(IntegrationConsumption.updated_at.desc(), IntegrationConsumption.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    ).all()
    return ConsumptionRecordsOut(
        items=[record_out(row) for row in rows],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
    )


async def get_record_out(db, record_id):
    row = (
        await db.execute(record_statement().where(IntegrationConsumption.id == record_id))
    ).one_or_none()
    if row is None:
        raise AppError(404, "not_found", "error.not_found")
    return record_out(row)


async def _admin_record(db, record_id):
    await db.execute(text("SET LOCAL lock_timeout = '2000ms'"))
    record = await get_record(db, record_id, lock=True)
    if record is None:
        raise AppError(404, "not_found", "error.not_found")
    return record


async def _save_admin(db, record, admin_id, action, before, attempt_id=None):
    await db.flush()
    await append_change(db, record, "admin", str(admin_id), action, before, attempt_id)
    await audit_record(
        db,
        Actor("admin", admin_id).event(
            "integration.consumption."
            + {"ADMIN_UPDATE": "update", "ADMIN_FAIL": "fail", "DELETED": "delete"}[action],
            "integration_consumption",
            record.id,
        ),
    )
    result = await get_record_out(db, record.id)
    await db.commit()
    return result


async def update_record(
    db: AsyncSession, record_id: UUID, body: ConsumptionUpdateIn, admin_id: int
) -> ConsumptionRecordOut:
    record = await _admin_record(db, record_id)
    if record.status == "DELETED" or record.revision != body.revision:
        raise conflict()
    if body.status is not None and body.status != record.status and body.status != "SUCCEEDED":
        raise conflict()
    before = ConsumptionSnapshot(record.status, record.retry_count, record.note_code)
    status, note = body.status or record.status, body.note_code or record.note_code
    if (status, note) == (record.status, record.note_code):
        result = await get_record_out(db, record.id)
        await db.commit()
        return result
    record.status, record.note_code = status, note
    if status == "SUCCEEDED":
        record.error_code = None
    record.revision += 1
    record.updated_at = utcnow()
    return await _save_admin(db, record, admin_id, "ADMIN_UPDATE", before)


async def delete_record(
    db: AsyncSession, record_id: UUID, revision: int, admin_id: int
) -> ConsumptionRecordOut:
    record = await _admin_record(db, record_id)
    if record.status == "DELETED":
        result = await get_record_out(db, record.id)
        await db.commit()
        return result
    if record.revision != revision:
        raise conflict()
    before = ConsumptionSnapshot(record.status, record.retry_count, record.note_code)
    record.status, record.updated_at = "DELETED", utcnow()
    record.revision += 1
    return await _save_admin(db, record, admin_id, "DELETED", before)


async def admin_fail_record(
    db: AsyncSession, record_id: UUID, body: ConsumptionFailIn, admin_id: int
) -> ConsumptionRecordOut:
    record = await _admin_record(db, record_id)
    if record.revision != body.revision or record.status not in {"PENDING", "RETRY_PENDING"}:
        raise conflict()
    number = 0 if record.status == "PENDING" else record.retry_count + 1
    if number > record.retry_limit:
        raise conflict()
    attempt = await db.scalar(
        select(IntegrationConsumptionAttempt)
        .where(
            IntegrationConsumptionAttempt.record_id == record.id,
            IntegrationConsumptionAttempt.number == number,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if attempt is None:
        before = ConsumptionSnapshot(record.status, record.retry_count, record.note_code)
        attempt = IntegrationConsumptionAttempt(id=uuid4(), record_id=record.id, number=number)
        db.add(attempt)
        record.revision += 1
        await db.flush()
        await append_change(db, record, "admin", str(admin_id), "ISSUED", before, attempt.id)
    if attempt.outcome is not None:
        raise conflict()
    before = accept_result(record, attempt, "FAILURE", body.error_code)
    return await _save_admin(db, record, admin_id, "ADMIN_FAIL", before, attempt.id)


async def get_detail(
    db: AsyncSession, settings, record_id: UUID, change_page: int
) -> ConsumptionDetailOut:
    from app.services.integration_consumption_monitor_service import check_current_version

    out = await get_record_out(db, record_id)
    record = await get_record(db, record_id)
    base = select(IntegrationConsumptionChange).where(
        IntegrationConsumptionChange.record_id == record_id
    )
    total = await db.scalar(
        select(func.count())
        .select_from(IntegrationConsumptionChange)
        .where(IntegrationConsumptionChange.record_id == record_id)
    )
    changes = list(
        await db.scalars(
            base.order_by(IntegrationConsumptionChange.id.desc())
            .offset((change_page - 1) * 50)
            .limit(50)
        )
    )
    valid = all(change_digest(item) == item.hash for item in changes)
    if changes:
        older = await db.scalar(
            base.where(IntegrationConsumptionChange.id < changes[-1].id)
            .order_by(IntegrationConsumptionChange.id.desc())
            .limit(1)
        )
        newer = await db.scalar(
            base.where(IntegrationConsumptionChange.id > changes[0].id)
            .order_by(IntegrationConsumptionChange.id)
            .limit(1)
        )
        valid = valid and changes[-1].prev_hash == (older.hash if older else bytes(32))
        valid = valid and all(
            new.prev_hash == old.hash for new, old in zip(changes, changes[1:], strict=False)
        )
        valid = valid and (newer is None or newer.prev_hash == changes[0].hash)
    current, checked_at = await check_current_version(db, settings, record)
    return ConsumptionDetailOut(
        record=out,
        changes=[ConsumptionChangeOut.model_validate(item) for item in changes],
        change_total=total,
        change_page=change_page,
        current_version=current,
        checked_at=checked_at,
        chain_check=ConsumptionChainCheck(valid=valid),
    )
