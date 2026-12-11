import re
from dataclasses import dataclass

import psycopg
from psycopg import sql

from app.sync.catalog import TableInfo
from app.sync.render import RenderError, render_fields_step
from app.sync.rule_config import RuleConfig, Step
from app.sync.sources import Catalog, JobContext
from app.sync.sqlmode import bind, scan, used_views
from app.sync.views import create_sql, insert_sql, view_defs, view_rows


@dataclass
class StepResult:
    key: str
    deleted: int = 0
    written: int = 0
    sql: str | None = None
    params: dict | None = None
    preview_rows: list[dict] | None = None
    views: list[dict] | None = None


class StepFailure(Exception):
    def __init__(
        self,
        *,
        step: str,
        column: str | None = None,
        row_no: int | None = None,
        sqlstate: str | None = None,
        message: str,
    ):
        self.step, self.column, self.row_no = step, column, row_no
        self.sqlstate, self.message = sqlstate, message[:1000]
        super().__init__(self.message)


def _failure(exc: psycopg.Error, step: str) -> StepFailure:
    message = exc.diag.message_primary or "Database operation failed."
    column = exc.diag.column_name
    if column is None and exc.sqlstate == "42703":
        match = re.search(r'column "((?:""|[^"])*)"', message)
        if match:
            column = match[1].replace('""', '"')
    return StepFailure(step=step, column=column, sqlstate=exc.sqlstate, message=message)


async def _sql_step(conn, statement, step, ctx, *, revoke):
    definitions = view_defs(ctx.catalog)
    previews = []
    for name in sorted(used_views(statement, ctx.catalog)):
        defn = definitions[name]
        await conn.execute(
            sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier("pg_temp", name))
        )
        data = view_rows(defn, ctx, revoke=revoke, on_type_error=step.sql.on_type_error)
        await conn.execute(create_sql(defn))
        if data.rows:
            async with conn.cursor() as cursor:
                await cursor.executemany(insert_sql(defn), data.rows)
        columns = [name for name, _, _ in defn.columns]
        previews.append(
            {
                "name": defn.name,
                "columns": [
                    {"name": name, "type": kind, "source": path}
                    for name, kind, path in defn.columns
                ],
                "rows": [dict(zip(columns, row, strict=True)) for row in data.rows[:50]],
            }
        )
    parsed = scan(statement)
    params = bind(parsed, ctx, revoke=revoke)
    cursor = await conn.execute(parsed.text, params)
    return max(cursor.rowcount, 0), parsed.text, params, previews


async def _delete_fields(conn, step: Step, schema: str, job_id: str, rows=None) -> int:
    statement = sql.SQL("DELETE FROM {} WHERE {} = %s").format(
        sql.Identifier(schema, step.table),
        sql.Identifier(step.link_column),
    )
    params = [job_id]
    if rows is not None:
        statement += sql.SQL(" AND ({} IS NULL OR {} NOT BETWEEN 1 AND %s)").format(
            sql.Identifier(step.row_no_column),
            sql.Identifier(step.row_no_column),
        )
        params.append(len(rows))
    return (await conn.execute(statement, params)).rowcount


def _insert_fields(step: Step, schema: str):
    columns = [mapping.column for mapping in step.columns]
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(schema, step.table),
        sql.SQL(", ").join(sql.Identifier(name) for name in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )
    if step.write == "UPSERT":
        keys = [step.link_column]
        if step.grain.kind == "LINE":
            keys.append(step.row_no_column)
        statement += sql.SQL(" ON CONFLICT ({}) ").format(
            sql.SQL(", ").join(sql.Identifier(name) for name in keys)
        )
        updates = [name for name in columns if name not in keys]
        if updates:
            statement += sql.SQL("DO UPDATE SET ") + sql.SQL(", ").join(
                sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(name), sql.Identifier(name))
                for name in updates
            )
        else:
            statement += sql.SQL("DO NOTHING")
    return statement, columns


async def write_job(
    conn: psycopg.AsyncConnection,
    config: RuleConfig,
    ctx: JobContext,
    tables: dict[str, TableInfo],
    schema: str,
    *,
    dry_run: bool = False,
) -> list[StepResult]:
    # Catalog reads leave an implicit transaction; this operation owns the connection.
    await conn.rollback()
    results = {step.key: StepResult(step.key) for step in config.steps}
    current = ""
    try:
        async with conn.transaction(force_rollback=dry_run):
            rendered = {}
            for step in config.steps:
                current = step.key
                if step.mode == "FIELDS":
                    rendered[step.key] = render_fields_step(step, ctx, tables[step.table])
            for step in reversed(config.steps):
                current = step.key
                if step.mode == "SQL":
                    if step.sql.delete_before_write:
                        count, _, _, _ = await _sql_step(
                            conn,
                            step.sql.delete,
                            step,
                            ctx,
                            revoke=True,
                        )
                        results[step.key].deleted = count
                elif step.write == "REPLACE":
                    results[step.key].deleted = await _delete_fields(
                        conn,
                        step,
                        schema,
                        ctx.sys["job_id"],
                    )
                elif step.grain.kind == "LINE":
                    results[step.key].deleted = await _delete_fields(
                        conn,
                        step,
                        schema,
                        ctx.sys["job_id"],
                        rendered[step.key].rows,
                    )
            for step in config.steps:
                current = step.key
                result = results[step.key]
                if step.mode == "SQL":
                    count, statement, params, views = await _sql_step(
                        conn,
                        step.sql.write,
                        step,
                        ctx,
                        revoke=False,
                    )
                    result.written = count
                    if dry_run:
                        result.sql, result.params, result.views = statement, params, views
                else:
                    rows = rendered[step.key].rows
                    statement, columns = _insert_fields(step, schema)
                    if rows:
                        async with conn.cursor() as cursor:
                            await cursor.executemany(
                                statement, [tuple(row[name] for name in columns) for row in rows]
                            )
                            result.written = cursor.rowcount
                    if dry_run:
                        result.sql, result.preview_rows = statement.as_string(conn), rows[:50]
    except RenderError as exc:
        raise RenderError(
            step=current,
            column=exc.column,
            row_no=exc.row_no,
            raw=exc.raw,
            reason=exc.reason,
        ) from None
    except psycopg.Error as exc:
        raise _failure(exc, current) from None
    return [results[step.key] for step in config.steps]


async def remove_job(
    conn: psycopg.AsyncConnection,
    config: RuleConfig,
    identity: dict,
    tables: dict[str, TableInfo],
    schema: str,
    *,
    prior: list[tuple[RuleConfig, dict]] | None = None,
) -> list[StepResult]:
    await conn.rollback()
    removals = [*(prior or []), (config, identity)]
    results = {}
    for item, _ in removals:
        for step in item.steps:
            results.setdefault(step.key, StepResult(step.key))
    current = ""
    try:
        async with conn.transaction():
            for item, source in removals:
                ctx = JobContext(Catalog({}, {}, False), {}, source)
                for step in reversed(item.steps):
                    current = step.key
                    if step.mode == "SQL":
                        count, _, _, _ = await _sql_step(
                            conn,
                            step.sql.delete,
                            step,
                            ctx,
                            revoke=True,
                        )
                    else:
                        count = await _delete_fields(conn, step, schema, source["job_id"])
                    results[step.key].deleted += count
    except RenderError as exc:
        raise RenderError(
            step=current,
            column=exc.column,
            row_no=exc.row_no,
            raw=exc.raw,
            reason=exc.reason,
        ) from None
    except psycopg.Error as exc:
        raise _failure(exc, current) from None
    return list(results.values())
