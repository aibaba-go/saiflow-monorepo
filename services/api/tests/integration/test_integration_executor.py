import asyncio
from datetime import UTC, datetime

import psycopg
import pytest
from sqlalchemy import select

from app.errors import AppError
from app.integration.query_config import QueryConfig
from app.integration.request import ParsedQuery
from app.integration.runtime import IntegrationRuntime
from app.models import SyncTarget
from tests.integration.sync_fixtures import SYNC_DB, SYNC_READER, SYNC_READER_PASSWORD, conninfo
from tests.integration.test_integration_publish import po_target as _po_target
from tests.integration.test_integration_publish import reader_case as _reader_case
from tests.integration.test_integration_publish import rule_case as _rule_case
from tests.integration.test_integration_publish import sync_admin as _sync_admin

pytestmark = pytest.mark.integration
po_target = _po_target
reader_case = _reader_case
rule_case = _rule_case
sync_admin = _sync_admin


@pytest.fixture
async def query_case(sync_conn, sync_db):
    await sync_conn.execute(
        "CREATE TABLE header (job_id text PRIMARY KEY, tenant_id bigint NOT NULL, "
        "doc_no text, synced_at timestamptz, amount numeric(14,2), flag boolean, payload json, "
        "internal text)"
    )
    await sync_conn.execute(
        "CREATE TABLE lines (job_id text NOT NULL, tenant_id bigint NOT NULL, "
        "row_no int NOT NULL, sku text, internal text, PRIMARY KEY(job_id,tenant_id,row_no))"
    )
    await sync_conn.execute(
        "INSERT INTO header VALUES "
        "('j1',1,'PO-1024','2026-12-01 00:00+07',1234.50,true,'{\"a\":[1]}','hidden'),"
        "('j2',2,'T2','2026-12-01 00:00+07',10,false,null,'hidden')"
    )
    await sync_conn.execute(
        "INSERT INTO lines VALUES "
        "('j1',1,2,'B','hidden'),('j1',1,1,'A','hidden'),"
        "('j1',2,99,'T2 foreign','hidden'),('j2',2,1,'T2','hidden')"
    )
    cfg = QueryConfig.model_validate(
        {
            "main": {
                "table": "header",
                "identity_columns": ["job_id"],
                "job_column": "job_id",
                "tenant_column": "tenant_id",
                "synced_at_column": "synced_at",
                "columns": [
                    {"column": c, "name": c} for c in ("doc_no", "amount", "flag", "payload")
                ]
                + [{"column": "internal", "name": "internal", "hidden": True}],
            },
            "children": [
                {
                    "table": "lines",
                    "name": "lines",
                    "shape": "array",
                    "link_column": "job_id",
                    "parent_column": "job_id",
                    "tenant_column": "tenant_id",
                    "order_columns": ["row_no"],
                    "columns": [{"column": c, "name": c} for c in ("row_no", "sku")],
                }
            ],
        }
    )
    reader = await psycopg.AsyncConnection.connect(
        **conninfo(sync_db, SYNC_DB, SYNC_READER, SYNC_READER_PASSWORD),
        autocommit=True,
        options="-c default_transaction_read_only=on -c statement_timeout=10000",
    )
    try:
        yield sync_conn, reader, cfg
    finally:
        await reader.close()


def query(**changes):
    return ParsedQuery(
        **{
            "rule_code": "R_00000001",
            "tenant_id": 1,
            "since": None,
            "page": 1,
            "page_size": 100,
            **changes,
        }
    )


async def run(case, *, q=None, cfg=None, rt=None, conn=None):
    from app.integration.executor import run_query

    _, reader, default = case
    return await run_query(
        conn or reader, "public", cfg or default, q or query(), rt or IntegrationRuntime()
    )


class TraceConnection:
    def __init__(self, conn, hook=None):
        self.conn, self.hook = conn, hook
        self.queries = []

    def __getattr__(self, name):
        return getattr(self.conn, name)

    async def execute(self, statement, *args, **kwargs):
        value = await self.conn.execute(statement, *args, **kwargs)
        text = statement.as_string(self.conn) if hasattr(statement, "as_string") else statement
        self.queries.append(text)
        if self.hook and 'FROM "public"."header"' in text:
            hook, self.hook = self.hook, None
            await hook()
        return value

    def cursor(self, *args, **kwargs):
        return TraceCursor(self.conn.cursor(*args, **kwargs), self)


