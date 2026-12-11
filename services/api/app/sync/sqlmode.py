import re
from dataclasses import dataclass, replace
from typing import Any

from sqlglot import ErrorLevel, exp, parse
from sqlglot.errors import ParseError, TokenError
from sqlglot.optimizer.scope import Scope, traverse_scope

from app.sync.catalog import TableInfo
from app.sync.issues import Issue, IssueError
from app.sync.render import RenderError
from app.sync.rule_config import SqlSpec
from app.sync.sources import (
    REVOKE_SYS_VARS,
    Catalog,
    JobContext,
    detail_rows,
    field_value,
    resolve_param_name,
)
from app.sync.values import param_value
from app.sync.views import ViewDef, view_defs

_PARAM = re.compile(r":[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*(?:\|[a-z]+)?")
_DOLLAR = re.compile(r"\$(?:[a-zA-Z_][a-zA-Z0-9_]*)?\$")
_KINDS = {"text", "int", "number", "date", "timestamp", "bool", "json"}
_DML = (exp.Insert, exp.Update, exp.Delete, exp.Merge)
_FORBIDDEN = (exp.Command, exp.Copy, exp.Transaction, exp.Commit, exp.Rollback)


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    line: int
    column: int


@dataclass(frozen=True)
class ParsedSql:
    text: str
    params: tuple[Param, ...]


def _position(text: str, offset: int) -> tuple[int, int]:
    return text.count("\n", 0, offset) + 1, offset - text.rfind("\n", 0, offset)


def _spans(text: str) -> list[tuple[int, int, Param]]:
    spans = []
    i = 0
    while i < len(text):
        if text.startswith("--", i):
            end = text.find("\n", i + 2)
            i = len(text) if end == -1 else end + 1
        elif text.startswith("/*", i):
            depth = 1
            i += 2
            while i < len(text) and depth:
                if text.startswith("/*", i):
                    depth += 1
                    i += 2
                elif text.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
        elif text[i] in "'\"":
            quote = text[i]
            escaped = (
                quote == "'"
                and i > 0
                and text[i - 1].lower() == "e"
                and (i < 2 or not (text[i - 2].isalnum() or text[i - 2] == "_"))
            )
            i += 1
            while i < len(text):
                if escaped and text[i] == "\\":
                    i += 2
                elif text[i] == quote:
                    if i + 1 < len(text) and text[i + 1] == quote:
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
        elif text[i] == "$" and (match := _DOLLAR.match(text, i)):
            end = text.find(match.group(), match.end())
            i = len(text) if end == -1 else end + len(match.group())
        elif text.startswith("::", i):
            i += 2
        elif text[i] == ":" and (match := _PARAM.match(text, i)):
            name, _, kind = match.group()[1:].partition("|")
            kind = kind or "text"
            line, column = _position(text, i)
            if kind not in _KINDS:
                raise IssueError(
                    Issue(
                        "sync_param_type_unknown",
                        "",
                        "Unknown parameter type.",
                        "Use text, int, number, date, timestamp, bool or json.",
                        {"type": kind},
                        line,
                        column,
                    )
                )
            spans.append((i, match.end(), Param(name, kind, line, column)))
            i = match.end()
        else:
            i += 1
    return spans


def scan(sql: str) -> ParsedSql:
    parts = []
    params = []
    last = 0
    for start, end, param in _spans(sql):
        parts.append(sql[last:start].replace("%", "%%"))
        parts.append(f"%(p{len(params)})s")
        params.append(param)
        last = end
    parts.append(sql[last:].replace("%", "%%"))
    return ParsedSql("".join(parts), tuple(params))


def _masked(sql: str) -> str:
    parts = []
    last = 0
    for start, end, _ in _spans(sql):
        parts.extend((sql[last:start], "0" + " " * (end - start - 1)))
        last = end
    parts.append(sql[last:])
    return "".join(parts)


def bind(parsed: ParsedSql, ctx: JobContext, *, revoke: bool) -> dict[str, Any]:
    values = {}
    for i, param in enumerate(parsed.params):
        kind, name = resolve_param_name(ctx.catalog, param.name)
        if kind == "sys":
            if name == "row_count" and not revoke:
                raw = sum(len(detail_rows(ctx, path)) for path in ctx.catalog.tables)
            else:
                raw = ctx.sys.get(name) if not revoke or name in REVOKE_SYS_VARS else None
        else:
            raw = None if revoke else field_value(ctx, name)
        try:
            values[f"p{i}"] = param_value(param.kind, raw)
        except ValueError as exc:
            raise RenderError(
                step="", column=param.name, row_no=None, raw=raw, reason=str(exc)
            ) from None
    return values


