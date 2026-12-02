import asyncio

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.errors import AppError

pytestmark = pytest.mark.integration


async def test_runtime_defaults_save_and_revision_conflict(db):
    from app.sync.runtime import DEFAULTS, load_runtime, save_runtime

    admin = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) VALUES ('sync', 'unused') "
            "RETURNING id"
        )
    )
    await db.commit()
    assert await load_runtime(db) == DEFAULTS
    saved = await save_runtime(db, DEFAULTS.model_copy(update={"enabled": False}), admin)
    assert saved.revision == 1
    assert saved.updated_by_admin_id == admin
    assert not saved.enabled
    assert await load_runtime(db) == saved
    with pytest.raises(AppError) as conflict:
        await save_runtime(db, DEFAULTS, admin)
    assert conflict.value.status == 409
    assert conflict.value.code == "sync_revision_conflict"
    await db.rollback()
    assert await load_runtime(db) == saved
    assert (
        await db.scalar(text("SELECT count(*) FROM audit_log WHERE action = 'sync.runtime.save'"))
        == 1
    )


async def test_runtime_invalid_copy_does_not_save(db):
    from app.sync.runtime import DEFAULTS, load_runtime, save_runtime

    with pytest.raises(AppError) as invalid:
        await save_runtime(db, DEFAULTS.model_copy(update={"poll_seconds": 0}), 1)
    assert invalid.value.status == 422
    assert invalid.value.code == "sync_runtime_invalid"
    assert invalid.value.fields == ["poll_seconds"]
    await db.rollback()
    assert await load_runtime(db) == DEFAULTS


async def test_concurrent_first_save_has_one_winner(db, db_engine):
    from app.sync.runtime import DEFAULTS, load_runtime, save_runtime

    admin = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) VALUES ('sync', 'unused') "
            "RETURNING id"
        )
    )
    await db.commit()
    maker = create_sessionmaker(db_engine)

    async def attempt():
        async with maker() as session:
            try:
                return await save_runtime(session, DEFAULTS, admin)
            except AppError as exc:
                await session.rollback()
                return exc

    results = await asyncio.gather(attempt(), attempt())
    assert sum(isinstance(r, AppError) and r.status == 409 for r in results) == 1
    assert (await load_runtime(db)).revision == 1
    assert (
        await db.scalar(text("SELECT count(*) FROM audit_log WHERE action = 'sync.runtime.save'"))
        == 1
    )
