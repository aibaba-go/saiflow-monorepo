"""AC-FR-ENTRY-010-01: a sync writer reaches only its own sync database, with DML only."""

import psycopg
import pytest
from psycopg import errors

from tests.integration.sync_fixtures import (
    SYNC_DB,
    SYNC_DB_B,
    SYNC_PASSWORD,
    SYNC_USER,
    conninfo,
    ensure_sync_db,
)

pytestmark = pytest.mark.integration


def _writer(settings, dbname: str):
    return psycopg.AsyncConnection.connect(
        **conninfo(settings, dbname, SYNC_USER, SYNC_PASSWORD), autocommit=True
    )


async def test_writer_cannot_connect_business_db(sync_db, migrated_db):
    with pytest.raises(psycopg.OperationalError) as info:
        await _writer(sync_db, migrated_db.db_name)
    assert "permission denied for database" in str(info.value)


async def test_writer_cannot_connect_other_sync_db(sync_db):
    with pytest.raises(psycopg.OperationalError) as info:
        await _writer(sync_db, SYNC_DB_B)
    assert "permission denied for database" in str(info.value)


async def test_writer_cannot_create_table(sync_db):
    async with await _writer(sync_db, SYNC_DB) as conn:
        with pytest.raises(errors.InsufficientPrivilege):
            await conn.execute("CREATE TABLE x (a int)")


async def test_writer_can_create_temp_table_and_dml(sync_db, sync_conn):
    await sync_conn.execute("CREATE TABLE public.t (a int)")
    async with await _writer(sync_db, SYNC_DB) as conn:
        await conn.execute("INSERT INTO t (a) VALUES (1)")
        await conn.execute("UPDATE t SET a = 2")
        assert (await (await conn.execute("SELECT a FROM t")).fetchone())[0] == 2
        await conn.execute("DELETE FROM t")
        await conn.execute("CREATE TEMP TABLE scratch (a int)")
        await conn.execute("INSERT INTO scratch VALUES (1)")


async def test_reader_cannot_write_or_ddl(sync_db, sync_conn):
    await sync_conn.execute("CREATE TABLE public.reader_test (a int)")
    await sync_conn.execute("INSERT INTO public.reader_test VALUES (1)")
    async with await psycopg.AsyncConnection.connect(
        **conninfo(sync_db, SYNC_DB, "saiflow_sync_test_reader", "local-reader"),
        autocommit=True,
    ) as conn:
        assert (await (await conn.execute("SELECT a FROM reader_test")).fetchone()) == (1,)
        await conn.execute("SET default_transaction_read_only = off")
        for statement in (
            "INSERT INTO reader_test VALUES (2)",
            "DELETE FROM reader_test",
            "CREATE TABLE reader_ddl (a int)",
            "CREATE TEMP TABLE reader_temp (a int)",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                await conn.execute(statement)


async def test_reader_cannot_connect_business_db(sync_db):
    with pytest.raises(psycopg.OperationalError) as info:
        await psycopg.AsyncConnection.connect(
            **conninfo(sync_db, sync_db.db_name, "saiflow_sync_test_reader", "local-reader"),
            autocommit=True,
        )
    assert "permission denied for database" in str(info.value)


async def test_reader_cannot_connect_other_sync_db(sync_db):
    with pytest.raises(psycopg.OperationalError) as info:
        await psycopg.AsyncConnection.connect(
            **conninfo(sync_db, SYNC_DB_B, "saiflow_sync_test_reader", "local-reader"),
            autocommit=True,
        )
    assert "permission denied for database" in str(info.value)


async def test_ensure_sync_db_is_idempotent(migrated_db):
    await ensure_sync_db(migrated_db, SYNC_DB, SYNC_USER, SYNC_PASSWORD)
    await ensure_sync_db(migrated_db, SYNC_DB, SYNC_USER, SYNC_PASSWORD)
