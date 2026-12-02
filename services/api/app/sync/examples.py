import re
from collections import Counter
from copy import deepcopy
from typing import Literal

from psycopg.sql import Identifier

from app.sync.catalog import TableInfo
from app.sync.issues import Issue, IssueError
from app.sync.sources import Catalog
from app.sync.views import pg_name, view_defs

PresetKind = Literal["HEADER", "HEADER_LINES", "LINES", "BLANK"]


def _id(name: str) -> str:
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else Identifier(name).as_string()


def _link(table: TableInfo) -> str | None:
    return next((name for name in ("saiflow_job_id", "job_id") if name in table.columns), None)


def _match(
    column: str, catalog: Catalog, table: TableInfo, detail_table: str | None
) -> dict | None:
    if column == _link(table):
        return {"kind": "sys", "name": "job_id"}
    if column in {"tenant_id", "official_at"} or (detail_table and column == "row_no"):
        return {"kind": "sys", "name": column}
    detail = catalog.tables.get(detail_table)
    if detail and any(c.key == column for c in detail.columns):
        return {"kind": "row", "path": column}
    matched = [
        path
        for path, field in catalog.fields.items()
        if column in {field.key, f"{field.group}_{field.key}"}
    ]
    if len(matched) == 1:
        path = matched[0]
        return {"kind": "field", "path": "doc." + path if path.startswith("sys.") else path}
    return None


def auto_match(step: dict, catalog: Catalog, table: TableInfo) -> dict:
    result = deepcopy(step)
    columns = result.setdefault("columns", [])
    mapped = {column["column"] for column in columns}
    grain = result.get("grain", {})
    detail = grain.get("table") if grain.get("kind") == "LINE" else None
    for name in table.columns:
        if name not in mapped and (source := _match(name, catalog, table, detail)):
            columns.append({"column": name, "source": source})
    return result


def preset(
    kind: PresetKind,
    mode: Literal["FIELDS", "SQL"],
    catalog: Catalog,
    tables: dict[str, TableInfo],
    step_tables: list[str],
    detail_table: str | None,
) -> dict:
    if kind == "BLANK":
        return {"revoke": "DELETE", "steps": []}
    grains = (
        ["DOCUMENT", "LINE"]
        if kind == "HEADER_LINES"
        else ["LINE" if kind == "LINES" else "DOCUMENT"]
    )
    if len(step_tables) != len(grains):
        raise IssueError(
            Issue(
                "sync_config_shape",
                "step_tables",
                "Select one target table for every preset step.",
                "Select the missing target table.",
            )
        )
    steps = []
    for name, grain in zip(step_tables, grains, strict=True):
        table = tables.get(name)
        if table is None:
            raise IssueError(
                Issue(
                    "sync_table_missing",
                    "step_tables",
                    "Target table does not exist.",
                    "Select an existing table.",
                )
            )
        step = {
            "key": "header" if grain == "DOCUMENT" else "lines",
            "name": "Header" if grain == "DOCUMENT" else "Lines",
            "table": name,
            "mode": mode,
            "grain": {
                "kind": grain,
                "table": detail_table if grain == "LINE" else None,
                "skip_empty_rows": True,
                "require_column": None,
            },
            "write": "REPLACE",
            "link_column": _link(table),
            "row_no_column": "row_no" if grain == "LINE" and "row_no" in table.columns else None,
            "columns": [],
        }
        if mode == "FIELDS":
            step = auto_match(step, catalog, table)
        else:
            write, delete = example_sql(catalog, table, detail_table if grain == "LINE" else None)
            step["sql"] = {
                "write": write,
                "delete": delete,
                "delete_before_write": True,
                "on_type_error": "FAIL",
            }
        steps.append(step)
    return {"revoke": "DELETE", "steps": steps}


def example_sql(catalog: Catalog, table: TableInfo, detail_table: str | None) -> tuple[str, str]:
    defs = view_defs(catalog)
    link = _link(table)
    if link is None:
        raise IssueError(
            Issue(
                "sync_link_column_missing",
                "",
                "Target needs a task-link column for deletion.",
                "Add saiflow_job_id or job_id to the target table.",
            )
        )
    detail = (
        next((d for d in defs.values() if d.source == detail_table), None) if detail_table else None
    )
    doc_paths = {path: name for name, _, path in defs["src_document"].columns}
    row_paths = {path: name for name, _, path in detail.columns} if detail else {}
    names = []
    selected = []
    unmatched = []
    for column in table.columns:
        source = _match(column, catalog, table, detail_table)
        if source is None:
            unmatched.append(column)
            continue
        if source["kind"] == "row":
            expression = "l." + _id(row_paths[source["path"]])
        elif source["kind"] == "sys" and source["name"] == "row_no":
            expression = "l.sys__row_no"
        else:
            path = "sys." + source["name"] if source["kind"] == "sys" else source["path"]
            expression = "d." + _id(doc_paths[path])
        names.append(_id(column))
        selected.append(expression)
    source_sql = f"{_id(detail.name)} l CROSS JOIN src_document d" if detail else "src_document d"
    write = (
        f"INSERT INTO {_id(table.name)} ({', '.join(names)})\n"
        f"SELECT {', '.join(selected)}\nFROM {source_sql};"
    )
    if unmatched:
        safe_names = [name.replace("\n", " ").replace("\r", " ") for name in unmatched]
        write += "\n-- 未对应：" + ", ".join(safe_names)
    delete = (
        f"DELETE FROM {_id(table.name)} WHERE {_id(link)} = (SELECT sys__job_id FROM src_document);"
    )
    return write, delete


def ddl_suggestion(template_code: str, catalog: Catalog) -> str:
    kinds = {"integer": "bigint", "decimal": "numeric", "amount": "numeric(18,2)", "date": "date"}
    reserved = {"saiflow_job_id", "tenant_id", "official_at"}
    counts = Counter(field.key for field in catalog.fields.values())
    columns = ["saiflow_job_id text PRIMARY KEY", "tenant_id bigint"]
    for field in catalog.fields.values():
        name = (
            field.key
            if counts[field.key] == 1 and field.key not in reserved
            else f"{field.group}_{field.key}"
        )
        columns.append(f"{_id(pg_name(name))} {kinds.get(field.type, 'text')}")
    columns.append("official_at timestamptz")
    statements = [
        f"CREATE TABLE {_id(pg_name(template_code + '_header'))} (\n  "
        + ",\n  ".join(columns)
        + "\n);"
    ]
    for table in catalog.tables.values():
        columns = ["saiflow_job_id text NOT NULL", "row_no int NOT NULL"]
        for column in table.columns:
            name = (
                f"{table.group}_{column.key}"
                if column.key in {"saiflow_job_id", "row_no"}
                else column.key
            )
            columns.append(f"{_id(pg_name(name))} {kinds.get(column.type, 'text')}")
        columns.append("PRIMARY KEY (saiflow_job_id, row_no)")
        name = pg_name(f"{template_code}_{table.group}_{table.key}")
        statements.append(f"CREATE TABLE {_id(name)} (\n  " + ",\n  ".join(columns) + "\n);")
    return "\n\n".join(statements)
