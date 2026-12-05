from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import (
    AdminContext,
    PathId,
    get_admin,
    get_db,
    get_settings,
    require_csrf_header,
)
from app.errors import AppError
from app.models import SyncRule, SyncTarget
from app.schemas.sync import (
    DryRunOut,
    SyncBackfillIn,
    SyncBackfillOut,
    SyncCheckOut,
    SyncDryRunIn,
    SyncEventDeleteIn,
    SyncEventDeleteOut,
    SyncEventDeletePreviewOut,
    SyncEventRetryIn,
    SyncEventRetryOut,
    SyncEventsOut,
    SyncOverviewOut,
    SyncPresetIn,
    SyncPresetOut,
    SyncPreviewIn,
    SyncPreviewOut,
    SyncQueryConfigIn,
    SyncQueryConfigOut,
    SyncRuleCopyIn,
    SyncRuleDeleteOut,
    SyncRuleIn,
    SyncRuleOut,
    SyncRulePublishIn,
    SyncRulesOut,
    SyncRuleStatusIn,
    SyncRuleUpdateIn,
    SyncRuleVersionsOut,
    SyncSampleJobsOut,
    SyncSampleOut,
    SyncSourcesOut,
    SyncSqlExampleIn,
    SyncSqlExampleOut,
    SyncSqlSuggestionOut,
    SyncTablesOut,
    SyncTargetDefaultsOut,
    SyncTargetIn,
    SyncTargetOut,
    SyncTargetsOut,
    SyncTargetStatusIn,
    SyncValidateIn,
    TableInfoOut,
    ValidationOut,
)
from app.services import sync_event_service as events
from app.services import sync_rule_service as rules
from app.services import sync_target_service as targets
from app.sync.connection import TargetDraft
from app.sync.runtime import RuntimeSettings, load_runtime, save_runtime

router = APIRouter(
    prefix="/api/v1/admin/sync",
    tags=["admin"],
    dependencies=[Depends(require_csrf_header)],
)
Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[AdminContext, Depends(get_admin)]
Config = Annotated[Settings, Depends(get_settings)]


def _draft(body: SyncTargetIn, target_id: int | None) -> TargetDraft:
    data = body.model_dump(by_alias=True, exclude={"id", "revision"})
    data["password"] = body.password or ""
    return TargetDraft(**data, id=target_id)


async def _target_out(db: AsyncSession, target: SyncTarget) -> dict:
    count = await db.scalar(
        select(func.count())
        .select_from(SyncRule)
        .where(
            SyncRule.target_id == target.id,
        )
    )
    return {**targets.target_out(target), "rule_count": count}


@router.get("/targets", operation_id="adminSyncListTargets", response_model=SyncTargetsOut)
async def list_targets(admin: Admin, db: Db):
    items = await targets.list_targets(db)
    counts = dict(
        (
            await db.execute(
                select(SyncRule.target_id, func.count()).group_by(SyncRule.target_id),
            )
        ).all()
    )
    return {
        "items": [
            {**targets.target_out(target), "rule_count": counts.get(target.id, 0)}
            for target in items
        ]
    }


@router.get(
    "/targets/defaults",
    operation_id="adminSyncGetTargetDefaults",
    response_model=SyncTargetDefaultsOut,
)
async def target_defaults(admin: Admin, settings: Config):
    return targets.defaults(settings)


@router.post("/targets/test", operation_id="adminSyncTestTarget", response_model=SyncCheckOut)
async def test_target(body: SyncTargetIn, admin: Admin, db: Db, settings: Config):
    report = await targets.test_target(
        db,
        settings,
        _draft(body, body.id),
        admin_id=admin.account.id,
    )
    if not report.ok:
        raise AppError(
            422,
            "sync_target_check_failed",
            "error.sync_target_check_failed",
            details=asdict(report),
        )
    return asdict(report)


@router.post(
    "/targets",
    operation_id="adminSyncCreateTarget",
    response_model=SyncTargetOut,
    status_code=201,
)
async def create_target(body: SyncTargetIn, admin: Admin, db: Db, settings: Config):
    target = await targets.save_target(db, settings, _draft(body, None), None, admin.account.id)
    return await _target_out(db, target)


@router.get("/targets/{id}", operation_id="adminSyncGetTarget", response_model=SyncTargetOut)
async def get_target(id: PathId, admin: Admin, db: Db):
    return await _target_out(db, await targets.get_target(db, id))


@router.put("/targets/{id}", operation_id="adminSyncUpdateTarget", response_model=SyncTargetOut)
async def update_target(id: PathId, body: SyncTargetIn, admin: Admin, db: Db, settings: Config):
    target = await targets.save_target(
        db,
        settings,
        _draft(body, id),
        body.revision,
        admin.account.id,
    )
    return await _target_out(db, target)


@router.post(
    "/targets/{id}/status",
    operation_id="adminSyncSetTargetStatus",
    response_model=SyncTargetOut,
)
async def set_target_status(id: PathId, body: SyncTargetStatusIn, admin: Admin, db: Db):
    target = await targets.set_status(db, id, body.status, body.revision, admin.account.id)
    return await _target_out(db, target)


