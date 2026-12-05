from typing import Literal

from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field

from app.sync.catalog import TableInfo
from app.sync.issues import Issue
from app.sync.rule_config import RuleConfig, Step


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OutputColumn(_Strict):
    column: str = Field(min_length=1, max_length=63)
    name: str = Field(min_length=1, max_length=100)
    hidden: bool = False


class MainSpec(_Strict):
    table: str = Field(min_length=1, max_length=63)
    mode: Literal["DOCUMENT", "LINE_GROUP"] = "DOCUMENT"
    identity_columns: list[str] = Field(min_length=1, max_length=32)
    job_column: str | None = None
    tenant_column: str | None = None
    synced_at_column: str | None = None
    columns: list[OutputColumn] = Field(max_length=1600)


class ChildSpec(_Strict):
    table: str = Field(min_length=1, max_length=63)
    name: str = Field(min_length=1, max_length=100)
    shape: Literal["array", "object"] = "array"
    link_column: str = Field(min_length=1, max_length=63)
    parent_column: str = Field(min_length=1, max_length=63)
    tenant_column: str | None = None
    order_columns: list[str] = Field(default_factory=list, max_length=32)
    columns: list[OutputColumn] = Field(max_length=1600)


class QueryConfig(_Strict):
    main: MainSpec
    children: list[ChildSpec] = Field(default_factory=list, max_length=10)


def _sys_column(step: Step, name: str) -> str | None:
    return next(
        (m.column for m in step.columns if m.source.kind == "sys" and m.source.name == name),
        None,
    )


def derive_default(config: RuleConfig, tables: dict[str, TableInfo]) -> QueryConfig | None:
    if any(s.mode == "SQL" for s in config.steps):
        return None
    document = next((s for s in config.steps if s.grain.kind == "DOCUMENT"), None)
    step = document or config.steps[0]
    job = _sys_column(step, "job_id")
    identity = job if document else step.link_column
    if identity is None:
        return None
    main = MainSpec(
        table=step.table,
        mode="DOCUMENT" if document else "LINE_GROUP",
        identity_columns=[identity],
        job_column=job,
        tenant_column=_sys_column(step, "tenant_id"),
        synced_at_column=_sys_column(step, "synced_at"),
        columns=[OutputColumn(column=m.column, name=m.column) for m in step.columns]
        if document
        else [],
    )
    children = []
    for child in config.steps:
        if document and child is document:
            continue
        if child.link_column is None:
            return None
        children.append(
            ChildSpec(
                table=child.table,
                name=child.key,
                shape="array" if child.grain.kind == "LINE" else "object",
                link_column=child.link_column,
                parent_column=identity,
                tenant_column=_sys_column(child, "tenant_id"),
                order_columns=[child.row_no_column] if child.row_no_column else [],
                columns=[OutputColumn(column=m.column, name=m.column) for m in child.columns],
            )
        )
    return QueryConfig(main=main, children=children)


def _unique(table: TableInfo, columns: list[str]) -> bool:
    return (
        bool(columns)
        and all(c in table.columns and not table.columns[c].nullable for c in columns)
        and any(set(key) <= set(columns) for key in table.uniques)
    )


