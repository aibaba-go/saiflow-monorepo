from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from psycopg import sql

from app.sync.issues import Issue, IssueError
from app.sync.render import RenderError
from app.sync.sources import (
    REVOKE_SYS_VARS,
    SYS_VARS,
    Catalog,
    JobContext,
    detail_rows,
    field_value,
)
from app.sync.values import param_value, view_value

SYS_VIEW_TYPES = {
    "tenant_id": "bigint",
    "template_version": "integer",
    "row_count": "integer",
    "confirmed_at": "timestamptz",
    "official_at": "timestamptz",
    "synced_at": "timestamptz",
}
_FIELD_TYPES = {"integer": "bigint", "decimal": "numeric", "amount": "numeric", "date": "date"}


def pg_name(name: str) -> str:
    raw = name.encode()
    return (
        name
        if len(raw) <= 63
        else raw[:56].decode(errors="ignore") + "_" + sha256(raw).hexdigest()[:6]
    )


@dataclass(frozen=True)
class ViewDef:
    name: str
    source: str | None
    columns: tuple[tuple[str, str, str], ...]


@dataclass
class ViewData:
    defn: ViewDef
    rows: list[tuple]


def view_defs(catalog: Catalog) -> dict[str, ViewDef]:
    columns = [
        (
            pg_name(f"{field.group}__{field.key}"),
            _FIELD_TYPES.get(field.type, "text"),
            "doc." + path if field.group == "sys" else path,
        )
        for path, field in catalog.fields.items()
    ]
    columns.extend(
        ("sys__" + key, SYS_VIEW_TYPES.get(key, "text"), "sys." + key)
        for key in SYS_VARS
        if key != "row_no"
    )
    result = {"src_document": ViewDef("src_document", None, tuple(columns))}
    for path, table in catalog.tables.items():
        name = pg_name(f"src_{table.group}__{table.key}")
        columns = [("sys__job_id", "text", "sys.job_id"), ("sys__row_no", "integer", "sys.row_no")]
        columns.extend(
            (pg_name(col.key), _FIELD_TYPES.get(col.type, "text"), col.key) for col in table.columns
        )
        if name in result:
            raise IssueError(
                Issue(
                    "sync_view_name_collision",
                    "",
                    "Built-in view names collide.",
                    "Rename the conflicting template group or detail table.",
                    {"name": name},
                )
            )
        result[name] = ViewDef(name, path, tuple(columns))
    for view in result.values():
        seen = set()
        for name, _, _ in view.columns:
            if name in seen:
                raise IssueError(
                    Issue(
                        "sync_view_name_collision",
                        "",
                        "Built-in view column names collide.",
                        "Rename the conflicting template field or detail column.",
                        {"view": view.name, "name": name},
                    )
                )
            seen.add(name)
    return result


def view_rows(
    defn: ViewDef, ctx: JobContext, *, revoke: bool, on_type_error: Literal["FAIL", "NULL"]
) -> ViewData:
    if defn.source is not None:
        rows = [] if revoke else detail_rows(ctx, defn.source)
        row_count = len(rows)
    else:
        rows = [None]
        row_count = sum(len(detail_rows(ctx, path)) for path in ctx.catalog.tables)
    data = ViewData(defn, [])
    for index, row in enumerate(rows, 1):
        values = []
        row_no = index if defn.source is not None else None
        for name, pg_type, path in defn.columns:
            if path.startswith("sys."):
                key = path[4:]
                if revoke and key not in REVOKE_SYS_VARS:
                    raw = None
                elif key == "row_no":
                    raw = row_no
                elif key == "row_count":
                    raw = row_count
                else:
                    raw = ctx.sys.get(key)
            else:
                raw = (
                    None
                    if revoke
                    else (row.get(path) if row is not None else field_value(ctx, path))
                )
            try:
                value = (
                    param_value("timestamp", raw)
                    if pg_type == "timestamptz"
                    else view_value(
                        {
                            "bigint": "integer",
                            "integer": "integer",
                            "numeric": "decimal",
                            "date": "date",
                        }.get(pg_type, "string"),
                        raw,
                    )
                )
            except ValueError as exc:
                if on_type_error == "FAIL":
                    raise RenderError(
                        step="", column=name, row_no=row_no, raw=raw, reason=str(exc)
                    ) from None
                value = None
            values.append(value)
        data.rows.append(tuple(values))
    return data


def create_sql(defn: ViewDef) -> sql.Composed:
    allowed = {"bigint", "integer", "numeric", "date", "text", "timestamptz"}
    if any(kind not in allowed for _, kind, _ in defn.columns):
        raise ValueError("unsupported_type")
    columns = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(kind))
        for name, kind, _ in defn.columns
    )
    return sql.SQL("CREATE TEMP TABLE {} ({}) ON COMMIT DROP").format(
        sql.Identifier(defn.name), columns
    )


def insert_sql(defn: ViewDef) -> sql.Composed:
    columns = sql.SQL(", ").join(sql.Identifier(name) for name, _, _ in defn.columns)
    values = sql.SQL(", ").join(sql.Placeholder() for _ in defn.columns)
    return sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(defn.name), columns, values
    )