@router.delete("/targets/{id}", operation_id="adminSyncDeleteTarget", status_code=204)
async def delete_target(id: PathId, admin: Admin, db: Db):
    await targets.delete_target(db, id, admin.account.id)
    return Response(status_code=204)


@router.get(
    "/settings/runtime",
    operation_id="adminSyncGetRuntime",
    response_model=RuntimeSettings,
)
async def get_runtime(admin: Admin, db: Db):
    return await load_runtime(db)


@router.put(
    "/settings/runtime",
    operation_id="adminSyncSaveRuntime",
    response_model=RuntimeSettings,
)
async def put_runtime(body: RuntimeSettings, admin: Admin, db: Db):
    return await save_runtime(db, body, admin.account.id)


@router.get(
    "/targets/{id}/tables",
    operation_id="adminSyncListTargetTables",
    response_model=SyncTablesOut,
)
async def list_target_tables(id: PathId, admin: Admin, db: Db, settings: Config):
    target = await targets.get_target(db, id)
    tables = await rules.target_tables(db, settings, target)
    return {
        "items": [
            {"name": table.name, "column_count": len(table.columns)} for table in tables.values()
        ]
    }


@router.get(
    "/targets/{id}/tables/{name}",
    operation_id="adminSyncGetTargetTable",
    response_model=TableInfoOut,
)
async def get_target_table(id: PathId, name: str, admin: Admin, db: Db, settings: Config):
    target = await targets.get_target(db, id)
    tables = await rules.target_tables(db, settings, target)
    if name not in tables:
        raise AppError(404, "not_found", "error.not_found")
    return rules.table_out(tables[name])


@router.get(
    "/templates/{id}/sources",
    operation_id="adminSyncGetSources",
    response_model=SyncSourcesOut,
)
async def get_sources(id: PathId, admin: Admin, db: Db):
    return await rules.sources(db, id)


@router.get(
    "/templates/{id}/sample-jobs",
    operation_id="adminSyncListSampleJobs",
    response_model=SyncSampleJobsOut,
)
async def list_sample_jobs(id: PathId, admin: Admin, db: Db):
    return {"items": await rules.sample_jobs(db, id)}


@router.get(
    "/templates/{id}/sample-jobs/{job_id}",
    operation_id="adminSyncGetSampleJob",
    response_model=SyncSampleOut,
)
async def get_sample_job(id: PathId, job_id: str, admin: Admin, db: Db):
    return await rules.sample_values(db, id, job_id)


@router.get(
    "/templates/{id}/ddl-suggestion",
    operation_id="adminSyncSuggestDdl",
    response_model=SyncSqlSuggestionOut,
)
async def suggest_ddl(id: PathId, admin: Admin, db: Db):
    return {"sql": await rules.suggest_ddl(db, id)}


@router.post(
    "/rules/presets",
    operation_id="adminSyncPreset",
    response_model=SyncPresetOut,
)
async def make_preset(body: SyncPresetIn, admin: Admin, db: Db, settings: Config):
    return {"config": await rules.make_preset(db, settings, body)}


@router.post(
    "/rules/sql-example",
    operation_id="adminSyncSqlExample",
    response_model=SyncSqlExampleOut,
)
async def make_sql_example(body: SyncSqlExampleIn, admin: Admin, db: Db, settings: Config):
    write, delete = await rules.make_sql_example(db, settings, body)
    return {"write": write, "delete": delete}


@router.post(
    "/rules/validate",
    operation_id="adminSyncValidateRule",
    response_model=ValidationOut,
)
async def validate_rule(body: SyncValidateIn, admin: Admin, db: Db, settings: Config):
    return asdict(
        await rules.validation(
            db,
            settings,
            body.target_id,
            body.template_id,
            body.config,
        )
    )


@router.post(
    "/rules/preview",
    operation_id="adminSyncPreviewRule",
    response_model=SyncPreviewOut,
)
async def preview_rule(body: SyncPreviewIn, admin: Admin, db: Db):
    return await rules.preview(db, body)


@router.get("/rules", operation_id="adminSyncListRules", response_model=SyncRulesOut)
async def list_rules(
    admin: Admin,
    db: Db,
    target_id: PathId | None = None,
    template_id: PathId | None = None,
    status: Literal["ACTIVE", "PAUSED", "DISABLED", "DELETING"] | None = None,
    api_status: Literal["PUBLISHED", "UNPUBLISHED"] | None = None,
):
    return {
        "items": await rules.list_rules(
            db,
            target_id=target_id,
            template_id=template_id,
            status=status,
            api_status=api_status,
        )
    }


@router.post(
    "/rules",
    operation_id="adminSyncCreateRule",
    response_model=SyncRuleOut,
    status_code=201,
)
async def create_rule(body: SyncRuleIn, admin: Admin, db: Db, settings: Config):
    return await rules.rule_out(db, await rules.create_rule(db, settings, body, admin.account.id))


@router.post(
    "/rules/dry-run",
    operation_id="adminSyncDryRunRule",
    response_model=DryRunOut,
)
async def dry_run_rule(body: SyncDryRunIn, admin: Admin, db: Db, settings: Config):
    return await rules.dry_run(db, settings, body)


