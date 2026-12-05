import hmac

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.errors import AppError
from app.integration.query_config import QueryConfig
from app.integration.request import ParsedQuery
from app.models import IntegrationApp, IntegrationAppGrant, SyncRule, SyncTarget
from app.services.data_source_security import decrypt_secret
from app.services.integration_app_service import app_secret_context


def _unavailable() -> AppError:
    return AppError(503, "integration_unavailable", "error.integration_unavailable")


async def authenticate(
    db: AsyncSession, settings: Settings, appid: str | None, secret: str | None
) -> IntegrationApp:
    unauthorized = AppError(401, "integration_unauthorized", "error.integration_unauthorized")
    if not appid or not appid.strip() or not secret or not secret.strip():
        raise unauthorized
    row = (
        await db.execute(
            select(IntegrationApp, func.now())
            .where(IntegrationApp.appid == appid)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None or not row[0].enabled:
        raise unauthorized
    app, now = row
    try:
        current = decrypt_secret(
            settings, app.secret_cipher, app_secret_context(app.appid, app.secret_version)
        )
        if hmac.compare_digest(secret.encode(), current.encode()):
            return app
        if (
            app.previous_secret_cipher is not None
            and app.previous_secret_version is not None
            and app.previous_secret_expires_at is not None
            and app.previous_secret_expires_at > now
        ):
            previous = decrypt_secret(
                settings,
                app.previous_secret_cipher,
                app_secret_context(app.appid, app.previous_secret_version),
            )
            if hmac.compare_digest(secret.encode(), previous.encode()):
                return app
    except AppError:
        raise _unavailable() from None
    raise unauthorized


async def resolve_entry(
    db: AsyncSession, app: IntegrationApp, q: ParsedQuery
) -> tuple[SyncRule, SyncTarget, QueryConfig]:
    rule = await db.scalar(
        select(SyncRule)
        .where(SyncRule.rule_code == q.rule_code)
        .execution_options(populate_existing=True)
    )
    if rule is None or not rule.api_published or rule.status == "DELETING":
        raise AppError(404, "not_found", "error.not_found")
    grant = await db.scalar(
        select(IntegrationAppGrant.id).where(
            IntegrationAppGrant.app_id == app.id,
            IntegrationAppGrant.tenant_id == q.tenant_id,
            IntegrationAppGrant.rule_id == rule.id,
        )
    )
    if grant is None:
        raise AppError(403, "integration_forbidden", "error.integration_forbidden")
    target = await db.scalar(
        select(SyncTarget)
        .where(SyncTarget.id == rule.target_id)
        .execution_options(populate_existing=True)
    )
    if (
        target is None
        or target.status != "ENABLED"
        or not target.reader_username
        or not target.reader_password_cipher
    ):
        raise _unavailable()
    try:
        cfg = QueryConfig.model_validate(rule.query_config)
    except ValidationError:
        raise _unavailable() from None
    return rule, target, cfg
