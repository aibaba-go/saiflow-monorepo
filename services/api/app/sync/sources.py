from dataclasses import dataclass
from typing import Any, Literal

from app.ocr.templates.normalize import is_empty
from app.sync.issues import Issue, IssueError

SYS_VARS = (
    "job_id",
    "tenant_id",
    "tenant_name",
    "file_name",
    "template_code",
    "template_version",
    "confirmed_by",
    "confirmed_at",
    "official_at",
    "synced_at",
    "row_no",
    "row_count",
)
REVOKE_SYS_VARS = SYS_VARS[:6]


@dataclass(frozen=True)
class FieldDef:
    group: str
    key: str
    type: str
    name: str


@dataclass(frozen=True)
class TableDef:
    group: str
    key: str
    name: str
    columns: tuple[FieldDef, ...]


@dataclass(frozen=True)
class Catalog:
    fields: dict[str, FieldDef]
    tables: dict[str, TableDef]
    has_sys_group: bool


def catalog_from_groups(groups: list[dict]) -> Catalog:
    fields, tables = {}, {}
    for group in groups:
        g = group["key"]
        for item in group["items"]:
            path = f"{g}.{item['key']}"
            if item["kind"] == "field":
                fields[path] = FieldDef(g, item["key"], item.get("type", "string"), item["name"])
            else:
                columns = tuple(
                    FieldDef(g, c["key"], c.get("type", "string"), c["name"])
                    for c in item["columns"]
                )
                tables[path] = TableDef(g, item["key"], item["name"], columns)
    return Catalog(fields, tables, any(g["key"] == "sys" for g in groups))


@dataclass
class JobContext:
    catalog: Catalog
    structured: dict
    sys: dict[str, Any]


def field_value(ctx: JobContext, path: str) -> Any:
    if path.startswith("doc."):
        path = path[4:]
    group, key = path.split(".", 1)
    return ctx.structured.get(group, {}).get(key)


def detail_rows(ctx: JobContext, table_path: str) -> list[dict]:
    table = ctx.catalog.tables.get(table_path)
    if table is None:
        return []
    rows = ctx.structured.get(table.group, {}).get(table.key) or []
    return [r for r in rows if any(not is_empty(r.get(c.key)) for c in table.columns)]


def resolve_param_name(catalog: Catalog, name: str) -> tuple[Literal["field", "sys"], str]:
    if name.startswith("row.") or name == "sys.row_no":
        raise IssueError(
            Issue(
                "sync_param_row_unavailable",
                "sql",
                "Row parameters are unavailable.",
                "Use the detail source view instead.",
                {"name": name},
            )
        )
    if name.startswith("sys.") and name[4:] in SYS_VARS:
        return "sys", name[4:]
    path = name[4:] if name.startswith("doc.") else name
    if path in catalog.fields and (not name.startswith("sys.") or name.startswith("doc.")):
        return "field", path
    raise IssueError(
        Issue(
            "sync_param_unknown",
            "sql",
            "Unknown source parameter.",
            "Choose a source field or system variable.",
            {"name": name},
        )
    )
