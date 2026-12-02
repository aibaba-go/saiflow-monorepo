import re
from dataclasses import dataclass

from psycopg.sql import Identifier
from pydantic import ValidationError

from app.sync.catalog import TableInfo
from app.sync.issues import Issue
from app.sync.rule_config import RuleConfig, Source, Step
from app.sync.sources import SYS_VARS, Catalog
from app.sync.sqlmode import validate_step_sql
from app.sync.values import SUPPORTED_TYPES


@dataclass
class ValidationResult:
    errors: list[Issue]
    warnings: list[Issue]


def _location(loc: tuple) -> str:
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else ("." if out else "") + str(part)
    return out or "$"


def _identifier(name: str) -> str:
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else Identifier(name).as_string()


def _sources(src: Source, catalog: Catalog, step: Step, location: str) -> list[Issue]:
    errors = []
    if src.kind == "field":
        path = src.path.removeprefix("doc.") if src.path else ""
        if path not in catalog.fields:
            errors.append(
                Issue(
                    "sync_source_missing",
                    location,
                    "Template field does not exist.",
                    "Select an available template field.",
                    {"source": src.path},
                )
            )
    elif src.kind == "sys":
        if src.name not in SYS_VARS:
            errors.append(
                Issue(
                    "sync_source_missing",
                    location,
                    "System variable does not exist.",
                    "Select an available system variable.",
                    {"source": src.name},
                )
            )
        elif src.name == "row_no" and step.grain.kind != "LINE":
            errors.append(
                Issue(
                    "sync_row_source_outside_line",
                    location,
                    "Row number requires detail-row grain.",
                    "Select detail-row grain.",
                )
            )
    elif src.kind == "row":
        if step.grain.kind != "LINE":
            errors.append(
                Issue(
                    "sync_row_source_outside_line",
                    location,
                    "Row source requires detail-row grain.",
                    "Select detail-row grain.",
                )
            )
        else:
            table = catalog.tables.get(step.grain.table)
            if table is None or src.path not in {c.key for c in table.columns}:
                errors.append(
                    Issue(
                        "sync_row_source_wrong_table",
                        location,
                        "Source column is not in the selected detail table.",
                        "Select a column from the selected detail table.",
                    )
                )
    elif src.kind == "concat":
        if not src.parts:
            errors.append(
                Issue(
                    "sync_config_shape",
                    location,
                    "Concatenation requires source parts.",
                    "Add at least one source part.",
                )
            )
        for part in src.parts or []:
            errors.extend(_sources(part, catalog, step, location))
    elif isinstance(src.value, (dict, list)):
        errors.append(
            Issue(
                "sync_config_shape",
                location,
                "Constant must be text, a number or a boolean.",
                "Use a scalar constant.",
            )
        )
    return errors