class TraceCursor:
    def __init__(self, cursor, owner):
        self.cursor, self.owner = cursor, owner

    def __getattr__(self, name):
        return getattr(self.cursor, name)

    async def __aenter__(self):
        await self.cursor.__aenter__()
        return self

    async def __aexit__(self, *args):
        return await self.cursor.__aexit__(*args)

    async def execute(self, statement, *args, **kwargs):
        text = (
            statement.as_string(self.owner.conn) if hasattr(statement, "as_string") else statement
        )
        self.owner.queries.append(text)
        result = await self.cursor.execute(statement, *args, **kwargs)
        if self.owner.hook and 'FROM "public"."header"' in text:
            hook, self.owner.hook = self.owner.hook, None
            await hook()
        return result


async def test_header_and_two_lines_nested_once(query_case):
    result = await run(query_case)
    assert result.items == [
        {
            "doc_no": "PO-1024",
            "amount": "1234.50",
            "flag": True,
            "payload": {"a": [1]},
            "lines": [{"row_no": 1, "sku": "A"}, {"row_no": 2, "sku": "B"}],
        }
    ]
    assert result.has_more is False


async def test_empty_children_and_single_step_shapes(query_case):
    writer, _, cfg = query_case
    await writer.execute("DELETE FROM lines WHERE tenant_id=1")
    assert (await run(query_case)).items[0]["lines"] == []
    cfg.children[0].shape = "object"
    assert (await run(query_case)).items[0]["lines"] is None
    cfg.children = []
    assert "lines" not in (await run(query_case)).items[0]


async def test_shared_table_returns_both_rules_rows_for_tenant(query_case):
    writer, _, _ = query_case
    await writer.execute(
        "INSERT INTO header(job_id,tenant_id,doc_no) VALUES ('other-rule',1,'Other')"
    )
    result = await run(query_case)
    assert {item["doc_no"] for item in result.items} == {"PO-1024", "Other"}


async def test_shared_table_child_rows_stay_in_tenant(query_case):
    result = await run(query_case)
    assert all("T2" not in str(item) for item in result.items)
    other = await run(query_case, q=query(tenant_id=2))
    assert other.items[0]["doc_no"] == "T2"
    assert other.items[0]["lines"] == [{"row_no": 1, "sku": "T2"}]


async def test_missing_tenant_column_returns_403_without_query(query_case):
    _, reader, cfg = query_case
    cfg.main.tenant_column = None
    traced = TraceConnection(reader)
    with pytest.raises(AppError) as exc:
        await run(query_case, conn=traced)
    assert exc.value.status == 403 and traced.queries == []


async def test_sql_step_only_configured_tables_returned(query_case):
    writer, _, cfg = query_case
    await writer.execute("CREATE TABLE unrelated (secret text)")
    await writer.execute("INSERT INTO unrelated VALUES ('UNRELATED_DATA')")
    cfg.children = []
    assert "UNRELATED_DATA" not in str((await run(query_case)).items)


async def test_no_synced_at_column(query_case):
    _, reader, cfg = query_case
    cfg.main.synced_at_column = None
    assert len((await run(query_case)).items) == 1
    traced = TraceConnection(reader)
    with pytest.raises(AppError) as exc:
        await run(query_case, q=query(since=datetime.now(UTC)), conn=traced)
    assert exc.value.status == 400 and traced.queries == []


async def test_since_threshold_inclusive(query_case):
    writer, _, _ = query_case
    await writer.execute(
        "INSERT INTO header(job_id,tenant_id,doc_no,synced_at) VALUES "
        "('earlier',1,'Earlier','2026-11-30 23:59+07'),"
        "('later',1,'Later','2026-12-01 00:01+07')"
    )
    result = await run(query_case, q=query(since=datetime(2026, 11, 30, 17, tzinfo=UTC)))
    assert [item["doc_no"] for item in result.items] == ["PO-1024", "Later"]


async def test_101_documents_two_pages(query_case):
    writer, _, _ = query_case
    await writer.execute(
        "INSERT INTO header(job_id,tenant_id,doc_no,synced_at) "
        "SELECT 'job-'||n,1,'PO-'||n,'2026-12-01 00:00+07'::timestamptz "
        "FROM generate_series(1,100) n"
    )
    first, second = await run(query_case), await run(query_case, q=query(page=2))
    assert len(first.items) == 100 and first.has_more
    assert len(second.items) == 1 and not second.has_more
    assert not {i["doc_no"] for i in first.items} & {i["doc_no"] for i in second.items}
    full = first.items + second.items
    assert next(i for i in full if i["doc_no"] == "PO-1024")["lines"] == [
        {"row_no": 1, "sku": "A"},
        {"row_no": 2, "sku": "B"},
    ]


async def test_page_past_end_is_empty(query_case):
    result = await run(query_case, q=query(page=100))
    assert result.items == [] and not result.has_more