def used_views(sql: str, catalog: Catalog) -> set[str]:
    defs = view_defs(catalog)
    trees = parse(_masked(sql), read="postgres", error_level=ErrorLevel.RAISE)
    return {
        table.name
        for tree in trees
        if tree is not None
        for table in tree.find_all(exp.Table)
        if table.name in defs
    }


def _node_position(text: str, node: exp.Expression | None) -> tuple[int, int]:
    if node is None:
        return 1, 1
    candidates = [node, *node.find_all(exp.Identifier)]
    for candidate in candidates:
        if "start" in candidate.meta:
            return _position(text, candidate.meta["start"])
    return 1, 1


def _view_columns(tree: exp.Expression, defs: dict[str, ViewDef], tables: dict[str, TableInfo]):
    scoped = set()
    for scope in traverse_scope(tree):
        aliases = {}
        available = set()
        known = True
        for alias, source in scope.sources.items():
            if isinstance(source, exp.Table) and source.name in defs:
                aliases[alias] = defs[source.name]
                available.update(c[0] for c in defs[source.name].columns)
            elif isinstance(source, exp.Table) and source.name in tables:
                available.update(tables[source.name].columns)
            elif isinstance(source, Scope) and "*" not in source.expression.named_selects:
                available.update(source.expression.named_selects)
            else:
                known = False
        for column in scope.columns:
            scoped.add(id(column))
            if column.table in aliases:
                yield (
                    column,
                    aliases[column.table],
                    column.name not in {c[0] for c in aliases[column.table].columns}
                    and not column.is_star,
                )
            elif not column.table and aliases:
                matching = next(
                    (d for d in aliases.values() if column.name in {c[0] for c in d.columns}), None
                )
                if matching:
                    yield column, matching, False
                elif known and column.name not in available and not column.is_star:
                    yield column, next(iter(aliases.values())), True
    aliases = {
        table.alias_or_name: defs[table.name]
        for table in tree.find_all(exp.Table)
        if table.name in defs
    }
    for column in tree.find_all(exp.Column):
        if id(column) not in scoped and column.table in aliases:
            view = aliases[column.table]
            yield (
                column,
                view,
                column.name not in {c[0] for c in view.columns} and not column.is_star,
            )


