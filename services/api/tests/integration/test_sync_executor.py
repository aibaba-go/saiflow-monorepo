from decimal import Decimal

import psycopg
import pytest

from app.sync.catalog import read_tables
from app.sync.rule_config import RuleConfig
from app.sync.sources import REVOKE_SYS_VARS
from tests.integration.sync_fixtures import SYNC_DB, SYNC_PASSWORD, SYNC_USER, conninfo
from tests.unit.sync.helpers import (
    SQL_HEADER,
    SQL_HEADER_DELETE,
    SQL_LINES,
    SQL_LINES_DELETE,
    po_config,
    po_context,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def po_target(sync_conn):
    await sync_conn.execute(
        "CREATE TABLE po_header (saiflow_job_id text PRIMARY KEY, tenant_id bigint NOT NULL, "
        "po_no varchar(50) NOT NULL, order_date date, vendor varchar(200), "
        "total_amount numeric(14,2), pay_status char(1), official_at timestamptz NOT NULL, "
        "erp_status text)"
    )
    await sync_conn.execute(
        "CREATE TABLE po_lines (saiflow_job_id text NOT NULL REFERENCES po_header, "
        "row_no int NOT NULL, po_no varchar(50), sku varchar(50) NOT NULL, "
        "qty numeric(12,3) CHECK (qty >= 0), unit_price numeric(14,2), "
        "PRIMARY KEY (saiflow_job_id, row_no))"
    )
    return sync_conn, await read_tables(sync_conn, "public")


def config(mode="FIELDS", *, write="UPSERT"):
    data = po_config()
    for step, insert, delete in zip(
        data["steps"],
        [SQL_HEADER, SQL_LINES],
        [SQL_HEADER_DELETE, SQL_LINES_DELETE],
        strict=True,
    ):
        step["write"] = write
        if mode == "SQL":
            step["mode"] = mode
            step["sql"] = {"write": insert, "delete": delete}
    return RuleConfig.model_validate(data)


async def count(conn, table):
    from psycopg import sql

    return (
        await (
            await conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
        ).fetchone()
    )[0]


async def test_header_and_lines_written(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    result = await write_job(conn, config(), po_context(), tables, "public")
    assert [(r.key, r.written) for r in result] == [("header", 1), ("lines", 2)]
    header = await (await conn.execute("SELECT po_no, vendor FROM po_header")).fetchone()
    assert header == ("PO-0012", "ACME / HQ")
    assert await (await conn.execute("SELECT row_no FROM po_lines ORDER BY row_no")).fetchall() == [
        (1,),
        (2,),
    ]


async def test_removing_multiple_attempted_versions_is_atomic(po_target):
    from app.sync.executor import StepFailure, remove_job, write_job

    conn, tables = po_target
    ctx = po_context()
    original = config()
    await write_job(conn, original, ctx, tables, "public")
    broken = original.model_copy(deep=True)
    broken.steps[1].table = "missing_lines"
    identity = {key: ctx.sys[key] for key in REVOKE_SYS_VARS}
    with pytest.raises(StepFailure):
        await remove_job(conn, broken, identity, tables, "public", prior=[(original, identity)])
    assert await count(conn, "po_header") == 1 and await count(conn, "po_lines") == 2


async def test_second_step_failure_rolls_back(po_target):
    from app.sync.executor import StepFailure, write_job

    conn, tables = po_target
    ctx = po_context(goods=[{"sku": "A", "qty": "1"}, {"sku": "B", "qty": "-1"}])
    with pytest.raises(StepFailure) as error:
        await write_job(conn, config(), ctx, tables, "public")
    assert error.value.step == "lines" and error.value.sqlstate == "23514"
    assert await count(conn, "po_header") == await count(conn, "po_lines") == 0


async def test_upsert_keeps_downstream_column(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    await write_job(conn, config(), po_context(), tables, "public")
    await conn.execute("UPDATE po_header SET erp_status = 'DONE'")
    await write_job(conn, config(), po_context(po_no="PO-0013"), tables, "public")
    assert await (await conn.execute("SELECT po_no, erp_status FROM po_header")).fetchone() == (
        "PO-0013",
        "DONE",
    )


async def test_upsert_lines_deletes_extra_rows(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    three = [{"sku": key, "qty": "1"} for key in ("A", "B", "C")]
    await write_job(conn, config(), po_context(goods=three), tables, "public")
    result = await write_job(conn, config(), po_context(), tables, "public")
    assert result[1].deleted == 1
    rows = await (await conn.execute("SELECT row_no, sku FROM po_lines ORDER BY row_no")).fetchall()
    assert rows == [(1, "A"), (2, "B")]


async def test_sql_param_injection_saved_verbatim(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    data = po_config()
    data["steps"] = [
        {
            "key": "header",
            "table": "po_header",
            "mode": "SQL",
            "sql": {
                "write": "INSERT INTO po_header(saiflow_job_id, tenant_id, po_no, official_at) "
                "VALUES (:sys.job_id, :sys.tenant_id|int, :header.po_no, "
                ":sys.official_at|timestamp)",
                "delete": "DELETE FROM po_header WHERE saiflow_job_id = :sys.job_id",
            },
        }
    ]
    malicious = "x'); DROP TABLE po_header; --"
    await write_job(
        conn, RuleConfig.model_validate(data), po_context(po_no=malicious), tables, "public"
    )
    assert await (await conn.execute("SELECT po_no FROM po_header")).fetchone() == (malicious,)


async def test_sql_detail_view(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    await write_job(conn, config("SQL"), po_context(), tables, "public")
    assert await count(conn, "po_lines") == 2
    assert await (await conn.execute("SELECT qty FROM po_lines WHERE row_no = 1")).fetchone() == (
        Decimal("1200"),
    )


async def test_sql_header_view_and_no_src_objects_left(po_target, sync_db):
    from app.sync.executor import write_job

    conn, tables = po_target
    await write_job(conn, config("SQL"), po_context(), tables, "public")
    row = await (await conn.execute("SELECT po_no, order_date::text FROM po_header")).fetchone()
    assert row == ("PO-0012", "2024-03-15")
    query = "SELECT count(*) FROM pg_class WHERE relname LIKE 'src\\_%'"
    assert (await (await conn.execute(query)).fetchone())[0] == 0
    async with await psycopg.AsyncConnection.connect(
        **conninfo(sync_db, SYNC_DB),
        autocommit=True,
    ) as fresh:
        assert (await (await fresh.execute(query)).fetchone())[0] == 0


@pytest.mark.parametrize("mode", ["FIELDS", "SQL"])
async def test_remove_job_sql_and_fields(po_target, mode):
    from app.sync.executor import remove_job, write_job

    conn, tables = po_target
    ctx = po_context()
    await write_job(conn, config(mode), ctx, tables, "public")
    results = await remove_job(
        conn,
        config(mode),
        {key: ctx.sys[key] for key in REVOKE_SYS_VARS},
        tables,
        "public",
    )
    assert [(r.key, r.deleted) for r in results] == [("header", 1), ("lines", 2)]
    assert await count(conn, "po_header") == await count(conn, "po_lines") == 0


@pytest.mark.parametrize("mode", ["FIELDS", "SQL"])
async def test_dry_run_rolls_back(po_target, mode):
    from app.sync.executor import write_job

    conn, tables = po_target
    results = await write_job(conn, config(mode), po_context(), tables, "public", dry_run=True)
    assert [r.written for r in results] == [1, 2]
    if mode == "SQL":
        assert results[0].sql and results[0].views
        detail = next(v for v in results[1].views if v["name"] == "src_items__goods")
        assert len(detail["rows"]) == 2
    else:
        assert results[0].preview_rows[0]["po_no"] == "PO-0012"
        assert len(results[1].preview_rows) == 2
    assert await count(conn, "po_header") == await count(conn, "po_lines") == 0


@pytest.mark.parametrize("mode", ["FIELDS", "SQL"])
async def test_empty_detail_table_writes_header_only(po_target, mode):
    from app.sync.executor import write_job

    conn, tables = po_target
    await write_job(conn, config(mode), po_context(goods=[]), tables, "public")
    assert await count(conn, "po_header") == 1 and await count(conn, "po_lines") == 0


async def test_dropped_target_column_fails_cleanly(po_target):
    from app.sync.executor import StepFailure, write_job

    conn, tables = po_target
    await conn.execute("ALTER TABLE po_header DROP COLUMN vendor")
    with pytest.raises(StepFailure) as error:
        await write_job(conn, config(), po_context(), tables, "public")
    assert (error.value.step, error.value.column, error.value.sqlstate) == (
        "header",
        "vendor",
        "42703",
    )
    assert await count(conn, "po_header") == 0


async def test_missing_source_into_not_null_column_fails_with_column(po_target):
    from app.sync.executor import StepFailure, write_job

    conn, tables = po_target
    with pytest.raises(StepFailure) as error:
        await write_job(conn, config(), po_context(drop_field="header.po_no"), tables, "public")
    assert (error.value.column, error.value.sqlstate) == ("po_no", "23502")
    assert await count(conn, "po_header") == 0


async def test_statement_timeout_applies(po_target):
    from app.sync.executor import StepFailure, write_job

    conn, tables = po_target
    rule = config("SQL")
    rule.steps = rule.steps[:1]
    rule.steps[0].sql.write = SQL_HEADER.rstrip(";") + " RETURNING pg_sleep(0.2)"
    await conn.execute("SET statement_timeout = 50")
    try:
        with pytest.raises(StepFailure) as error:
            await write_job(conn, rule, po_context(), tables, "public")
        assert error.value.sqlstate == "57014"
    finally:
        await conn.execute("SET statement_timeout = 0")
    assert await count(conn, "po_header") == 0


async def test_replacement_deletes_in_reverse_fk_order(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    rule = config(write="REPLACE")
    await write_job(conn, rule, po_context(), tables, "public")
    await write_job(conn, rule, po_context(po_no="PO-0013"), tables, "public")
    assert await count(conn, "po_header") == 1 and await count(conn, "po_lines") == 2


async def test_write_commits_after_catalog_query_on_non_autocommit_writer(po_target, sync_db):
    from app.sync.executor import write_job

    root, _ = po_target
    async with await psycopg.AsyncConnection.connect(
        **conninfo(sync_db, SYNC_DB, SYNC_USER, SYNC_PASSWORD),
        autocommit=False,
    ) as writer:
        tables = await read_tables(writer, "public")
        await write_job(writer, config("SQL"), po_context(), tables, "public")
        assert await count(root, "po_header") == 1
        assert await count(root, "po_lines") == 2


async def test_sql_source_conversion_error_keeps_step_and_row(po_target):
    from app.sync.executor import write_job
    from app.sync.render import RenderError

    conn, tables = po_target
    with pytest.raises(RenderError) as error:
        await write_job(
            conn,
            config("SQL"),
            po_context(goods=[{"sku": "A", "qty": "abc"}]),
            tables,
            "public",
        )
    assert (error.value.step, error.value.column, error.value.row_no) == ("lines", "qty", 1)
    assert error.value.raw == "abc"
    assert await count(conn, "po_header") == 0


async def test_reused_source_view_obeys_each_step_conversion_policy(po_target):
    from copy import deepcopy

    from app.sync.executor import write_job
    from app.sync.render import RenderError

    conn, tables = po_target
    rule = config("SQL")
    first = rule.steps[0]
    first.sql.on_type_error = "NULL"
    second = deepcopy(first)
    second.key = "strict_header"
    second.sql.on_type_error = "FAIL"
    rule.steps = [first, second]
    ctx = po_context()
    ctx.structured["header"]["order_date"] = "not-a-date"
    with pytest.raises(RenderError) as error:
        await write_job(conn, rule, ctx, tables, "public")
    assert error.value.step == "strict_header"
    assert await count(conn, "po_header") == 0


async def test_dry_run_limits_preview_rows(po_target):
    from app.sync.executor import write_job

    conn, tables = po_target
    ctx = po_context(goods=[{"sku": str(i), "qty": "1"} for i in range(55)])
    results = await write_job(conn, config(), ctx, tables, "public", dry_run=True)
    assert results[1].written == 55 and len(results[1].preview_rows) == 50
    assert await count(conn, "po_lines") == 0
