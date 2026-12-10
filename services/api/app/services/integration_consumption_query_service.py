from contextlib import aclosing
from uuid import uuid4

from psycopg import AsyncConnection
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clock import utcnow
from app.config import Settings
from app.errors import AppError
from app.integration.consumption_types import (
    ConsumptionPage,
    ConsumptionScope,
    ConsumptionSnapshot,
    QueryKind,
)
from app.integration.consumption_version import encrypt_identity
from app.integration.encode import dumps
from app.integration.executor import read_documents, scan_documents
from app.integration.query_config import QueryConfig
from app.integration.request import ParsedQuery
from app.integration.runtime import IntegrationRuntime
from app.models import IntegrationApp, IntegrationConsumptionAttempt, SyncTarget
from app.repositories.integration_consumption_repo import (
    append_change,
    find_versions,
    insert_record,
)
from app.schemas.integration_consumption import ProcessingMetadata


def eligible(record, kind: QueryKind) -> bool:
    if kind == "ordinary":
        return record is None or record.status == "PENDING"
    return (
        record is not None
        and record.status == "RETRY_PENDING"
        and record.retry_count < record.retry_limit
    )


async def _selected_page(session_factory, conn, settings, target, cfg, scope, q, rt, kind):
    selected = []
    skipped = 0
    async with session_factory() as view:
        await view.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        await view.execute(text("SET TRANSACTION READ ONLY"))
        async with aclosing(
            scan_documents(conn, target.schema, cfg, q, rt, settings, target.id)
        ) as candidates:
            complete = False
            while not complete:
                batch = []
                for _ in range(100):
                    try:
                        batch.append(await anext(candidates))
                    except StopAsyncIteration:
                        complete = True
                        break
                states = await find_versions(
                    view, scope, [(c.document_id, c.version) for c in batch]
                )
                for candidate in batch:
                    if not eligible(states.get((candidate.document_id, candidate.version)), kind):
                        continue
                    if skipped < (q.page - 1) * q.page_size:
                        skipped += 1
                        continue
                    selected.append(candidate)
                    if len(selected) == q.page_size + 1:
                        return selected
    return selected


async def _issue(db, settings, scope, candidate, kind, retry_limit):
    record_id = uuid4()
    cipher = encrypt_identity(
        settings, candidate.identity, record_id, scope, candidate.document_id, candidate.version
    )
    record = await insert_record(
        db, record_id, scope, candidate.document_id, candidate.version, cipher, retry_limit
    )
    if not eligible(record, kind):
        raise AppError(409, "integration_state_conflict", "error.integration_state_conflict")
    number = 0 if kind == "ordinary" else record.retry_count + 1
    attempt = await db.scalar(
        select(IntegrationConsumptionAttempt)
        .where(
            IntegrationConsumptionAttempt.record_id == record.id,
            IntegrationConsumptionAttempt.number == number,
        )
        .with_for_update()
    )
    if attempt is None:
        before = (
            ConsumptionSnapshot(record.status, record.retry_count, record.note_code)
            if record.id != record_id
            else None
        )
        attempt = IntegrationConsumptionAttempt(id=uuid4(), record_id=record.id, number=number)
        db.add(attempt)
        if before is not None:
            record.revision += 1
        record.updated_at = utcnow()
        await db.flush()
        await append_change(
            db, record, "application", str(scope.app_id), "ISSUED", before, attempt.id
        )
    elif attempt.outcome is not None:
        raise AppError(409, "integration_state_conflict", "error.integration_state_conflict")
    record.last_issued_at = utcnow()
    return ProcessingMetadata(
        recordId=record.id,
        documentId=record.document_id,
        version=record.version,
        attemptId=attempt.id,
        attemptNumber=attempt.number,
        retryCount=record.retry_count,
        retryLimit=record.retry_limit,
    )


async def query_consumptions(
    session_factory: async_sessionmaker[AsyncSession],
    conn: AsyncConnection,
    settings: Settings,
    target: SyncTarget,
    cfg: QueryConfig,
    scope: ConsumptionScope,
    q: ParsedQuery,
    rt: IntegrationRuntime,
    kind: QueryKind,
    retry_limit: int,
    request_id: str,
) -> ConsumptionPage:
    async with conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        selected = await _selected_page(
            session_factory, conn, settings, target, cfg, scope, q, rt, kind
        )
        actual = selected[: q.page_size]
        items = await read_documents(
            conn, target.schema, cfg, q.tenant_id, [c.identity for c in actual], rt
        )
    async with session_factory() as db, db.begin():
        await db.execute(text("SET LOCAL lock_timeout = '2000ms'"))
        retry_limit = await db.scalar(
            select(IntegrationApp.retry_limit).where(IntegrationApp.id == scope.app_id)
        )
        metadata = {}
        for candidate in sorted(actual, key=lambda c: (c.document_id, c.version)):
            metadata[candidate.document_id, candidate.version] = await _issue(
                db, settings, scope, candidate, kind, retry_limit
            )
        processing = [metadata[c.document_id, c.version] for c in actual]
        has_more = len(selected) > q.page_size
        payload = dumps(
            {
                "requestId": request_id,
                "ruleCode": q.rule_code,
                "page": q.page,
                "pageSize": q.page_size,
                "hasMore": has_more,
                "items": items,
                "processing": [p.model_dump(mode="json") for p in processing],
            }
        )
        if len(payload) > rt.max_response_bytes:
            raise AppError(413, "integration_too_large", "error.integration_too_large")
    return ConsumptionPage(items, processing, has_more, payload)
