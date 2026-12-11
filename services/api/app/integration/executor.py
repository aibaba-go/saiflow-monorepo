from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg.types.json import Json, Jsonb

from app.config import Settings
from app.errors import AppError
from app.integration.consumption_types import DocumentCandidate
from app.integration.consumption_version import VersionBuilder, canonical, document_digest
from app.integration.encode import dumps, encode_value
from app.integration.query_config import QueryConfig, validate_query_config
from app.integration.request import ParsedQuery
from app.integration.runtime import IntegrationRuntime
from app.sync.catalog import TableInfo, read_tables


def _error(status: int, code: str) -> AppError:
    return AppError(status, "integration_" + code, "error.integration_" + code)


def _parameter(value, column):
    if column.udt_name == "jsonb":
        return Jsonb(value)
    if column.udt_name == "json":
        return Json(value)
    return value


def _placeholder(name, column):
    value = sql.Placeholder(name)
    if column.udt_name in {"_int2", "_int4", "_int8", "_numeric", "_float4", "_float8"}:
        return sql.SQL("{}::{}").format(value, sql.Identifier("pg_catalog", column.udt_name))
    return value


def _encode(value, column, tz):
    if column.data_type == "ARRAY" and isinstance(value, list):
        return [_encode(item, column, tz) for item in value]
    return encode_value(value, tz)


def _output(row, columns, tz, table):
    return {
        c.name: _encode(row[c.column], table.columns[c.column], tz) for c in columns if not c.hidden
    }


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
    return sql.SQL(", ").join(
        sql.Identifier(name)
        if table.columns[name].udt_name in sortable
        else sql.SQL("{}::text").format(sql.Identifier(name))
        for name in fields
    )


async def _context(conn, schema, cfg):
    if cfg.main.tenant_column is None:
        raise _error(403, "tenant_unverifiable")
    tables = await read_tables(conn, schema)
    if any(issue.severity == "error" for issue in validate_query_config(cfg, tables)):
        raise _error(503, "config_stale")
    timezone = await (await conn.execute("SELECT current_setting('TimeZone')")).fetchone()
    return tables, ZoneInfo(timezone[0])


def _main_names(cfg):
    main = cfg.main
    return list(
        dict.fromkeys(
            main.identity_columns
            + [c.column for c in main.columns]
            + [c.parent_column for c in cfg.children]
            + [c for c in (main.tenant_column, main.job_column, main.synced_at_column) if c]
        )
    )


def _main_statement(schema, cfg, q):
    main = cfg.main
    names = _main_names(cfg) if main.mode == "DOCUMENT" else main.identity_columns
    selection = sql.SQL(", ").join(map(sql.Identifier, names))
    where = sql.SQL("{} = %(t)s").format(sql.Identifier(main.tenant_column))
    params = {"t": str(q.tenant_id)}
    grouping = sql.SQL("")
    order = [sql.SQL("{} NULLS LAST").format(sql.Identifier(c)) for c in main.identity_columns]
    if main.mode == "LINE_GROUP":
        grouping = sql.SQL(" GROUP BY {}").format(selection)
    if main.synced_at_column:
        time_column = sql.Identifier(main.synced_at_column)
        if main.mode == "LINE_GROUP":
            time_column = sql.SQL("max({})").format(time_column)
        order.insert(0, sql.SQL("{} NULLS LAST").format(time_column))
        if q.since is not None:
            params["since"] = q.since
            predicate = sql.SQL("{} >= %(since)s").format(time_column)
            if main.mode == "LINE_GROUP":
                grouping += sql.SQL(" HAVING ") + predicate
            else:
                where += sql.SQL(" AND ") + predicate
    elif q.since is not None:
        raise _error(400, "time_not_configured")
    return sql.SQL("SELECT {} FROM {} WHERE {}{} ORDER BY {}").format(
        selection, sql.Identifier(schema, main.table), where, grouping, sql.SQL(", ").join(order)
    ), params


