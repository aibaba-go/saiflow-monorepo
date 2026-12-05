import asyncio
from dataclasses import asdict

import psycopg
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.config import Settings
from app.errors import AppError
from app.integration import codes
from app.integration.query_config import QueryConfig, derive_default, validate_query_config
from app.models import (
    DocumentTemplate,
    DocumentTemplateVersion,
    File,
    OcrJob,
    Organization,
    ResultVersion,
    SyncEvent,
    SyncRule,
    SyncRuleCode,
    SyncRuleVersion,
    SyncState,
    SyncTarget,
    TemplateMapping,
    Tenant,
    User,
)
from app.schemas.sync import SyncPreviewIn, SyncRuleIn, SyncRuleUpdateIn, TableInfoOut
from app.services import sync_target_service
from app.services.audit_service import record
from app.services.data_source_security import decrypt_secret, sync_target_context
from app.services.organization_service import Actor
from app.services.sync_service import enqueue, finish_rule_delete
from app.sync.catalog import ColumnInfo, TableInfo, read_tables
from app.sync.connection import connect
from app.sync.examples import ddl_suggestion, example_sql, preset
from app.sync.executor import StepFailure, write_job
from app.sync.issues import Issue, IssueError, issues_error
from app.sync.jobdata import load_context
from app.sync.render import RenderError, render_fields_step
from app.sync.rule_config import RuleConfig
from app.sync.runtime import load_runtime
from app.sync.sources import SYS_VARS, JobContext, catalog_from_groups, detail_rows, field_value
from app.sync.validate import ValidationResult, validate_rule
from app.sync.views import SYS_VIEW_TYPES, view_defs, view_rows
from app.sync.worker import error_record

DRY_RUN_LIMIT = asyncio.Semaphore(2)


async def dry_run(db: AsyncSession, settings: Settings, body) -> dict:
    target = await sync_target_service.get_target(db, body.target_id)
    if target.status != "ENABLED":
        raise AppError(409, "sync_target_disabled", "error.sync_target_disabled")
    ctx = await sample_context(db, body.template_id, body.job_id)
    _, catalog = await current_template(db, body.template_id)
    rt = await load_runtime(db)
    password = decrypt_secret(settings, target.password_cipher, sync_target_context(target.id))
    async with DRY_RUN_LIMIT:
        try:
            async with asyncio.timeout(rt.job_timeout_seconds):
                async with await connect(settings, target, rt) as conn:
                    tables = await read_tables(conn, target.schema)
                    result = validate_rule(body.config, catalog, tables, target.schema)
                    if result.errors:
                        raise issues_error(result.errors + result.warnings)
                    steps = await write_job(
                        conn,
                        RuleConfig.model_validate(body.config),
                        ctx,
                        tables,
                        target.schema,
                        dry_run=True,
                    )
            return {
                "ok": True,
                "steps": [
                    {
                        "key": step.key,
                        "deleted": step.deleted,
                        "written": step.written,
                        "sql": step.sql,
                        "params": step.params,
                        "rows": step.preview_rows,
                        "views": step.views,
                    }
                    for step in steps
                ],
                "error": None,
            }
        except (psycopg.Error, StepFailure, RenderError, TimeoutError) as exc:
            return {"ok": False, "steps": [], "error": error_record(exc, target, password)}


