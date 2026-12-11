import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import SCHEMA, Base, create_engine, create_sessionmaker
from tests.integration.db_fixtures import _migration
from tests.integration.test_sync_schema import graph  # noqa: F401

pytestmark = pytest.mark.integration
TABLES = {
    "sync_rule_codes",
    "integration_apps",
    "integration_app_grants",
    "integration_query_logs",
    "integration_rate_windows",
    "integration_leases",
    "integration_nodes",
}


async def test_upgrade_creates_integration_tables(db):
    names = set(
        (
            await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='saiflow_v3'"))
        ).scalars()
    )
    assert TABLES <= names
    for name, expected in {
        "sync_rules": {"api_published", "rule_code", "query_config"},
        "sync_targets": {"reader_username", "reader_password_cipher"},
    }.items():
        columns = set(
            (
                await db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema=:s AND table_name=:n"
                    ),
                    {"s": SCHEMA, "n": name},
                )
            ).scalars()
        )
        assert expected <= columns
    for name in TABLES:
        assert f"{SCHEMA}.{name}" in Base.metadata.tables


async def test_query_role_cannot_write_business_tables(db, migrated_db):
    assert await db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='saiflow_v3_query'"))
    settings = migrated_db.model_copy(
        update={"db_user": "saiflow_v3_query", "db_password": SecretStr("local-query")}
    )
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as query:
            await query.execute(text("SELECT appid FROM integration_apps"))
            await query.execute(
                text(
                    "INSERT INTO integration_query_logs "
                    "(request_id, replica, duration_ms, status_code) "
                    "VALUES ('test-request', 'query-1', 1, 401)"
                )
            )
            await query.commit()
            for statement in (
                "UPDATE sync_rules SET api_published=true",
                "DELETE FROM ocr_jobs",
                "DELETE FROM integration_apps",
            ):
                with pytest.raises(DBAPIError):
                    await query.execute(text(statement))
                await query.rollback()
    finally:
        await engine.dispose()


async def test_rule_code_survives_rule_delete(db, graph):  # noqa: F811
    await db.execute(
        text("INSERT INTO sync_rule_codes (code, rule_id) VALUES ('R_ABCDEFGH', :r)"), graph
    )
    await db.execute(text("DELETE FROM sync_rule_versions WHERE rule_id=:r"), graph)
    await db.execute(text("DELETE FROM sync_rules WHERE id=:r"), graph)
    assert (
        await db.execute(text("SELECT code, rule_id FROM sync_rule_codes WHERE code='R_ABCDEFGH'"))
    ).one() == ("R_ABCDEFGH", None)


async def test_downgrade_roundtrip(db_engine):
    migration = _migration("0029_sync_query_api.py")
    consumption = _migration("0032_integration_consumption.py")

    def exercise(conn):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        migration.op = consumption.op = Operations(MigrationContext.configure(conn))
        consumption.downgrade()
        migration.downgrade()
        assert conn.scalar(text("SELECT to_regclass('saiflow_v3.integration_apps')")) is None
        migration.upgrade()
        assert conn.scalar(text("SELECT to_regclass('saiflow_v3.integration_apps')")) is not None
        consumption.upgrade()

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)
