from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.clock import utcnow
from app.errors import AppError
from app.integration import codes
from app.models import IntegrationApp, IntegrationAppGrant, IntegrationQueryLog, SyncRule, Tenant
from app.services.audit_service import record
from app.services.data_source_security import decrypt_secret, encrypt_secret
from app.services.organization_service import Actor
from app.services.sync_rule_service import _tenant_out


def app_secret_context(appid: str, version: int) -> bytes:
    return f"integration:app:{appid}:secret:{version}".encode()


def invalid_app(fields: list[str]) -> AppError:
    return AppError(422, "integration_app_invalid", "error.integration_app_invalid", fields)


async def get_app(db, id: int, *, lock: bool = False) -> IntegrationApp:
    query = (
        select(IntegrationApp)
        .where(IntegrationApp.id == id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    app = await db.scalar(query)
    if app is None:
        raise AppError(404, "not_found", "error.not_found")
    return app


def check_revision(app: IntegrationApp, revision: int):
    if app.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")


async def validate_grants(db, grants):
    pairs = [(g.tenant_id, g.rule_id) for g in grants]
    if len(pairs) != len(set(pairs)):
        raise invalid_app(["grants"])
    if not pairs:
        return
    tenants = set(await db.scalars(select(Tenant.id).where(Tenant.id.in_({t for t, _ in pairs}))))
    rules = set(
        await db.scalars(
            select(SyncRule.id)
            .where(
                SyncRule.id.in_({r for _, r in pairs}),
                SyncRule.rule_code.is_not(None),
                SyncRule.status != "DELETING",
            )
            .with_for_update(read=True)
        )
    )
    if any(t not in tenants or r not in rules for t, r in pairs):
        raise invalid_app(["grants"])


async def _app_out(db, settings, app: IntegrationApp):
    try:
        secret = decrypt_secret(
            settings, app.secret_cipher, app_secret_context(app.appid, app.secret_version)
        )
    except AppError:
        raise AppError(503, "integration_unavailable", "error.integration_unavailable") from None
    grants = []
    rows = (
        await db.execute(
            select(IntegrationAppGrant, SyncRule)
            .join(SyncRule, SyncRule.id == IntegrationAppGrant.rule_id)
            .where(IntegrationAppGrant.app_id == app.id)
            .order_by(IntegrationAppGrant.tenant_id, IntegrationAppGrant.rule_id)
        )
    ).all()
    for grant, rule in rows:
        grants.append(
            {
                "tenant_id": grant.tenant_id,
                "tenant": await _tenant_out(db, grant.tenant_id),
                "rule_id": rule.id,
                "rule_name": rule.name,
                "rule_code": rule.rule_code,
            }
        )
    last = await db.scalar(
        select(func.max(IntegrationQueryLog.created_at)).where(IntegrationQueryLog.app_id == app.id)
    )
    keys = (
        "id",
        "appid",
        "name",
        "description",
        "enabled",
        "rate_per_minute",
        "max_concurrency",
        "retry_limit",
        "previous_secret_expires_at",
        "revision",
        "created_at",
        "updated_at",
    )
    return {
        **{key: getattr(app, key) for key in keys},
        "app_secret": secret,
        "grants": grants,
        "last_called_at": last,
    }


async def secret_responses(db, settings, apps: list[IntegrationApp], admin_id: int) -> list[dict]:
    responses = [await _app_out(db, settings, app) for app in apps]
    for app in apps:
        await record(
            db,
            Actor("admin", admin_id).event(
                "integration.app.secret_view", "integration_app", app.id
            ),
        )
    await db.commit()
    return responses


async def list_apps(db, settings, admin_id: int):
    apps = list(await db.scalars(select(IntegrationApp).order_by(IntegrationApp.id)))
    return {"items": await secret_responses(db, settings, apps, admin_id)}


async def app_out(db, settings, app: IntegrationApp, admin_id: int):
    return (await secret_responses(db, settings, [app], admin_id))[0]


async def save_app(db, settings, body, admin_id: int, id: int | None = None):
    app = await get_app(db, id, lock=True) if id is not None else None
    if app is not None:
        check_revision(app, body.revision)
    await validate_grants(db, body.grants)
    if app is None:
        appid = codes.new_appid()
        app = IntegrationApp(
            appid=appid,
            secret_cipher=encrypt_secret(
                settings, codes.new_secret(), app_secret_context(appid, 1)
            ),
            secret_version=1,
            revision=1,
            enabled=body.enabled,
            created_by_admin_id=admin_id,
            updated_by_admin_id=admin_id,
        )
        db.add(app)
    else:
        app.revision += 1
    app.name, app.description = body.name, body.description
    app.rate_per_minute, app.max_concurrency = body.rate_per_minute, body.max_concurrency
    app.retry_limit = body.retry_limit
    app.updated_by_admin_id, app.updated_at = admin_id, utcnow()
    try:
        await db.flush()
        await db.execute(delete(IntegrationAppGrant).where(IntegrationAppGrant.app_id == app.id))
        db.add_all(
            [
                IntegrationAppGrant(app_id=app.id, tenant_id=g.tenant_id, rule_id=g.rule_id)
                for g in body.grants
            ]
        )
        await record(
            db, Actor("admin", admin_id).event("integration.app.save", "integration_app", app.id)
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise invalid_app(["name", "grants"]) from None
    return app


async def set_status(db, id: int, enabled: bool, revision: int, admin_id: int):
    app = await get_app(db, id, lock=True)
    check_revision(app, revision)
    app.enabled, app.revision = enabled, revision + 1
    app.updated_by_admin_id, app.updated_at = admin_id, utcnow()
    await record(
        db, Actor("admin", admin_id).event("integration.app.status", "integration_app", id)
    )
    await db.commit()
    return app


async def rotate_secret(db, settings, id: int, body, admin_id: int):
    app = await get_app(db, id, lock=True)
    check_revision(app, body.revision)
    now = await db.scalar(select(func.now()))
    if (
        body.previous_expires_at is not None
        and not now < body.previous_expires_at <= now + timedelta(days=30)
    ):
        raise invalid_app(["previous_expires_at"])
    new_version = app.secret_version + 1
    cipher = encrypt_secret(
        settings, codes.new_secret(), app_secret_context(app.appid, new_version)
    )
    app.previous_secret_cipher = app.secret_cipher if body.previous_expires_at else None
    app.previous_secret_version = app.secret_version if body.previous_expires_at else None
    app.previous_secret_expires_at = body.previous_expires_at
    app.secret_cipher, app.secret_version = cipher, new_version
    app.revision += 1
    app.updated_by_admin_id, app.updated_at = admin_id, utcnow()
    await record(
        db, Actor("admin", admin_id).event("integration.app.rotate", "integration_app", id)
    )
    await db.commit()
    return app