async def test_concurrent_sync_does_not_mix_versions_in_one_response(query_case):
    writer, reader, _ = query_case

    async def replace():
        async with writer.transaction():
            await writer.execute("UPDATE header SET doc_no='New' WHERE job_id='j1'")
            await writer.execute("UPDATE lines SET sku='New' WHERE job_id='j1' AND tenant_id=1")

    result = await run(query_case, conn=TraceConnection(reader, replace))
    assert result.items[0]["doc_no"] == "PO-1024"
    assert [i["sku"] for i in result.items[0]["lines"]] == ["A", "B"]
    assert (await run(query_case)).items[0]["doc_no"] == "New"


async def test_child_rows_over_limit_returns_413(query_case):
    _, reader, _ = query_case
    traced = TraceConnection(reader)
    with pytest.raises(AppError) as exc:
        await run(query_case, rt=IntegrationRuntime(max_child_rows_per_document=1), conn=traced)
    assert exc.value.status == 413
    assert any('"lines"' in q and "LIMIT" in q for q in traced.queries)


async def test_response_byte_limit_is_not_silent_truncation(query_case):
    writer, _, _ = query_case
    await writer.execute("UPDATE header SET doc_no=repeat('x',120000) WHERE tenant_id=1")
    with pytest.raises(AppError) as exc:
        await run(query_case, rt=IntegrationRuntime(max_response_bytes=100000))
    assert exc.value.status == 413


async def test_statement_timeout_returns_504_and_connection_recovers(query_case):
    writer, reader, _ = query_case
    await reader.execute("SET statement_timeout=100")
    async with writer.transaction():
        await writer.execute("LOCK TABLE header IN ACCESS EXCLUSIVE MODE")
        with pytest.raises(AppError) as exc:
            await run(query_case)
        assert exc.value.status == 504
    assert await (await reader.execute("SELECT 1")).fetchone() == (1,)


async def test_dropped_column_returns_config_stale(query_case):
    writer, _, _ = query_case
    await writer.execute("ALTER TABLE header DROP COLUMN doc_no")
    with pytest.raises(AppError) as exc:
        await run(query_case)
    assert exc.value.status == 503 and exc.value.code == "integration_config_stale"


async def test_object_child_with_two_rows_is_ambiguous(query_case):
    _, _, cfg = query_case
    cfg.children[0].shape = "object"
    with pytest.raises(AppError) as exc:
        await run(query_case)
    assert exc.value.status == 503 and exc.value.code == "integration_ambiguous_child"


async def test_lines_only_groups_without_fake_header(query_case):
    _, _, cfg = query_case
    cfg.main.table, cfg.main.mode = "lines", "LINE_GROUP"
    cfg.main.synced_at_column, cfg.main.columns = None, []
    cfg.children[0].tenant_column = None
    result = await run(query_case)
    assert result.items == [
        {"job_id": "j1", "lines": [{"row_no": 1, "sku": "A"}, {"row_no": 2, "sku": "B"}]}
    ]


async def test_pool_exhausted_returns_503(reader_case, db, api):
    from app.integration.pools import ReaderPools

    target = await db.scalar(select(SyncTarget))
    pools = ReaderPools()
    rt = IntegrationRuntime(pool_max_per_target=1, pool_wait_seconds=1)
    try:
        async with pools.connection(api.app.state.settings, target, rt) as conn:
            with pytest.raises(AppError) as exc:
                async with pools.connection(api.app.state.settings, target, rt):
                    pytest.fail("Exhausted pool must not create an extra connection")
            assert exc.value.status == 503
            assert await (await conn.execute("SHOW default_transaction_read_only")).fetchone() == (
                "on",
            )
        async with pools.connection(api.app.state.settings, target, rt) as conn:
            assert await (await conn.execute("SELECT 1")).fetchone() == (1,)
    finally:
        await pools.close_all()


async def test_pool_runtime_change_and_cancel_discard_connection(reader_case, db, api):
    from app.integration.pools import ReaderPools

    target = await db.scalar(select(SyncTarget))
    pools = ReaderPools()
    settings = api.app.state.settings
    try:
        with pytest.raises(TimeoutError):
            async with pools.connection(settings, target, IntegrationRuntime()):
                async with asyncio.timeout(0.01):
                    await asyncio.Event().wait()
        async with pools.connection(
            settings, target, IntegrationRuntime(query_timeout_seconds=1)
        ) as conn:
            assert await (await conn.execute("SHOW statement_timeout")).fetchone() == ("1s",)
    finally:
        await pools.close_all()
