import pytest
from sqlalchemy import text

from app.db import SCHEMA, Base

pytestmark = pytest.mark.integration
TABLES = {
    "integration_consumptions",
    "integration_consumption_attempts",
    "integration_consumption_changes",
}


async def test_processing_schema_and_runtime_permissions(db):
    names = set(
        (
            await db.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname=:s"), {"s": SCHEMA}
            )
        ).scalars()
    )
    assert TABLES <= names
    assert all(f"{SCHEMA}.{name}" in Base.metadata.tables for name in TABLES)
    assert await db.scalar(text("SELECT version_num FROM alembic_version")) == "0033"
    for role in ("saiflow_v3_app", "saiflow_v3_query"):
        for name in TABLES:
            for privilege in ("SELECT", "INSERT"):
                assert await db.scalar(
                    text("SELECT has_table_privilege(:r, :t, :p)"),
                    {"r": role, "t": f"{SCHEMA}.{name}", "p": privilege},
                )
            for privilege in ("DELETE", "TRUNCATE"):
                assert not await db.scalar(
                    text("SELECT has_table_privilege(:r, :t, :p)"),
                    {"r": role, "t": f"{SCHEMA}.{name}", "p": privilege},
                )
        assert not await db.scalar(
            text("SELECT has_table_privilege(:r, :t, 'UPDATE')"),
            {"r": role, "t": f"{SCHEMA}.integration_consumption_changes"},
        )
    assert not await db.scalar(
        text("SELECT has_table_privilege('saiflow_v3_query', 'saiflow_v3.sync_rules', 'UPDATE')")
    )
