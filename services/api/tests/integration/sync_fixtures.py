"""Sync databases on the test cluster (FR-ENTRY-010).

Mirrors scripts/deploy/sync-db.sql (CI has no psql): change one, change the other.
"""

import psycopg
import pytest
from psycopg import sql

from tests.db_target_guard import check_settings

SYNC_DB = "saiflow_sync_test"
SYNC_DB_B = "saiflow_sync_test_b"
SYNC_USER = "saiflow_sync_test_writer"
SYNC_USER_B = "saiflow_sync_test_writer_b"
SYNC_PASSWORD = "local-sync"
SYNC_READER = "saiflow_sync_test_reader"
SYNC_READER_B = "saiflow_sync_test_b_reader"
SYNC_READER_PASSWORD = "local-reader"
BUSINESS_ROLES = ("saiflow_v3_app", "saiflow_v3_reporter", "saiflow_v3_query")


def conninfo(settings, dbname: str, user: str | None = None, password: str | None = None):
    return {
        "host": settings.db_host,
        "port": settings.db_port,
        "dbname": dbname,
        "user": user or settings.db_user,
        "password": password if user else settings.db_password.get_secret_value(),
        "connect_timeout": 5,
    }


async def ensure_sync_db(settings, db: str, user: str, password: str) -> None:
    check_settings(settings)  # NFR-DEV-003: roles and grants are cluster-wide
    async with await psycopg.AsyncConnection.connect(
        **conninfo(settings, settings.db_name), autocommit=True
    ) as conn:
        role, database = sql.Identifier(user), sql.Identifier(db)
        reader_name = SYNC_READER if db == SYNC_DB else SYNC_READER_B
        reader = sql.Identifier(reader_name)
        if not await (
            await conn.execute("select 1 from pg_roles where rolname = %s", (reader_name,))
        ).fetchone():
            await conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(reader))
        await conn.execute(
            sql.SQL(
                "ALTER ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                "NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 12"
            ).format(reader, sql.Literal(SYNC_READER_PASSWORD))
        )
        await conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(reader)
        )
        await conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '15s'").format(reader))
        await conn.execute(sql.SQL("ALTER ROLE {} SET lock_timeout = '1s'").format(reader))
        if not await (
            await conn.execute("select 1 from pg_roles where rolname = %s", (user,))
        ).fetchone():
            await conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
        await conn.execute(
            sql.SQL(
                "ALTER ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 17"
            ).format(role, sql.Literal(password))
        )
        if not await (
            await conn.execute("select 1 from pg_database where datname = %s", (db,))
        ).fetchone():
            await conn.execute(sql.SQL("CREATE DATABASE {}").format(database))
        await conn.execute(
            sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(database)
        )
        await conn.execute(
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(database, role)
        )
        await conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(database, reader))
        await conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, reader))
        await conn.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(
                sql.Identifier(settings.db_name), reader
            )
        )
        # db-roles.sql: only the named accounts may connect to the business database
        business = sql.Identifier(settings.db_name)
        await conn.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(business))
        for name in BUSINESS_ROLES:
            await conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(business, sql.Identifier(name))
            )
    async with await psycopg.AsyncConnection.connect(
        **conninfo(settings, db), autocommit=True
    ) as conn:
        owner = sql.Identifier(settings.db_user)
        for statement in (
            "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
            "GRANT USAGE ON SCHEMA public TO {role}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}",
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            "GRANT USAGE, SELECT ON SEQUENCES TO {role}",
        ):
            await conn.execute(sql.SQL(statement).format(role=role, owner=owner))
        for statement in (
            "REVOKE ALL ON SCHEMA public FROM {reader}",
            "GRANT USAGE ON SCHEMA public TO {reader}",
            "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {reader}",
            "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {reader}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA public TO {reader}",
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            "REVOKE ALL ON TABLES FROM {reader}",
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            "GRANT SELECT ON TABLES TO {reader}",
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            "REVOKE ALL ON SEQUENCES FROM {reader}",
        ):
            await conn.execute(sql.SQL(statement).format(reader=reader, owner=owner))


@pytest.fixture(scope="session")
def sync_db(migrated_db):
    import asyncio

    for db, user in ((SYNC_DB, SYNC_USER), (SYNC_DB_B, SYNC_USER_B)):
        # psycopg async cannot run on the Windows proactor loop
        asyncio.run(
            ensure_sync_db(migrated_db, db, user, SYNC_PASSWORD),
            loop_factory=asyncio.SelectorEventLoop,
        )
    return migrated_db


@pytest.fixture
async def sync_conn(sync_db):
    """Superuser connection to SYNC_DB; every table in public is dropped afterwards."""
    conn = await psycopg.AsyncConnection.connect(**conninfo(sync_db, SYNC_DB), autocommit=True)
    try:
        yield conn
    finally:
        rows = await (
            await conn.execute("select tablename from pg_tables where schemaname = 'public'")
        ).fetchall()
        for (name,) in rows:
            await conn.execute(
                sql.SQL("DROP TABLE IF EXISTS public.{} CASCADE").format(sql.Identifier(name))
            )
        await conn.close()