def validate_rule(
    config: dict, catalog: Catalog, tables: dict[str, TableInfo], schema: str
) -> ValidationResult:
    result = ValidationResult([], [])
    try:
        rule = RuleConfig.model_validate(config)
    except ValidationError as exc:
        result.errors.extend(
            Issue(
                "sync_config_shape",
                _location(tuple(e["loc"])),
                e["msg"],
                "Correct this configuration value.",
            )
            for e in exc.errors(include_url=False)
        )
        return result
    keys = set()
    for i, step in enumerate(rule.steps):
        location = f"steps[{i}]"
        if step.key in keys:
            result.errors.append(
                Issue(
                    "sync_step_key_duplicate",
                    location,
                    "Step key is duplicated.",
                    "Use a unique step key.",
                )
            )
        keys.add(step.key)
        table = tables.get(step.table)
        if table is None:
            result.errors.append(
                Issue(
                    "sync_table_missing",
                    location,
                    "Target table does not exist.",
                    "Select an existing table in the target schema.",
                    {"table": step.table},
                )
            )
            continue
        if step.mode == "SQL":
            if step.sql is None:
                result.errors.append(
                    Issue(
                        "sync_config_shape",
                        location + ".sql",
                        "SQL mode requires write and delete SQL.",
                        "Enter both statements.",
                    )
                )
            else:
                errors, warnings = validate_step_sql(i, step.sql, catalog, schema, tables)
                result.errors.extend(errors)
                result.warnings.extend(warnings)
            continue
        detail = catalog.tables.get(step.grain.table)
        if step.grain.kind == "LINE":
            if detail is None:
                result.errors.append(
                    Issue(
                        "sync_grain_table_missing",
                        location + ".grain.table",
                        "Detail table does not exist.",
                        "Select an available template detail table.",
                    )
                )
            elif step.grain.require_column and step.grain.require_column not in {
                c.key for c in detail.columns
            }:
                result.errors.append(
                    Issue(
                        "sync_row_source_wrong_table",
                        location + ".grain.require_column",
                        "Required detail column does not exist.",
                        "Select a column from the detail table.",
                    )
                )
        mapped = {}
        for j, mapping in enumerate(step.columns):
            column_location = f"{location}.columns[{j}]"
            if mapping.column in mapped:
                result.errors.append(
                    Issue(
                        "sync_column_duplicate",
                        column_location,
                        "Target column is mapped more than once.",
                        "Keep one mapping per target column.",
                    )
                )
            mapped[mapping.column] = mapping
            column = table.columns.get(mapping.column)
            if column is None:
                result.errors.append(
                    Issue(
                        "sync_column_missing",
                        column_location,
                        "Target column does not exist.",
                        "Select an existing target column.",
                        {"column": mapping.column},
                    )
                )
            elif column.data_type not in SUPPORTED_TYPES:
                result.errors.append(
                    Issue(
                        "sync_column_type_unsupported",
                        column_location,
                        "Target column type is unsupported.",
                        "Choose a supported scalar or JSON column.",
                        {"type": column.data_type},
                    )
                )
            result.errors.extend(_sources(mapping.source, catalog, step, column_location))
            for k, transform in enumerate(mapping.transforms):
                if (
                    transform.op == "map"
                    and isinstance(transform.else_, dict)
                    and set(transform.else_) != {"value"}
                ):
                    result.errors.append(
                        Issue(
                            "sync_config_shape",
                            f"{column_location}.transforms[{k}].else",
                            "Map fallback must contain only value.",
                            "Use keep, null, or a value fallback.",
                        )
                    )
        link = mapped.get(step.link_column)
        if not step.link_column or link is None:
            result.errors.append(
                Issue(
                    "sync_link_column_missing",
                    location,
                    "A mapped task-link column is required.",
                    "Map the link column to sys.job_id.",
                )
            )
        elif link.source.kind != "sys" or link.source.name != "job_id" or link.transforms:
            result.errors.append(
                Issue(
                    "sync_link_column_not_job_id",
                    location,
                    "Link column must contain the unchanged task ID.",
                    "Map directly to sys.job_id without transformations.",
                )
            )
        unique = [step.link_column] if step.link_column else []
        if step.write == "UPSERT" and step.grain.kind == "LINE":
            row_no = mapped.get(step.row_no_column)
            if (
                not step.row_no_column
                or row_no is None
                or row_no.source.kind != "sys"
                or row_no.source.name != "row_no"
                or row_no.transforms
            ):
                result.errors.append(
                    Issue(
                        "sync_row_no_column_missing",
                        location,
                        "Detail upsert requires a row-number column.",
                        "Map directly to sys.row_no without transformations.",
                    )
                )
            elif step.row_no_column:
                unique.append(step.row_no_column)
        if (
            step.write == "UPSERT"
            and unique
            and len(unique) == (2 if step.grain.kind == "LINE" else 1)
        ):
            if not any(
                len(key) == len(unique) and set(key) == set(unique) for key in table.uniques
            ):
                key_columns = ", ".join(_identifier(c) for c in unique)
                fix = f"ALTER TABLE {_identifier(step.table)} ADD UNIQUE ({key_columns})"
                result.errors.append(
                    Issue(
                        "sync_unique_missing", location, "The required unique key is missing.", fix
                    )
                )
        for column in table.columns.values():
            if not column.nullable and not column.has_default and column.name not in mapped:
                result.warnings.append(
                    Issue(
                        "sync_not_null_unmapped",
                        location,
                        "A non-null target column is not mapped.",
                        "Map this column or give it a database default.",
                        {"column": column.name},
                        severity="warning",
                    )
                )
    return result