async def current_template(db: AsyncSession, id: int, *, lock: bool = False):
    query = (
        select(DocumentTemplate)
        .where(
            DocumentTemplate.id == id,
            DocumentTemplate.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    template = await db.scalar(query)
    if template is None or template.current_version_id is None:
        raise AppError(404, "not_found", "error.not_found")
    version = await db.get(DocumentTemplateVersion, template.current_version_id)
    return template, catalog_from_groups(version.groups)


async def ensure_enabled_target(db: AsyncSession) -> None:
    if not await db.scalar(select(SyncTarget.id).where(SyncTarget.status == "ENABLED").limit(1)):
        raise AppError(409, "sync_no_target", "error.sync_no_target")


async def target_tables(db: AsyncSession, settings: Settings, target: SyncTarget):
    rt = await load_runtime(db)
    try:
        async with asyncio.timeout(rt.job_timeout_seconds):
            async with await connect(settings, target, rt) as conn:
                return await read_tables(conn, target.schema)
    except (psycopg.Error, TimeoutError) as exc:
        password = decrypt_secret(settings, target.password_cipher, sync_target_context(target.id))
        raise AppError(
            422,
            "sync_target_unavailable",
            "error.sync_target_unavailable",
            details=error_record(exc, target, password),
        ) from None


def table_out(table: TableInfo) -> dict:
    return {
        "name": table.name,
        "columns": [
            {k: v for k, v in asdict(c).items() if k != "udt_name"} for c in table.columns.values()
        ],
        "uniques": table.uniques,
        "indexes": table.indexes,
    }


async def sources(db: AsyncSession, template_id: int) -> dict:
    _, catalog = await current_template(db, template_id)
    try:
        definitions = view_defs(catalog)
    except IssueError as exc:
        raise issues_error([exc.issue]) from None
    return {
        "fields": [
            {"path": "doc." + path if field.group == "sys" else path, **asdict(field)}
            for path, field in catalog.fields.items()
        ],
        "tables": [
            {
                "path": path,
                **asdict(table),
                "columns": [{"path": "row." + c.key, **asdict(c)} for c in table.columns],
            }
            for path, table in catalog.tables.items()
        ],
        "sys": [
            {
                "name": key,
                "path": "sys." + key,
                "type": "integer" if key == "row_no" else SYS_VIEW_TYPES.get(key, "text"),
            }
            for key in SYS_VARS
        ],
        "views": [_view_out(definition) for definition in definitions.values()],
    }


def _view_out(definition) -> dict:
    return {
        "name": definition.name,
        "columns": [
            {"name": name, "type": kind, "source": path} for name, kind, path in definition.columns
        ],
    }


def _sample_query(template_id: int):
    return (
        select(
            OcrJob.id,
            File.original_name,
            func.coalesce(Organization.name, User.display_name, "").label("tenant_name"),
            OcrJob.official_at,
            DocumentTemplateVersion.version,
        )
        .join(ResultVersion, ResultVersion.id == OcrJob.confirmed_version_id)
        .join(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
        .join(
            DocumentTemplateVersion,
            DocumentTemplateVersion.id == TemplateMapping.template_version_id,
        )
        .join(File, File.id == OcrJob.file_id)
        .join(Tenant, Tenant.id == OcrJob.tenant_id)
        .outerjoin(Organization, Organization.tenant_id == Tenant.id)
        .outerjoin(User, User.id == Tenant.owner_user_id)
        .where(
            DocumentTemplateVersion.template_id == template_id,
            OcrJob.review_status == "CONFIRMED",
            OcrJob.official_at.is_not(None),
        )
    )


async def sample_jobs(db: AsyncSession, template_id: int) -> list[dict]:
    await current_template(db, template_id)
    rows = (
        await db.execute(
            _sample_query(template_id)
            .order_by(
                OcrJob.official_at.desc(),
                OcrJob.id,
            )
            .limit(50)
        )
    ).all()
    return [
        {
            "job_id": id,
            "file_name": name,
            "tenant_name": tenant,
            "official_at": official_at,
            "template_version": version,
        }
        for id, name, tenant, official_at, version in rows
    ]


async def sample_context(db: AsyncSession, template_id: int, job_id: str) -> JobContext:
    if not await db.scalar(_sample_query(template_id).where(OcrJob.id == job_id)):
        raise AppError(404, "not_found", "error.not_found")
    context = await load_context(db, job_id, now=utcnow())
    if context is None:
        raise AppError(404, "not_found", "error.not_found")
    return context


async def sample_values(db: AsyncSession, template_id: int, job_id: str) -> dict:
    ctx = await sample_context(db, template_id, job_id)
    try:
        definitions = view_defs(ctx.catalog)
    except IssueError as exc:
        raise issues_error([exc.issue]) from None
    return {
        "values": {
            **{
                "doc." + path if field.group == "sys" else path: field_value(ctx, path)
                for path, field in ctx.catalog.fields.items()
            },
            **{path: detail_rows(ctx, path) for path in ctx.catalog.tables},
        },
        "sys": ctx.sys,
        "views": [
            {
                **_view_out(d),
                "rows": view_rows(
                    d,
                    ctx,
                    revoke=False,
                    on_type_error="NULL",
                ).rows[:50],
            }
            for d in definitions.values()
        ],
    }


async def suggest_ddl(db: AsyncSession, template_id: int) -> str:
    template, catalog = await current_template(db, template_id)
    return ddl_suggestion(template.code, catalog)


async def make_preset(db: AsyncSession, settings: Settings, body) -> dict:
    await ensure_enabled_target(db)
    target = await sync_target_service.get_target(db, body.target_id)
    _, catalog = await current_template(db, body.template_id)
    tables = await target_tables(db, settings, target)
    try:
        return preset(body.preset, body.mode, catalog, tables, body.step_tables, body.detail_table)
    except IssueError as exc:
        raise issues_error([exc.issue]) from None


async def make_sql_example(db: AsyncSession, settings: Settings, body) -> tuple[str, str]:
    target = await sync_target_service.get_target(db, body.target_id)
    _, catalog = await current_template(db, body.template_id)
    tables = await target_tables(db, settings, target)
    table = tables.get(body.table)
    if table is None:
        raise issues_error(
            [
                Issue(
                    "sync_table_missing",
                    "table",
                    "Target table does not exist.",
                    "Select an existing target table.",
                )
            ]
        )
    if body.detail_table and body.detail_table not in catalog.tables:
        raise issues_error(
            [
                Issue(
                    "sync_grain_table_missing",
                    "detail_table",
                    "Detail table does not exist.",
                    "Select a template detail table.",
                )
            ]
        )
    try:
        return example_sql(catalog, table, body.detail_table)
    except IssueError as exc:
        raise issues_error([exc.issue]) from None


async def validation(
    db: AsyncSession,
    settings: Settings,
    target_id: int,
    template_id: int,
    config: dict,
) -> ValidationResult:
    target = await sync_target_service.get_target(db, target_id)
    _, catalog = await current_template(db, template_id)
    tables = await target_tables(db, settings, target)
    return validate_rule(config, catalog, tables, target.schema)


async def get_rule(db: AsyncSession, id: int, *, lock: bool = False) -> SyncRule:
    query = select(SyncRule).where(SyncRule.id == id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update()
    rule = await db.scalar(query)
    if rule is None:
        raise AppError(404, "not_found", "error.not_found")
    return rule


def ensure_not_deleting(rule: SyncRule) -> None:
    if rule.status == "DELETING":
        raise AppError(409, "sync_rule_deleting", "error.sync_rule_deleting")


async def _query_config(db, settings, rule):
    target = await sync_target_service.get_target(db, rule.target_id)
    tables = await target_tables(db, settings, target)
    derived = rule.query_config is None
    try:
        cfg = (
            derive_default(RuleConfig.model_validate(rule.config), tables)
            if derived
            else QueryConfig.model_validate(rule.query_config)
        )
    except ValidationError:
        cfg = None
    issues = (
        validate_query_config(cfg, tables)
        if cfg
        else [
            Issue(
                "integration_config_missing",
                "config",
                "A valid query configuration is required.",
                "Configure the main table and child relationships explicitly.",
            )
        ]
    )
    return cfg, issues, derived, tables


async def effective_config(db, settings, rule) -> tuple[QueryConfig | None, list[Issue], bool]:
    cfg, issues, derived, _ = await _query_config(db, settings, rule)
    return cfg, issues, derived


async def query_config_out(db, settings, rule):
    cfg, issues, derived, tables = await _query_config(db, settings, rule)
    return {
        "config": cfg,
        "derived": derived,
        "issues": [asdict(i) for i in issues],
        "tables": {name: table_out(table) for name, table in tables.items()},
    }


def query_config_error(issues: list[Issue]) -> AppError:
    return AppError(
        422,
        "integration_config_invalid",
        "error.integration_config_invalid",
        details={"issues": [asdict(i) for i in issues]},
    )


async def save_query_config(db, settings, id: int, body, admin_id: int):
    rule = await get_rule(db, id, lock=True)
    ensure_not_deleting(rule)
    if rule.revision != body.revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    target = await sync_target_service.get_target(db, rule.target_id)
    tables = await target_tables(db, settings, target)
    issues = validate_query_config(body.config, tables)
    if any(i.severity == "error" for i in issues):
        raise query_config_error(issues)
    rule.query_config = body.config.model_dump()
    rule.revision += 1
    rule.updated_by_admin_id, rule.updated_at = admin_id, utcnow()
    await record(db, Actor("admin", admin_id).event("sync.rule.query_config", "sync_rule", id))
    await db.commit()
    return {
        "config": body.config,
        "derived": False,
        "issues": [asdict(i) for i in issues],
        "tables": {name: table_out(table) for name, table in tables.items()},
    }


async def rule_out(db: AsyncSession, rule: SyncRule) -> dict:
    success, failure, count = (
        await db.execute(
            select(
                func.max(SyncEvent.finished_at).filter(SyncEvent.status == "SUCCEEDED"),
                func.max(SyncEvent.finished_at).filter(SyncEvent.status == "FAILED"),
                func.count().filter(SyncEvent.status == "FAILED"),
            ).where(SyncEvent.rule_id == rule.id)
        )
    ).one()
    keys = (
        "id",
        "name",
        "description",
        "target_id",
        "template_id",
        "tenant_id",
        "status",
        "api_published",
        "rule_code",
        "version",
        "revision",
        "config",
        "created_by_admin_id",
        "updated_by_admin_id",
        "created_at",
        "updated_at",
    )
    return {
        **{key: getattr(rule, key) for key in keys},
        "tenant": await _tenant_out(db, rule.tenant_id),
        "last_success_at": success,
        "last_failure_at": failure,
        "failed_count": count,
        "step_count": len(rule.config["steps"]),
    }


async def _tenant_out(db: AsyncSession, tenant_id: int | None) -> dict | None:
    if tenant_id is None:
        return None
    kind, org_name, user_name, email = (
        await db.execute(
            select(Tenant.kind, Organization.name, User.display_name, User.email)
            .outerjoin(Organization, Organization.tenant_id == Tenant.id)
            .outerjoin(User, User.id == Tenant.owner_user_id)
            .where(Tenant.id == tenant_id)
        )
    ).one()
    if kind == "organization":
        return {"tenant_id": tenant_id, "kind": kind, "name": org_name, "email": None}
    return {"tenant_id": tenant_id, "kind": "personal", "name": user_name, "email": email}


async def list_rules(
    db: AsyncSession, *, target_id=None, template_id=None, status=None, api_status=None
):
    query = select(SyncRule).order_by(SyncRule.id)
    if target_id is not None:
        query = query.where(SyncRule.target_id == target_id)
    if template_id is not None:
        query = query.where(SyncRule.template_id == template_id)
    if status is not None:
        query = query.where(SyncRule.status == status)
    if api_status is not None:
        query = query.where(SyncRule.api_published == (api_status == "PUBLISHED"))
    return [await rule_out(db, rule) for rule in await db.scalars(query)]


async def _save(
    db: AsyncSession,
    settings: Settings,
    body: SyncRuleIn,
    admin_id: int,
    rule: SyncRule | None,
) -> SyncRule:
    target_id = rule.target_id if rule is not None else body.target_id
    target = await sync_target_service.get_target(db, target_id, lock=True)
    _, catalog = await current_template(db, body.template_id, lock=True)
    if body.tenant_id is not None and await db.get(Tenant, body.tenant_id) is None:
        raise AppError(422, "sync_tenant_missing", "error.sync_tenant_missing", ["tenant_id"])
    tables = await target_tables(db, settings, target)
    result = validate_rule(body.config, catalog, tables, target.schema)
    if result.errors:
        raise issues_error(result.errors + result.warnings)
    config = RuleConfig.model_validate(body.config).model_dump(by_alias=True)
    if rule is None:
        rule = SyncRule(
            target_id=target_id,
            version=1,
            revision=1,
            created_by_admin_id=admin_id,
            updated_by_admin_id=admin_id,
        )
        db.add(rule)
    else:
        rule.version += 1
        rule.revision += 1
    rule.name, rule.description = body.name, body.description
    rule.template_id, rule.tenant_id = body.template_id, body.tenant_id
    rule.config = config
    if body.status is not None:
        rule.status = body.status
    rule.updated_by_admin_id, rule.updated_at = admin_id, utcnow()
    try:
        await db.flush()
        db.add(
            SyncRuleVersion(
                rule_id=rule.id, version=rule.version, config=config, created_by_admin_id=admin_id
            )
        )
        await record(db, Actor("admin", admin_id).event("sync.rule.save", "sync_rule", rule.id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(
            422,
            "sync_rule_name_conflict",
            "error.sync_rule_name_conflict",
            ["name"],
        ) from None
    return rule


async def create_rule(db: AsyncSession, settings: Settings, body: SyncRuleIn, admin_id: int):
    await ensure_enabled_target(db)
    return await _save(db, settings, body, admin_id, None)


async def update_rule(
    db: AsyncSession,
    settings: Settings,
    id: int,
    body: SyncRuleUpdateIn,
    admin_id: int,
):
    rule = await get_rule(db, id, lock=True)
    ensure_not_deleting(rule)
    if rule.revision != body.revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    if body.target_id is not None and body.target_id != rule.target_id:
        raise AppError(422, "sync_rule_target_immutable", "error.sync_rule_target_immutable")
    return await _save(db, settings, body, admin_id, rule)


async def copy_rule(db: AsyncSession, settings: Settings, id: int, body, admin_id: int):
    rule = await get_rule(db, id)
    ensure_not_deleting(rule)
    draft = SyncRuleIn(
        name=body.name,
        description=rule.description,
        target_id=body.target_id or rule.target_id,
        template_id=rule.template_id,
        tenant_id=body.tenant_id if "tenant_id" in body.model_fields_set else rule.tenant_id,
        config=rule.config,
    )
    return await create_rule(db, settings, draft, admin_id)


async def set_publish(
    db, settings, rule_id: int, published: bool, revision: int, admin_id: int
) -> SyncRule:
    rule = await get_rule(db, rule_id, lock=True)
    ensure_not_deleting(rule)
    if rule.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    if published:
        target = await sync_target_service.get_target(db, rule.target_id)
        if not target.reader_username or not target.reader_password_cipher:
            raise AppError(422, "integration_reader_missing", "error.integration_reader_missing")
        cfg, issues, derived = await effective_config(db, settings, rule)
        if cfg is None or any(i.severity == "error" for i in issues):
            raise query_config_error(issues)
        if derived:
            rule.query_config = cfg.model_dump()
        if rule.rule_code is None:
            for _ in range(5):
                code = codes.new_rule_code()
                allocated = await db.scalar(
                    insert(SyncRuleCode)
                    .values(code=code, rule_id=rule.id)
                    .on_conflict_do_nothing(index_elements=[SyncRuleCode.code])
                    .returning(SyncRuleCode.code)
                )
                if allocated is not None:
                    rule.rule_code = allocated
                    break
            else:
                raise AppError(503, "integration_unavailable", "error.integration_unavailable")
    rule.api_published = published
    rule.revision += 1
    rule.updated_by_admin_id, rule.updated_at = admin_id, utcnow()
    action = "sync.rule.publish" if published else "sync.rule.unpublish"
    await record(db, Actor("admin", admin_id).event(action, "sync_rule", rule_id))
    await db.commit()
    return rule


async def set_status(db: AsyncSession, id: int, status: str, revision: int, admin_id: int):
    rule = await get_rule(db, id, lock=True)
    ensure_not_deleting(rule)
    if rule.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    rule.status, rule.revision = status, revision + 1
    rule.updated_by_admin_id, rule.updated_at = admin_id, utcnow()
    await record(db, Actor("admin", admin_id).event("sync.rule.status", "sync_rule", id))
    await db.commit()
    return rule


async def delete_rule(db: AsyncSession, id: int, revision: int, admin_id: int) -> dict:
    rule = await get_rule(db, id, lock=True)
    if rule.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    events_query = (
        select(SyncEvent)
        .where(SyncEvent.rule_id == id)
        .order_by(SyncEvent.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    states_query = select(SyncState.job_id).where(SyncState.rule_id == id)

    async def read():
        events = list(await db.scalars(events_query))
        return events, {event.job_id for event in events} | set(await db.scalars(states_query))

    events, job_ids = await read()
    if job_ids:
        # A confirmation may hold a job while waiting for this rule lock.
        locked_jobs = set(
            await db.scalars(
                select(OcrJob.id)
                .where(OcrJob.id.in_(job_ids))
                .order_by(OcrJob.id)
                .with_for_update(skip_locked=True)
            )
        )
        if locked_jobs != job_ids:
            raise AppError(409, "sync_events_busy", "error.sync_events_busy")
        events, job_ids = await read()
    await record(db, Actor("admin", admin_id).event("sync.rule.delete", "sync_rule", id))
    if not job_ids:
        await finish_rule_delete(db, id)
        await db.commit()
        return {"deleted": True, "jobs": 0}
    now = utcnow()
    purging = set()
    for event in events:
        if event.status not in ("PENDING", "RETRYING"):
            continue
        if event.action == "PURGE":
            purging.add(event.job_id)
        else:
            event.next_attempt_at = now
    rule.status, rule.revision = "DELETING", revision + 1
    rule.updated_by_admin_id, rule.updated_at = admin_id, now
    tenants = dict(
        (await db.execute(select(OcrJob.id, OcrJob.tenant_id).where(OcrJob.id.in_(job_ids)))).all()
    )
    for job_id in sorted(job_ids - purging):
        await enqueue(db, job_id, tenants[job_id], rule, "RECORD_DELETE", "PURGE")
    await db.commit()
    return {"deleted": False, "jobs": len(job_ids)}


async def versions(db: AsyncSession, id: int) -> list[dict]:
    await get_rule(db, id)
    rows = await db.scalars(
        select(SyncRuleVersion)
        .where(
            SyncRuleVersion.rule_id == id,
        )
        .order_by(SyncRuleVersion.version.desc())
    )
    return [
        {
            key: getattr(row, key)
            for key in ("version", "config", "created_by_admin_id", "created_at")
        }
        for row in rows
    ]


def _preview_table(table: TableInfoOut) -> TableInfo:
    return TableInfo(
        table.name,
        {
            c.name: ColumnInfo(
                c.name,
                c.data_type,
                c.data_type,
                c.char_max,
                c.precision,
                c.scale,
                c.nullable,
                c.has_default,
            )
            for c in table.columns
        },
        [tuple(key) for key in table.uniques],
    )


async def preview(db: AsyncSession, body: SyncPreviewIn) -> dict:
    ctx = await sample_context(db, body.template_id, body.job_id)
    steps = body.config.get("steps", [])
    if not isinstance(steps, list):
        raise issues_error(
            [
                Issue(
                    "sync_config_shape",
                    "steps",
                    "Steps must be a list.",
                    "Provide a list of steps.",
                )
            ]
        )
    selected = next(
        (s for s in steps if isinstance(s, dict) and s.get("key") == body.step_key), None
    )
    if selected is None or selected.get("mode", "FIELDS") != "FIELDS":
        raise issues_error(
            [
                Issue(
                    "sync_config_shape",
                    "step_key",
                    "Select a field-mapping step.",
                    "Select an available step.",
                )
            ]
        )
    config = {"revoke": body.config.get("revoke", "DELETE"), "steps": [selected]}
    table = _preview_table(body.table_columns)
    result = validate_rule(config, ctx.catalog, {table.name: table}, "public")
    if result.errors:
        raise issues_error(result.errors + result.warnings)
    step = RuleConfig.model_validate(config).steps[0]
    rendered = render_fields_step(step, ctx, table, collect=True)
    return {
        "steps": [
            {
                "key": step.key,
                "rows": [[asdict(cell) for cell in row] for row in rendered.cells[:50]],
            }
        ]
    }
