from dataclasses import dataclass
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.errors import AppError
from app.integration.encode import dumps, encode_value
from app.integration.query_config import QueryConfig, validate_query_config
from app.integration.request import ParsedQuery
from app.sync.catalog import TableInfo, read_tables


@dataclass
class QueryPage:
    items: list[dict]
    has_more: bool


def _error(status: int, code: str) -> AppError:
    return AppError(status, "integration_" + code, "error.integration_" + code)


def _output(row, columns, tz):
    return {c.name: encode_value(row[c.column], tz) for c in columns if not c.hidden}


def _size(payload) -> int:
    try:
        return len(dumps(payload))
    except (ValueError, TypeError, OverflowError):
        raise _error(503, "unavailable") from None


def _child_order(table: TableInfo, child):
    key = next(
        (list(key) for key in table.uniques if all(not table.columns[c].nullable for c in key)), []
    )
    fields = list(
        dict.fromkeys(
            [child.link_column]
            + child.order_columns
            + (key or [c.column for c in child.columns if not c.hidden])
        )
    )
    terms = []
    sortable = {
        "text",
        "varchar",
        "bpchar",
        "int2",
        "int4",
        "int8",
        "numeric",
        "float4",
        "float8",
        "bool",
        "date",
        "time",
        "timetz",
        "timestamp",
        "timestamptz",
        "uuid",
        "jsonb",
    }
    for name in fields:
        term = sql.Identifier(name)
        if table.columns[name].udt_name not in sortable:
            term = sql.SQL("{}::text").format(term)
        terms.append(term)
    return sql.SQL(", ").join(terms)


async def _read_page(conn, schema, cfg, q, rt):
    main = cfg.main
    async with conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        timezone = await (await conn.execute("SELECT current_setting('TimeZone')")).fetchone()
        tz = ZoneInfo(timezone[0])
        tables = await read_tables(conn, schema)
        if any(i.severity == "error" for i in validate_query_config(cfg, tables)):
            raise _error(503, "config_stale")
        params = {"t": str(q.tenant_id), "n": q.page_size + 1, "o": (q.page - 1) * q.page_size}
        where = sql.SQL("{} = %(t)s").format(sql.Identifier(main.tenant_column))
        time_column = sql.Identifier(main.synced_at_column) if main.synced_at_column else None
        order = [sql.Identifier(c) for c in main.identity_columns]
        if main.mode == "DOCUMENT":
            names = list(
                dict.fromkeys(
                    [c.column for c in main.columns if not c.hidden]
                    + main.identity_columns
                    + [child.parent_column for child in cfg.children]
                )
            )
            selection = sql.SQL(", ").join(map(sql.Identifier, names))
            grouping = sql.SQL("")
            if time_column:
                order.insert(0, time_column)
                if q.since is not None:
                    where += sql.SQL(" AND {} >= %(since)s").format(time_column)
                    params["since"] = q.since
        else:
            names = main.identity_columns
            selection = sql.SQL(", ").join(map(sql.Identifier, names))
            grouping = sql.SQL(" GROUP BY {}").format(selection)
            if time_column:
                order.insert(0, sql.SQL("max({})").format(time_column))
                if q.since is not None:
                    grouping += sql.SQL(" HAVING max({}) >= %(since)s").format(time_column)
                    params["since"] = q.since
        statement = sql.SQL(
            "SELECT {} FROM {} WHERE {}{} ORDER BY {} LIMIT %(n)s OFFSET %(o)s"
        ).format(
            selection,
            sql.Identifier(schema, main.table),
            where,
            grouping,
            sql.SQL(", ").join(order),
        )
        rows, items = [], []
        size = 2
        async with conn.cursor(name="main_" + uuid4().hex, row_factory=dict_row) as cursor:
            await cursor.execute(statement, params)
            while len(rows) <= q.page_size:
                row = await cursor.fetchone()
                if row is None:
                    break
                rows.append(row)
                if len(rows) <= q.page_size:
                    item = (
                        _output(row, main.columns, tz)
                        if main.mode == "DOCUMENT"
                        else {
                            names[0]: encode_value(row[names[0]], tz),
                        }
                    )
                    for child in cfg.children:
                        item[child.name] = [] if child.shape == "array" else None
                    size += _size(item) + 1
                    if size > rt.max_response_bytes:
                        raise _error(413, "too_large")
                    items.append(item)
        has_more = len(rows) > q.page_size
        rows = rows[: q.page_size]
        for child in cfg.children:
            if not rows:
                break
            ids = list(
                dict.fromkeys(
                    row[child.parent_column] for row in rows if row[child.parent_column] is not None
                )
            )
            if not ids:
                continue
            names = list(
                dict.fromkeys(
                    [child.link_column] + [c.column for c in child.columns if not c.hidden]
                )
            )
            params = {
                "ids": ids,
                "t": str(q.tenant_id),
                "cap": len(ids) * rt.max_child_rows_per_document + 1,
            }
            where = sql.SQL("{} = ANY(%(ids)s)").format(sql.Identifier(child.link_column))
            tenant = child.tenant_column
            if main.mode == "LINE_GROUP" and child.table == main.table:
                tenant = tenant or main.tenant_column
            if tenant:
                where += sql.SQL(" AND {} = %(t)s").format(sql.Identifier(tenant))
            statement = sql.SQL("SELECT {} FROM {} WHERE {} ORDER BY {} LIMIT %(cap)s").format(
                sql.SQL(", ").join(map(sql.Identifier, names)),
                sql.Identifier(schema, child.table),
                where,
                _child_order(tables[child.table], child),
            )
            by_parent = {}
            seen = 0
            async with conn.cursor(name="child_" + uuid4().hex, row_factory=dict_row) as cursor:
                await cursor.execute(statement, params)
                while True:
                    batch = await cursor.fetchmany(100)
                    if not batch:
                        break
                    for row in batch:
                        seen += 1
                        group = by_parent.setdefault(row[child.link_column], [])
                        if len(group) >= rt.max_child_rows_per_document or seen >= params["cap"]:
                            raise _error(413, "too_large")
                        if child.shape == "object" and group:
                            raise _error(503, "ambiguous_child")
                        output = _output(row, child.columns, tz)
                        size += _size(output) + 1
                        if size > rt.max_response_bytes:
                            raise _error(413, "too_large")
                        group.append(output)
            for parent, item in zip(rows, items, strict=True):
                children = by_parent.get(parent[child.parent_column], [])
                item[child.name] = (
                    children if child.shape == "array" else (children[0] if children else None)
                )
        if _size(items) > rt.max_response_bytes:
            raise _error(413, "too_large")
        return QueryPage(items, has_more)


async def run_query(conn, schema: str, cfg: QueryConfig, q: ParsedQuery, rt) -> QueryPage:
    if cfg.main.tenant_column is None:
        raise _error(403, "tenant_unverifiable")
    if q.since is not None and cfg.main.synced_at_column is None:
        raise _error(400, "time_not_configured")
    try:
        return await _read_page(conn, schema, cfg, q, rt)
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
        raise _error(503, "config_stale") from None
    except psycopg.errors.QueryCanceled:
        raise _error(504, "timeout") from None
    except psycopg.Error:
        raise _error(503, "unavailable") from None