def _validate_sql(
    text: str,
    location: str,
    catalog: Catalog,
    schema: str,
    tables: dict[str, TableInfo],
    *,
    deleting: bool,
) -> tuple[list[Issue], exp.Expression | None]:
    errors = []
    try:
        params = scan(text).params
    except IssueError as exc:
        return [replace(exc.issue, location=location)], None
    for param in params:
        try:
            kind, _ = resolve_param_name(catalog, param.name)
            if deleting and kind != "sys":
                errors.append(
                    Issue(
                        "sync_sql_delete_non_sys",
                        location,
                        "Delete SQL may only use system parameters.",
                        "Use sys.job_id to identify this task.",
                        line=param.line,
                        column=param.column,
                    )
                )
        except IssueError as exc:
            errors.append(
                replace(exc.issue, location=location, line=param.line, column=param.column)
            )
    try:
        trees = [
            tree
            for tree in parse(_masked(text), read="postgres", error_level=ErrorLevel.RAISE)
            if tree is not None and not isinstance(tree, exp.Semicolon)
        ]
    except (ParseError, TokenError, RecursionError) as exc:
        detail = getattr(exc, "errors", None) or [{}]
        errors.append(
            Issue(
                "sync_sql_parse",
                location,
                "SQL could not be parsed.",
                "Correct the SQL syntax.",
                line=detail[0].get("line", 1),
                column=detail[0].get("col", 1),
            )
        )
        return errors, None
    if len(trees) != 1:
        errors.append(
            Issue(
                "sync_sql_multiple",
                location,
                "Exactly one SQL statement is required.",
                "Move additional statements into separate steps.",
                line=1,
                column=1,
            )
        )
        return errors, None
    tree = trees[0]

    def issue(code, message, fix, node=None, params=None):
        line, column = _node_position(text, node)
        errors.append(Issue(code, location, message, fix, params or {}, line, column))

    if not isinstance(tree, _DML):
        issue(
            "sync_sql_not_dml",
            "Only INSERT, UPDATE, DELETE or MERGE is allowed.",
            "Use one data-modifying statement.",
        )
        return errors, tree
    if any(isinstance(node, _FORBIDDEN) for node in tree.walk()) or any(
        isinstance(node, _DML) for cte in tree.find_all(exp.CTE) for node in cte.walk()
    ):
        issue(
            "sync_sql_forbidden",
            "SQL contains a forbidden command or modifying CTE.",
            "Use a single DML statement with read-only CTEs.",
        )
    defs = view_defs(catalog)
    ctes = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    target = tree.this.this if isinstance(tree.this, exp.Schema) else tree.this
    if isinstance(target, exp.Table) and target.name.startswith("src_"):
        issue(
            "sync_sql_writes_view",
            "Built-in source views are read-only.",
            "Write to the configured target table.",
            target,
        )
    for table in tree.find_all(exp.Table):
        if table.name in ctes and not table.db and not table.catalog:
            continue
        if (
            table.catalog
            or (table.db and table.db not in {schema, "pg_temp"})
            or (table.name in defs and table.db not in {"", "pg_temp"})
        ):
            issue(
                "sync_sql_foreign_object",
                "SQL references an object outside the target schema.",
                "Use only target-schema tables and built-in views.",
                table,
            )
        elif table.db == "pg_temp" and table.name not in defs:
            issue(
                "sync_sql_foreign_object",
                "Only built-in source views are available in pg_temp.",
                "Select an available built-in view.",
                table,
            )
        if table.name.startswith("src_") and table.name not in defs:
            issue(
                "sync_sql_view_missing",
                "Built-in source view does not exist.",
                "Select an available built-in view.",
                table,
                {"available": list(defs)},
            )
        if deleting and table.name in defs and table.name != "src_document":
            issue(
                "sync_sql_delete_non_sys",
                "Delete SQL cannot use detail views.",
                "Use src_document identity columns or sys.job_id.",
                table,
            )
    if deleting:
        for selection in tree.find_all(exp.Select):
            if any(projection.is_star for projection in selection.expressions) and any(
                table.name in defs for table in selection.find_all(exp.Table)
            ):
                issue(
                    "sync_sql_delete_non_sys",
                    "Delete SQL cannot select all source-view columns.",
                    "Select only src_document system columns.",
                    selection,
                )
    for dot in tree.find_all(exp.Dot):
        if isinstance(dot.expression, exp.Func) and dot.this.sql() != "pg_catalog":
            issue(
                "sync_sql_foreign_object",
                "Schema-qualified functions must be built in to pg_catalog.",
                "Use a pg_catalog function.",
                dot,
            )
    for column, view, missing in _view_columns(tree, defs, tables):
        if missing:
            issue(
                "sync_sql_view_column_missing",
                "Built-in view column does not exist.",
                "Select an available view column.",
                column,
                {"available": [c[0] for c in view.columns]},
            )
        elif deleting and (
            column.is_star
            or not next(c[2] for c in view.columns if c[0] == column.name).startswith("sys.")
        ):
            issue(
                "sync_sql_delete_non_sys",
                "Delete SQL may only read system columns from src_document.",
                "Use sys__job_id to identify this task.",
                column,
            )
    return errors, tree


def validate_step_sql(
    step_index: int, spec: SqlSpec, catalog: Catalog, schema: str, tables: dict[str, TableInfo]
) -> tuple[list[Issue], list[Issue]]:
    try:
        view_defs(catalog)
    except IssueError as exc:
        return [replace(exc.issue, location=f"steps[{step_index}].sql", line=1, column=1)], []
    errors, tree = _validate_sql(
        spec.write, f"steps[{step_index}].sql.write", catalog, schema, tables, deleting=False
    )
    delete_errors, _ = _validate_sql(
        spec.delete, f"steps[{step_index}].sql.delete", catalog, schema, tables, deleting=True
    )
    errors.extend(delete_errors)
    warnings = []
    if (
        tree is not None
        and not spec.delete_before_write
        and not isinstance(tree, exp.Merge)
        and tree.args.get("conflict") is None
    ):
        warnings.append(
            Issue(
                "sync_sql_duplicate_risk",
                f"steps[{step_index}].sql.write",
                "Repeated writes may create duplicates.",
                "Enable delete-before-write or use ON CONFLICT/MERGE.",
                line=1,
                column=1,
                severity="warning",
            )
        )
    return errors, warnings
