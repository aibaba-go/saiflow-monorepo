from dataclasses import dataclass
from typing import Any

from app.ocr.templates.normalize import is_empty
from app.sync.catalog import TableInfo
from app.sync.rule_config import Source, Step
from app.sync.sources import JobContext, detail_rows, field_value
from app.sync.values import apply_transforms, coerce


class RenderError(Exception):
    def __init__(
        self,
        *,
        step: str,
        column: str,
        row_no: int | None,
        raw: Any,
        reason: str = "conversion_failed",
    ):
        self.step = step
        self.column = column
        self.row_no = row_no
        self.raw = str(raw)[:100]
        self.reason = reason
        super().__init__(f"{step}.{column}: {reason}")


@dataclass
class CellPreview:
    column: str
    raw: Any
    value: Any
    error: str | None


@dataclass
class RenderedStep:
    rows: list[dict[str, Any]]
    cells: list[list[CellPreview]]


def source_value(
    ctx: JobContext, src: Source, row: dict | None, row_no: int | None, row_count: int
) -> Any:
    match src.kind:
        case "field":
            return field_value(ctx, src.path)
        case "row":
            return (row or {}).get(src.path)
        case "sys":
            if src.name == "row_no":
                return row_no
            if src.name == "row_count":
                return row_count
            return ctx.sys.get(src.name)
        case "const":
            return src.value
        case "concat":
            parts = src.parts or []
            values = [source_value(ctx, part, row, row_no, row_count) for part in parts]
            dropped = set()
            if src.skip_empty:
                for i, value in enumerate(values):
                    if is_empty(value):
                        dropped.add(i)
                        if i + 1 < len(parts) and parts[i + 1].kind == "const":
                            dropped.add(i + 1)
                        elif i and parts[i - 1].kind == "const":
                            dropped.add(i - 1)
            return "".join(
                str(value)
                for i, value in enumerate(values)
                if i not in dropped and value is not None
            )


def _row_paths(src: Source) -> set[str]:
    if src.kind == "row":
        return {src.path}
    return {path for part in src.parts or [] for path in _row_paths(part)}


def render_fields_step(
    step: Step, ctx: JobContext, table: TableInfo, *, collect: bool = False
) -> RenderedStep:
    if step.grain.kind == "LINE":
        candidates = detail_rows(ctx, step.grain.table)
        row_count = len(candidates)
        mapped = {path for col in step.columns for path in _row_paths(col.source)}
        candidates = [
            row
            for row in candidates
            if not (
                step.grain.skip_empty_rows
                and mapped
                and all(is_empty(row.get(path)) for path in mapped)
            )
            and not (step.grain.require_column and is_empty(row.get(step.grain.require_column)))
        ]
    else:
        candidates = [None]
        row_count = sum(len(detail_rows(ctx, path)) for path in ctx.catalog.tables)
    result = RenderedStep([], [])
    for index, row in enumerate(candidates, 1):
        row_no = index if step.grain.kind == "LINE" else None
        rendered = {}
        cells = []
        for mapping in step.columns:
            raw = source_value(ctx, mapping.source, row, row_no, row_count)
            value = None
            error = None
            try:
                value = apply_transforms(raw, mapping.transforms)
                if is_empty(value):
                    value = mapping.default
                value = coerce(value, table.columns[mapping.column])
            except ValueError as exc:
                error = str(exc)
                value = None
                if mapping.on_error == "FAIL" and not collect:
                    raise RenderError(
                        step=step.key, column=mapping.column, row_no=row_no, raw=raw, reason=error
                    ) from None
            rendered[mapping.column] = value
            cells.append(CellPreview(mapping.column, raw, value, error))
        result.rows.append(rendered)
        result.cells.append(cells)
    return result
