import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import create_sessionmaker
from tests.integration.db_fixtures import _migration
from tests.integration.test_sync_schema import graph  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
async def record_scope(db, graph):  # noqa: F811
    app_id = await db.scalar(
        text(
            "INSERT INTO integration_apps "
            "(appid,name,secret_cipher,created_by_admin_id,updated_by_admin_id) "
            "SELECT 'consumption-app','Consumption','cipher',id,id "
            "FROM admin_accounts LIMIT 1 RETURNING id"
        )
    )
    await db.commit()
    return app_id, graph["t"], graph["r"], "R_CONSUME"


async def test_record_scope_version_unique(db_engine, record_scope):
    from app.integration.consumption_types import ConsumptionScope
    from app.repositories.integration_consumption_repo import (
        find_versions,
        get_record,
        insert_record,
    )

    scope = ConsumptionScope(*record_scope)
    factory = create_sessionmaker(db_engine)

    async def issue(limit):
        async with factory() as session:
            row = await insert_record(session, uuid4(), scope, "a" * 64, "b" * 64, "cipher", limit)
            await session.commit()
            return row

    first, repeated = await asyncio.gather(issue(3), issue(3))
    assert first.id == repeated.id
    assert (first.retry_count, first.retry_limit) == (0, 3)
    async with factory() as session:
        row = await insert_record(session, uuid4(), scope, "a" * 64, "b" * 64, "other", 9)
        assert row.id == first.id and row.retry_limit == 3 and row.identity_cipher == "cipher"
        other = await insert_record(
            session,
            uuid4(),
            ConsumptionScope(*record_scope[:3], "R_OTHER"),
            "a" * 64,
            "b" * 64,
            "cipher",
            3,
        )
        assert other.id != first.id
        assert (await get_record(session, first.id, lock=True)).id == first.id
        found = await find_versions(session, scope, [("a" * 64, "b" * 64)])
        assert list(found) == [("a" * 64, "b" * 64)]
        await session.commit()


async def test_change_hash_chain_detects_tampering(db, record_scope):
    from app.integration.consumption_types import ConsumptionScope, ConsumptionSnapshot
    from app.repositories.integration_consumption_repo import (
        append_change,
        change_digest,
        insert_record,
    )

    row = await insert_record(
        db, uuid4(), ConsumptionScope(*record_scope), "a" * 64, "b" * 64, "cipher", 3
    )
    first = await append_change(db, row, "application", str(row.app_id), "ISSUED", None, None)
    before = ConsumptionSnapshot("PENDING", 0, "NONE")
    row.status, row.revision = "SUCCEEDED", 2
    second = await append_change(
        db, row, "application", str(row.app_id), "RESULT_SUCCESS", before, None
    )
    assert first.prev_hash == bytes(32) and second.prev_hash == first.hash
    assert first.hash != second.hash
    original = second.hash
    second.after_retry_count = 1
    assert change_digest(second) != original
    await db.rollback()


async def test_attempt_outcome_and_changes_append_only(db, app_role_db, record_scope):
    from app.integration.consumption_types import ConsumptionScope
    from app.models import IntegrationConsumptionAttempt
    from app.repositories.integration_consumption_repo import append_change, insert_record

    row = await insert_record(
        db, uuid4(), ConsumptionScope(*record_scope), "a" * 64, "b" * 64, "cipher", 3
    )
    attempt = IntegrationConsumptionAttempt(id=uuid4(), record_id=row.id, number=0)
    db.add(attempt)
    await db.flush()
    await append_change(db, row, "system", None, "ISSUED", None, attempt.id)
    await db.commit()
    await app_role_db.execute(
        text(
            "UPDATE integration_consumption_attempts SET outcome='FAILURE',reported_at=:at,"
            "error_code='CLIENT_PROCESSING_FAILED' WHERE id=:id"
        ),
        {"at": datetime.now(UTC), "id": attempt.id},
    )
    await app_role_db.commit()
    for statement in (
        "UPDATE integration_consumption_attempts SET outcome='SUCCESS'",
        "UPDATE integration_consumption_attempts SET number=1",
        "DELETE FROM integration_consumptions",
        "TRUNCATE integration_consumption_attempts",
        "UPDATE integration_consumption_changes SET after_status='DELETED'",
        "DELETE FROM integration_consumption_changes",
        "TRUNCATE integration_consumption_changes",
    ):
        with pytest.raises(DBAPIError):
            await app_role_db.execute(text(statement))
        await app_role_db.rollback()


async def test_counter_constraints_and_rule_delete_preserve_record(db, record_scope):
    from app.integration.consumption_types import ConsumptionScope
    from app.repositories.integration_consumption_repo import insert_record

    await insert_record(
        db, uuid4(), ConsumptionScope(*record_scope), "a" * 64, "b" * 64, "cipher", 3
    )
    await db.commit()
    for statement in (
        "UPDATE integration_consumptions SET retry_count=4",
        "UPDATE integration_consumptions SET retry_limit=-1",
        "UPDATE integration_consumptions SET note_code='free-text'",
        "UPDATE integration_consumptions SET status='RESET'",
    ):
        with pytest.raises(IntegrityError):
            await db.execute(text(statement))
        await db.rollback()
    await db.execute(
        text("DELETE FROM sync_rule_versions WHERE rule_id=:id"), {"id": record_scope[2]}
    )
    await db.execute(text("DELETE FROM sync_rules WHERE id=:id"), {"id": record_scope[2]})
    stored = (
        await db.execute(
            text("SELECT rule_id,rule_code,identity_cipher FROM integration_consumptions")
        )
    ).one()
    assert stored == (None, "R_CONSUME", "cipher")


async def test_new_migration_chain_and_safe_roundtrip(db_engine, db, record_scope):
    from app.integration.consumption_types import ConsumptionScope
    from app.repositories.integration_consumption_repo import insert_record

    migration = _migration("0032_integration_consumption.py")
    assert migration.down_revision == "0031"
    row = await insert_record(
        db, uuid4(), ConsumptionScope(*record_scope), "a" * 64, "b" * 64, "cipher", 3
    )
    row.status = "DELETED"
    await db.commit()

    def downgrade(conn):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        migration.op = Operations(MigrationContext.configure(conn))
        migration.downgrade()

    with pytest.raises(RuntimeError, match="cannot downgrade populated"):
        async with db_engine.begin() as conn:
            await conn.run_sync(downgrade)
    assert await db.scalar(text("SELECT status FROM integration_consumptions")) == "DELETED"