@router.post(
    "/rules/{id}/publish",
    operation_id="adminSyncPublishRule",
    response_model=SyncRuleOut,
)
async def publish_rule(id: PathId, body: SyncRulePublishIn, admin: Admin, db: Db, settings: Config):
    rule = await rules.set_publish(
        db, settings, id, body.published, body.revision, admin.account.id
    )
    return await rules.rule_out(db, rule)


@router.get(
    "/rules/{id}/query-config",
    operation_id="adminSyncGetQueryConfig",
    response_model=SyncQueryConfigOut,
)
async def get_query_config(id: PathId, admin: Admin, db: Db, settings: Config):
    return await rules.query_config_out(db, settings, await rules.get_rule(db, id))


@router.put(
    "/rules/{id}/query-config",
    operation_id="adminSyncSaveQueryConfig",
    response_model=SyncQueryConfigOut,
)
async def save_query_config(
    id: PathId, body: SyncQueryConfigIn, admin: Admin, db: Db, settings: Config
):
    return await rules.save_query_config(db, settings, id, body, admin.account.id)


@router.get("/rules/{id}", operation_id="adminSyncGetRule", response_model=SyncRuleOut)
async def get_rule(id: PathId, admin: Admin, db: Db):
    return await rules.rule_out(db, await rules.get_rule(db, id))


@router.put("/rules/{id}", operation_id="adminSyncUpdateRule", response_model=SyncRuleOut)
async def update_rule(id: PathId, body: SyncRuleUpdateIn, admin: Admin, db: Db, settings: Config):
    return await rules.rule_out(
        db,
        await rules.update_rule(
            db,
            settings,
            id,
            body,
            admin.account.id,
        ),
    )


@router.delete("/rules/{id}", operation_id="adminSyncDeleteRule", response_model=SyncRuleDeleteOut)
async def delete_rule(
    id: PathId,
    revision: Annotated[int, Query(ge=1, le=2**31 - 1)],
    admin: Admin,
    db: Db,
):
    return await rules.delete_rule(db, id, revision, admin.account.id)


@router.post(
    "/rules/{id}/copy",
    operation_id="adminSyncCopyRule",
    response_model=SyncRuleOut,
    status_code=201,
)
async def copy_rule(id: PathId, body: SyncRuleCopyIn, admin: Admin, db: Db, settings: Config):
    return await rules.rule_out(db, await rules.copy_rule(db, settings, id, body, admin.account.id))


@router.post(
    "/rules/{id}/status",
    operation_id="adminSyncSetRuleStatus",
    response_model=SyncRuleOut,
)
async def set_rule_status(id: PathId, body: SyncRuleStatusIn, admin: Admin, db: Db):
    return await rules.rule_out(
        db,
        await rules.set_status(
            db,
            id,
            body.status,
            body.revision,
            admin.account.id,
        ),
    )


@router.get(
    "/rules/{id}/versions",
    operation_id="adminSyncListRuleVersions",
    response_model=SyncRuleVersionsOut,
)
async def list_rule_versions(id: PathId, admin: Admin, db: Db):
    return {"items": await rules.versions(db, id)}


@router.get("/events", operation_id="adminSyncListEvents", response_model=SyncEventsOut)
async def list_events(
    admin: Admin,
    db: Db,
    ids: Annotated[
        list[Annotated[int, Field(gt=0, le=2**63 - 1)]] | None,
        Query(min_length=1, max_length=100),
    ] = None,
    target_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    rule_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    status: Literal["PENDING", "RETRYING", "SUCCEEDED", "FAILED"] | None = None,
    job_id: Annotated[str | None, Query(max_length=100)] = None,
    tenant_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
):
    return await events.list_events(
        db,
        ids=ids,
        target_id=target_id,
        rule_id=rule_id,
        status=status,
        job_id=job_id,
        tenant_id=tenant_id,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
    )


@router.post("/events/retry", operation_id="adminSyncRetryEvents", response_model=SyncEventRetryOut)
async def retry_events(body: SyncEventRetryIn, admin: Admin, db: Db):
    ids = await events.retry_events(db, body.ids, admin.account.id)
    return {"retried": len(ids), "event_ids": ids}


@router.post(
    "/events/delete",
    operation_id="adminSyncDeleteEvents",
    response_model=SyncEventDeletePreviewOut | SyncEventDeleteOut,
)
async def delete_events(body: SyncEventDeleteIn, response: Response, admin: Admin, db: Db):
    result = await events.delete_events(db, body, admin.account.id)
    if not body.preview:
        response.status_code = 202
    return result


@router.post(
    "/rules/{id}/backfill",
    operation_id="adminSyncBackfillRule",
    response_model=SyncBackfillOut,
)
async def backfill(id: PathId, body: SyncBackfillIn, admin: Admin, db: Db):
    return {"registered": await events.backfill(db, id, body, admin.account.id)}


@router.get("/overview", operation_id="adminSyncOverview", response_model=SyncOverviewOut)
async def overview(admin: Admin, db: Db):
    return await events.overview(db)