async def _children(conn, schema, cfg, rows, child, tables, tenant_id, rt, *, complete):
    ids = list(
        {
            canonical(row[child.parent_column]): row[child.parent_column]
            for row in rows
            if row[child.parent_column] is not None
        }.values()
    )
    if not ids:
        return
    names = list(
        dict.fromkeys(
            [child.link_column] + [c.column for c in child.columns if complete or not c.hidden]
        )
    )
    tenant = child.tenant_column or (
        cfg.main.tenant_column
        if cfg.main.mode == "LINE_GROUP" and child.table == cfg.main.table
        else None
    )
    where = sql.SQL(" OR ").join(
        sql.SQL("{} = {}").format(
            sql.Identifier(child.link_column),
            _placeholder(f"id{i}", tables[child.table].columns[child.link_column]),
        )
        for i in range(len(ids))
    )
    where = sql.SQL("(") + where + sql.SQL(")")
    if tenant:
        where += sql.SQL(" AND {} = %(t)s").format(sql.Identifier(tenant))
    params = {
        f"id{i}": _parameter(value, tables[child.table].columns[child.link_column])
        for i, value in enumerate(ids)
    }
    params.update(t=str(tenant_id), cap=len(ids) * rt.max_child_rows_per_document + 1)
    statement = sql.SQL("SELECT {} FROM {} WHERE {} ORDER BY {} LIMIT %(cap)s").format(
        sql.SQL(", ").join(map(sql.Identifier, names)),
        sql.Identifier(schema, child.table),
        where,
        _child_order(tables[child.table], child),
    )
    counts = {}
    async with conn.cursor(name="child_" + uuid4().hex, row_factory=dict_row) as cursor:
        await cursor.execute(statement, params)
        while batch := await cursor.fetchmany(100):
            for row in batch:
                parent = canonical(row[child.link_column])
                count = counts.get(parent, 0) + 1
                counts[parent] = count
                if count > rt.max_child_rows_per_document:
                    raise _error(413, "too_large")
                if child.shape == "object" and count > 1:
                    raise _error(503, "ambiguous_child")
                yield row


def identity_domain(target_id, schema, cfg):
    return {
        "target_id": target_id,
        "schema": schema,
        "mode": cfg.main.mode,
        "main_table": cfg.main.table,
        "identity_columns": cfg.main.identity_columns,
    }


def _version_domain(target_id, schema, cfg):
    children = [
        {
            "table": c.table,
            "link_column": c.link_column,
            "parent_column": c.parent_column,
            "tenant_column": c.tenant_column,
            "columns": sorted({v.column for v in c.columns}),
        }
        for c in cfg.children
    ]
    return {
        **identity_domain(target_id, schema, cfg),
        "columns": sorted(_main_names(cfg)),
        "children": sorted(children, key=canonical),
    }


async def _scan_batch(conn, schema, cfg, rows, tables, tz, rt, settings, target_id, tenant_id):
    identities = [tuple(row[c] for c in cfg.main.identity_columns) for row in rows]
    builders = {canonical(identity): VersionBuilder() for identity in identities}
    sizes = {canonical(identity): 0 for identity in identities}

    def add(identity, tag, row):
        identity = canonical(identity)
        try:
            value = canonical([tag, row], tz)
        except (ValueError, TypeError, OverflowError):
            raise _error(503, "unavailable") from None
        sizes[identity] += len(value)
        if sizes[identity] > rt.max_response_bytes:
            raise _error(413, "too_large")
        builders[identity].add(value)

    if cfg.main.mode == "DOCUMENT":
        for identity, row in zip(identities, rows, strict=True):
            add(identity, "main", row)
    else:
        names = _main_names(cfg)
        column = cfg.main.identity_columns[0]
        predicates = sql.SQL(" OR ").join(
            sql.SQL("{} = {}").format(
                sql.Identifier(column),
                _placeholder(f"id{i}", tables[cfg.main.table].columns[column]),
            )
            for i in range(len(identities))
        )
        statement = sql.SQL(
            "SELECT {} FROM {} WHERE {} = %(t)s AND ({}) ORDER BY {} LIMIT %(cap)s"
        ).format(
            sql.SQL(", ").join(map(sql.Identifier, names)),
            sql.Identifier(schema, cfg.main.table),
            sql.Identifier(cfg.main.tenant_column),
            predicates,
            sql.Identifier(column),
        )
        params = {
            f"id{i}": _parameter(identity[0], tables[cfg.main.table].columns[column])
            for i, identity in enumerate(identities)
        }
        params.update(t=str(tenant_id), cap=len(rows) * rt.max_child_rows_per_document + 1)
        counts = {}
        async with conn.cursor(name="group_" + uuid4().hex, row_factory=dict_row) as cursor:
            await cursor.execute(statement, params)
            while batch := await cursor.fetchmany(100):
                for row in batch:
                    identity = (row[cfg.main.identity_columns[0]],)
                    key = canonical(identity)
                    counts[key] = counts.get(key, 0) + 1
                    if counts[key] > rt.max_child_rows_per_document:
                        raise _error(413, "too_large")
                    add(identity, "main", row)
    for child in cfg.children:
        parents = {}
        for identity, row in zip(identities, rows, strict=True):
            parents.setdefault(canonical(row[child.parent_column]), []).append(identity)
        tag = {
            "table": child.table,
            "link_column": child.link_column,
            "parent_column": child.parent_column,
            "tenant_column": child.tenant_column,
        }
        async for row in _children(
            conn, schema, cfg, rows, child, tables, tenant_id, rt, complete=True
        ):
            for identity in parents[canonical(row[child.link_column])]:
                add(identity, tag, row)
    domain = identity_domain(target_id, schema, cfg)
    version_domain = _version_domain(target_id, schema, cfg)
    return [
        DocumentCandidate(
            identity,
            document_digest(settings, domain, identity),
            builders[canonical(identity)].finish(settings, version_domain),
        )
        for identity in identities
    ]


