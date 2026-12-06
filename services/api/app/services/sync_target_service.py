from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.config import Settings
from app.errors import AppError
from app.locks import xact_lock
from app.models import SyncRule, SyncTarget
from app.services.audit_service import record
from app.services.data_source_security import (
    _cipher,
    decrypt_secret,
    encrypt_secret,
    sync_target_context,
    sync_target_reader_context,
)
from app.services.organization_service import Actor
from app.sync.connection import CheckReport, TargetDraft, check_target

TARGET_SAVE_LOCK = 4207006


def defaults(settings: Settings) -> dict:
    return {
        "host": settings.db_host,
        "port": settings.db_port,
        "database": "saiflow_sync",
        "schema": "public",
        "username": "saiflow_sync_writer",
        "ssl_mode": "disable",
    }


async def list_targets(db: AsyncSession) -> list[SyncTarget]:
    return list((await db.scalars(select(SyncTarget).order_by(SyncTarget.id))).all())


async def get_target(db: AsyncSession, id: int, *, lock: bool = False) -> SyncTarget:
    query = select(SyncTarget).where(SyncTarget.id == id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update()
    target = await db.scalar(query)
    if target is None:
        raise AppError(404, "not_found", "error.not_found")
    return target


def target_out(t: SyncTarget) -> dict:
    keys = (
        "id",
        "name",
        "description",
        "host",
        "port",
        "database",
        "schema",
        "username",
        "reader_username",
        "ssl_mode",
        "status",
        "revision",
        "last_check",
        "created_by_admin_id",
        "updated_by_admin_id",
        "created_at",
        "updated_at",
    )
    return {
        **{key: getattr(t, key) for key in keys},
        "password_configured": bool(t.password_cipher),
        "reader_configured": bool(t.reader_username and t.reader_password_cipher),
    }


async def _password(db: AsyncSession, settings: Settings, draft: TargetDraft) -> str:
    _cipher(settings)
    if draft.password:
        return draft.password
    if draft.id is not None:
        target = await get_target(db, draft.id)
        return decrypt_secret(settings, target.password_cipher, sync_target_context(target.id))
    raise AppError(422, "sync_password_required", "error.sync_password_required", ["password"])


async def _reader_password(db: AsyncSession, settings: Settings, draft: TargetDraft) -> str | None:
    if not draft.reader_username or draft.reader_username == draft.username:
        return None
    if draft.reader_password:
        return draft.reader_password
    if draft.id is not None:
        target = await get_target(db, draft.id)
        if target.reader_username == draft.reader_username and target.reader_password_cipher:
            return decrypt_secret(
                settings, target.reader_password_cipher, sync_target_reader_context(target.id)
            )
    raise AppError(
        422,
        "sync_reader_password_required",
        "error.sync_reader_password_required",
        ["reader_password"],
    )


def _check_out(report: CheckReport) -> dict:
    return {"at": utcnow().isoformat(), **asdict(report)}


async def test_target(
    db: AsyncSession, settings: Settings, draft: TargetDraft, *, admin_id: int | None = None
) -> CheckReport:
    password = await _password(db, settings, draft)
    reader_password = await _reader_password(db, settings, draft)
    report = await check_target(settings, draft, password, await list_targets(db), reader_password)
    if admin_id is not None:
        if draft.id is not None:
            target = await get_target(db, draft.id, lock=True)
            target.last_check = _check_out(report)
        await record(
            db,
            Actor("admin", admin_id).event(
                "sync.target.test",
                "sync_target",
                draft.id,
            ),
        )
        await db.commit()
    return report


async def save_target(
    db: AsyncSession, settings: Settings, draft: TargetDraft, revision: int | None, admin_id: int
) -> SyncTarget:
    _cipher(settings)
    await xact_lock(db, TARGET_SAVE_LOCK, 0)
    target = await get_target(db, draft.id, lock=True) if draft.id is not None else None
    if target is not None and target.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    if target is not None and (target.host, target.port, target.database, target.schema) != (
        draft.host.strip().lower(),
        draft.port,
        draft.database,
        draft.schema,
    ):
        rules = (
            await db.execute(
                select(SyncRule.id, SyncRule.name)
                .where(SyncRule.target_id == target.id)
                .order_by(SyncRule.id)
            )
        ).all()
        if rules:
            raise AppError(
                409,
                "sync_target_location_in_use",
                "error.sync_target_location_in_use",
                details={"rules": [{"id": r.id, "name": r.name} for r in rules]},
            )
    password = await _password(db, settings, draft)
    reader_password = await _reader_password(db, settings, draft)
    report = await check_target(settings, draft, password, await list_targets(db), reader_password)
    if not report.ok:
        raise AppError(
            422,
            "sync_target_check_failed",
            "error.sync_target_check_failed",
            details=asdict(report),
        )
    if target is None:
        target = SyncTarget(
            password_cipher="", created_by_admin_id=admin_id, updated_by_admin_id=admin_id
        )
        db.add(target)
    else:
        target.revision += 1
    for key in (
        "name",
        "description",
        "host",
        "port",
        "database",
        "schema",
        "username",
        "reader_username",
        "ssl_mode",
    ):
        setattr(target, key, getattr(draft, key))
    target.host = target.host.strip().lower()
    target.updated_by_admin_id, target.updated_at = admin_id, utcnow()
    target.last_check = _check_out(report)
    try:
        await db.flush()
        if draft.password or not target.password_cipher:
            target.password_cipher = encrypt_secret(
                settings, password, sync_target_context(target.id)
            )
        if not draft.reader_username or draft.reader_username == draft.username:
            target.reader_password_cipher = None
        elif draft.reader_password or not target.reader_password_cipher:
            target.reader_password_cipher = encrypt_secret(
                settings, reader_password, sync_target_reader_context(target.id)
            )
        await record(
            db, Actor("admin", admin_id).event("sync.target.save", "sync_target", target.id)
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(
            422, "sync_target_name_conflict", "error.sync_target_name_conflict", ["name"]
        ) from None
    return target


async def set_status(
    db: AsyncSession, id: int, status: str, revision: int, admin_id: int
) -> SyncTarget:
    if status not in {"ENABLED", "DISABLED"}:
        raise AppError(
            422, "sync_target_status_invalid", "error.sync_target_status_invalid", ["status"]
        )
    target = await get_target(db, id, lock=True)
    if target.revision != revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    target.status, target.revision = status, revision + 1
    target.updated_by_admin_id, target.updated_at = admin_id, utcnow()
    await record(db, Actor("admin", admin_id).event("sync.target.status", "sync_target", id))
    await db.commit()
    return target


async def delete_target(db: AsyncSession, id: int, admin_id: int) -> None:
    target = await get_target(db, id, lock=True)
    rules = (
        await db.execute(
            select(SyncRule.id, SyncRule.name).where(SyncRule.target_id == id).order_by(SyncRule.id)
        )
    ).all()
    if rules:
        raise AppError(
            409,
            "sync_target_in_use",
            "error.sync_target_in_use",
            details={"rules": [{"id": r.id, "name": r.name} for r in rules]},
        )
    await db.delete(target)
    await record(db, Actor("admin", admin_id).event("sync.target.delete", "sync_target", id))
    await db.commit()