def validate_query_config(cfg: QueryConfig, tables: dict[str, TableInfo]) -> list[Issue]:
    issues = []

    def add(code, location, message, fix, *, warning=False):
        issues.append(
            Issue(
                "integration_" + code,
                location,
                message,
                fix,
                severity="warning" if warning else "error",
            )
        )

    def columns(table, refs, location):
        for name in dict.fromkeys(c for c in refs if c is not None):
            if name not in table.columns:
                add(
                    "column_missing",
                    location,
                    f"Column {name} does not exist.",
                    "Select an existing column.",
                )
            elif table.columns[name].udt_name == "bytea":
                add(
                    "type_unsupported",
                    location,
                    "Binary columns are not supported.",
                    "Remove the binary column.",
                )

    def names(outputs, location, extra=()):
        seen = set()
        for name in [c.name for c in outputs if not c.hidden] + list(extra):
            if name in seen:
                add(
                    "name_conflict",
                    location,
                    f"Output name {name} is repeated.",
                    "Use distinct output names.",
                )
            seen.add(name)

    def index(table, refs, location):
        refs = list(dict.fromkeys(c for c in refs if c is not None))
        if not refs or any(c not in table.columns for c in refs):
            return
        if any(tuple(refs) == key[: len(refs)] for key in table.indexes + table.uniques):
            return
        suggestion = (
            sql.SQL("CREATE INDEX ON {} ({})")
            .format(sql.Identifier(table.name), sql.SQL(", ").join(map(sql.Identifier, refs)))
            .as_string()
        )
        add(
            "index_missing",
            location,
            "A leading query index is missing.",
            suggestion + ";",
            warning=True,
        )

    main = cfg.main
    table = tables.get(main.table)
    names(main.columns, "main.columns", (c.name for c in cfg.children))
    if table is None:
        add(
            "table_missing", "main.table", "Main table does not exist.", "Select an existing table."
        )
    else:
        columns(
            table,
            main.identity_columns
            + [main.job_column, main.tenant_column, main.synced_at_column]
            + [c.column for c in main.columns],
            "main",
        )
        if main.mode == "DOCUMENT" and not _unique(table, main.identity_columns):
            add(
                "identity_not_unique",
                "main.identity_columns",
                "Document identity is not a nonnullable unique key.",
                "Select a nonnullable primary or unique key.",
            )
        if main.mode == "LINE_GROUP" and (len(main.identity_columns) != 1 or main.columns):
            add(
                "identity_not_unique",
                "main",
                "Line groups require one grouping identity and no artificial header fields.",
                "Select one group column and return fields in child arrays.",
            )
        index(table, [main.tenant_column, main.synced_at_column] + main.identity_columns, "main")
    if main.tenant_column is None:
        add(
            "tenant_unverifiable",
            "main.tenant_column",
            "Tenant ownership cannot be verified; queries will be rejected.",
            "Select the tenant ownership column.",
            warning=True,
        )

    for i, child in enumerate(cfg.children):
        location = f"children.{i}"
        child_table = tables.get(child.table)
        names(child.columns, location + ".columns")
        if child_table is None:
            add(
                "table_missing",
                location + ".table",
                "Child table does not exist.",
                "Select an existing table.",
            )
            continue
        columns(
            child_table,
            [child.link_column, child.tenant_column]
            + child.order_columns
            + [c.column for c in child.columns],
            location,
        )
        if table is not None:
            columns(table, [child.parent_column], location + ".parent_column")
        if main.mode == "LINE_GROUP" and main.identity_columns != [child.parent_column]:
            add(
                "group_link_invalid",
                location + ".parent_column",
                "Line-group children must join the grouping identity.",
                "Select the main grouping column as the parent column.",
            )
        global_job = (
            table is not None
            and main.mode == "DOCUMENT"
            and child.parent_column == main.job_column
            and _unique(table, [child.parent_column])
        )
        self_group = (
            main.mode == "LINE_GROUP"
            and child.table == main.table
            and main.identity_columns == [child.parent_column]
            and child.link_column == child.parent_column
        )
        if child.tenant_column is None and not (global_job or self_group):
            add(
                "child_tenant_unsafe",
                location,
                "Child ownership is not verifiable.",
                "Select a child tenant column or join a globally unique main job key.",
            )
        if child.shape == "object" and not _unique(
            child_table,
            [child.link_column] + ([child.tenant_column] if child.tenant_column else []),
        ):
            add(
                "object_not_unique",
                location,
                "The object join is not unique; multiple rows will be rejected.",
                "Use an array or add a unique constraint.",
                warning=True,
            )
        index(child_table, [child.tenant_column, child.link_column] + child.order_columns, location)
    return issues