async def scan_documents(
    conn: AsyncConnection,
    schema: str,
    cfg: QueryConfig,
    q: ParsedQuery,
    rt: IntegrationRuntime,
    settings: Settings,
    target_id: int,
) -> AsyncIterator[DocumentCandidate]:
    if q.since is not None and cfg.main.synced_at_column is None:
        raise _error(400, "time_not_configured")
    tables, tz = await _context(conn, schema, cfg)
    statement, params = _main_statement(schema, cfg, q)
    scanned = 0
    async with conn.cursor(name="main_" + uuid4().hex, row_factory=dict_row) as cursor:
        await cursor.execute(statement, params)
        while rows := await cursor.fetchmany(100):
            scanned += len(rows)
            if scanned > 5000:
                raise _error(413, "scan_limit")
            for candidate in await _scan_batch(
                conn, schema, cfg, rows, tables, tz, rt, settings, target_id, q.tenant_id
            ):
                yield candidate


async def _identity_rows(conn, schema, cfg, tenant_id, identities, tables):
    main = cfg.main
    names = _main_names(cfg) if main.mode == "DOCUMENT" else main.identity_columns
    predicates, params = [], {"t": str(tenant_id), "n": len(identities)}
    for i, identity in enumerate(identities):
        terms = []
        for j, column in enumerate(main.identity_columns):
            key = f"i{i}_{j}"
            params[key] = _parameter(identity[j], tables[main.table].columns[column])
            terms.append(
                sql.SQL("{} = {}").format(
                    sql.Identifier(column), _placeholder(key, tables[main.table].columns[column])
                )
            )
        predicates.append(sql.SQL("(") + sql.SQL(" AND ").join(terms) + sql.SQL(")"))
    selection = sql.SQL(", ").join(map(sql.Identifier, names))
    statement = sql.SQL("SELECT {} FROM {} WHERE {} = %(t)s AND ({}){} LIMIT %(n)s").format(
        selection,
        sql.Identifier(schema, main.table),
        sql.Identifier(main.tenant_column),
        sql.SQL(" OR ").join(predicates),
        sql.SQL(" GROUP BY {}").format(selection) if main.mode == "LINE_GROUP" else sql.SQL(""),
    )
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(statement, params)
        return await cursor.fetchall()


async def probe_documents(conn, schema, cfg, tenant_id, identities, rt, settings, target_id):
    if not identities:
        return []
    tables, tz = await _context(conn, schema, cfg)
    rows = await _identity_rows(conn, schema, cfg, tenant_id, identities, tables)
    return await _scan_batch(
        conn, schema, cfg, rows, tables, tz, rt, settings, target_id, tenant_id
    )


async def read_documents(
    conn: AsyncConnection,
    schema: str,
    cfg: QueryConfig,
    tenant_id: int,
    identities: list[tuple[Any, ...]],
    rt: IntegrationRuntime,
) -> list[dict]:
    if not identities:
        return []
    tables, tz = await _context(conn, schema, cfg)
    main = cfg.main
    rows = await _identity_rows(conn, schema, cfg, tenant_id, identities, tables)
    indexed = {canonical(tuple(row[c] for c in main.identity_columns)): row for row in rows}
    if len(indexed) != len(identities):
        raise _error(503, "unavailable")
    rows = [indexed[canonical(identity)] for identity in identities]
    items = [
        _output(row, main.columns, tz, tables[main.table])
        if main.mode == "DOCUMENT"
        else {
            main.identity_columns[0]: _encode(
                row[main.identity_columns[0]],
                tables[main.table].columns[main.identity_columns[0]],
                tz,
            )
        }
        for row in rows
    ]
    size = _size(items)
    if size > rt.max_response_bytes:
        raise _error(413, "too_large")
    for child in cfg.children:
        groups = {}
        async for row in _children(
            conn, schema, cfg, rows, child, tables, tenant_id, rt, complete=False
        ):
            output = _output(row, child.columns, tz, tables[child.table])
            size += _size(output) + 1
            if size > rt.max_response_bytes:
                raise _error(413, "too_large")
            groups.setdefault(canonical(row[child.link_column]), []).append(output)
        for row, item in zip(rows, items, strict=True):
            children = groups.get(canonical(row[child.parent_column]), [])
            item[child.name] = (
                children if child.shape == "array" else (children[0] if children else None)
            )
    if _size(items) > rt.max_response_bytes:
        raise _error(413, "too_large")
    return items
