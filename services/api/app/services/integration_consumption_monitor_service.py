import asyncio
from collections import defaultdict

import psycopg
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import SQLAlchemyError

from app.clock import utcnow
from app.errors import AppError
from app.integration.consumption_types import ConsumptionScope
from app.integration.consumption_version import decrypt_identity
from app.integration.executor import probe_documents
from app.integration.pools import ReaderPools
from app.integration.query_config import QueryConfig
from app.integration.runtime import load_integration_runtime
from app.models import IntegrationConsumption, SyncRule, SyncTarget
from app.repositories.integration_consumption_repo import find_versions
from app.schemas.integration_consumption import ConsumptionMonitorFilter, ConsumptionMonitorOut
from app.services.integration_consumption_service import filter_conditions


async def _probe(db, settings, records, rt):
    groups = defaultdict(list)
    for record in records:
        groups[(record.app_id, record.tenant_id, record.rule_code)].append(record)
    codes = {key[2] for key in groups}
    rules = {
        rule.rule_code: rule
        for rule in await db.scalars(select(SyncRule).where(SyncRule.rule_code.in_(codes)))
    }
    targets = {
        target.id: target
        for target in await db.scalars(
            select(SyncTarget).where(SyncTarget.id.in_({rule.target_id for rule in rules.values()}))
        )
    }
    prepared = []
    for (app_id, tenant_id, rule_code), group in groups.items():
        rule = rules.get(rule_code)
        if rule is None or not rule.api_published or rule.status == "DELETING":
            raise AppError(503, "integration_unavailable", "error.integration_unavailable")
        target = targets.get(rule.target_id)
        if target is None or target.status != "ENABLED":
            raise AppError(503, "integration_unavailable", "error.integration_unavailable")
        cfg = QueryConfig.model_validate(rule.query_config)
        scope = ConsumptionScope(app_id, tenant_id, rule.id, rule_code)
        identities = [
            decrypt_identity(
                settings,
                record.identity_cipher,
                record.id,
                scope,
                record.document_id,
                record.version,
            )
            for record in group
        ]
        prepared.append((scope, target, cfg, identities))
    pools, semaphore = ReaderPools(), asyncio.Semaphore(2)
    results = {}

    async def check(scope, target, cfg, identities):
        async with semaphore:
            async with pools.connection(settings, target, rt) as conn:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    candidates = []
                    for start in range(0, len(identities), 100):
                        candidates.extend(
                            await probe_documents(
                                conn,
                                target.schema,
                                cfg,
                                scope.tenant_id,
                                identities[start : start + 100],
                                rt,
                                settings,
                                target.id,
                            )
                        )
                    results[(scope.app_id, scope.tenant_id, scope.rule_code)] = candidates

    try:
        async with asyncio.TaskGroup() as tasks:
            for arguments in prepared:
                tasks.create_task(check(*arguments))
    except ExceptionGroup as exc:
        raise AppError(503, "integration_unavailable", "error.integration_unavailable") from exc
    finally:
        await pools.close_all()
    return results


async def check_current_version(db, settings, record):
    try:
        rt = await load_integration_runtime(db)
        async with asyncio.timeout(rt.query_timeout_seconds):
            results = await _probe(db, settings, [record], rt)
        candidates = results[(record.app_id, record.tenant_id, record.rule_code)]
        return any(
            (candidate.document_id, candidate.version) == (record.document_id, record.version)
            for candidate in candidates
        ), utcnow()
    except (AppError, TimeoutError, ValidationError, SQLAlchemyError, psycopg.Error):
        return None, None


async def monitor_consumptions(
    db, settings, filters: ConsumptionMonitorFilter
) -> ConsumptionMonitorOut:
    conditions = filter_conditions(filters)
    by_status = {
        state: 0 for state in ("PENDING", "RETRY_PENDING", "SUCCEEDED", "EXHAUSTED", "DELETED")
    }
    for state, count in (
        await db.execute(
            select(IntegrationConsumption.status, func.count())
            .where(*conditions)
            .group_by(IntegrationConsumption.status)
        )
    ).all():
        by_status[state] = count
    current_count, checked_at = None, None
    try:
        rt = await load_integration_runtime(db)
        async with asyncio.timeout(rt.query_timeout_seconds):
            keys = (
                IntegrationConsumption.app_id,
                IntegrationConsumption.tenant_id,
                IntegrationConsumption.rule_code,
                IntegrationConsumption.document_id,
            )
            records = list(
                await db.scalars(
                    select(IntegrationConsumption)
                    .where(
                        *conditions,
                        IntegrationConsumption.status == "RETRY_PENDING",
                        IntegrationConsumption.retry_count < IntegrationConsumption.retry_limit,
                    )
                    .ext(distinct_on(*keys))
                    .order_by(
                        *keys,
                        IntegrationConsumption.first_issued_at.desc(),
                        IntegrationConsumption.id,
                    )
                    .limit(5001)
                )
            )
            if len(records) > 5000:
                raise AppError(413, "integration_scan_limit", "error.integration_scan_limit")
            results = await _probe(db, settings, records, rt)
            count = 0
            for (app_id, tenant_id, rule_code), candidates in results.items():
                scope = ConsumptionScope(app_id, tenant_id, None, rule_code)
                for start in range(0, len(candidates), 100):
                    versions = await find_versions(
                        db,
                        scope,
                        [
                            (candidate.document_id, candidate.version)
                            for candidate in candidates[start : start + 100]
                        ],
                    )
                    for record in versions.values():
                        in_window = (
                            filters.from_ is None or record.first_issued_at >= filters.from_
                        ) and (filters.to is None or record.first_issued_at < filters.to)
                        count += int(
                            in_window
                            and record.status == "RETRY_PENDING"
                            and record.retry_count < record.retry_limit
                        )
            current_count, checked_at = count, utcnow()
    except (AppError, TimeoutError, ValidationError, SQLAlchemyError, psycopg.Error):
        pass
    return ConsumptionMonitorOut(
        observed_total=sum(by_status.values()),
        by_status=by_status,
        observed_retry_count=by_status["RETRY_PENDING"],
        exhausted_count=by_status["EXHAUSTED"],
        current_retry_count=current_count,
        verification="complete" if current_count is not None else "unavailable",
        checked_at=checked_at,
    )
