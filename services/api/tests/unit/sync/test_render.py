from decimal import Decimal

import pytest
from pydantic import ValidationError

from tests.unit.sync.helpers import JOB_ID, po_config, po_context, po_tables


def render(ctx=None, *, index=0, collect=False, mutate=None):
    from app.sync.render import render_fields_step
    from app.sync.rule_config import RuleConfig

    config = po_config()
    if mutate:
        mutate(config["steps"][index])
    step = RuleConfig.model_validate(config).steps[index]
    return render_fields_step(step, ctx or po_context(), po_tables()[step.table], collect=collect)


def test_header_and_lines_render():
    ctx = po_context(goods=[{"sku": "A", "qty": "1"}, {}, {"sku": "B", "qty": "2"}])
    assert len(render(ctx).rows) == 1
    lines = render(ctx, index=1).rows
    assert [r["row_no"] for r in lines] == [1, 2]
    assert lines[0]["qty"] == Decimal("1.000")


def test_document_row_with_concat():
    row = render().rows[0]
    assert (row["po_no"], row["vendor"], row["saiflow_job_id"]) == ("PO-0012", "ACME / HQ", JOB_ID)
    assert "erp_status" not in row


@pytest.mark.parametrize(
    "name,branch,want", [("ACME", "", "ACME"), ("", "HQ", "HQ"), ("", "", None)]
)
def test_concat_skip_empty_drops_separator(name, branch, want):
    assert render(po_context(vendor_name=name, vendor_branch=branch)).rows[0]["vendor"] == want


def test_require_column_filters_rows_and_renumbers():
    rows = render(
        po_context(goods=[{"sku": "A"}, {"sku": "", "qty": "1"}, {"sku": "B"}]), index=1
    ).rows
    assert [r["row_no"] for r in rows] == [1, 2]
    assert [r["sku"] for r in rows] == ["A", "B"]


def test_line_grain_can_use_header_field():
    assert all(r["po_no"] == "PO-0012" for r in render(index=1).rows)


def test_default_used_when_empty():
    assert render(po_context(payment="Unknown")).rows[0]["pay_status"] == "U"


def test_on_error_null_writes_none():
    def mutate(step):
        step["columns"][4]["on_error"] = "NULL"

    row = render(po_context(goods=[{"sku": "A", "qty": "abc"}]), index=1, mutate=mutate).rows[0]
    assert row["qty"] is None


def test_on_error_fail_reports_step_column_row_raw():
    from app.sync.render import RenderError

    with pytest.raises(RenderError) as exc:
        render(po_context(goods=[{"sku": "A", "qty": "abc"}]), index=1)
    error = exc.value
    assert (error.step, error.column, error.row_no, error.raw) == ("lines", "qty", 1, "abc")
    with pytest.raises(RenderError) as exc:
        render(po_context(goods=[{"sku": "A", "qty": "x" * 200}]), index=1)
    assert len(exc.value.raw) == 100


def test_missing_field_in_older_version_renders_null():
    assert render(po_context(drop_field="header.order_date")).rows[0]["order_date"] is None


def test_collect_mode_returns_cell_errors():
    result = render(po_context(goods=[{"sku": "A", "qty": "abc"}]), index=1, collect=True)
    cell = next(c for c in result.cells[0] if c.column == "qty")
    assert cell.raw == "abc" and cell.value is None and cell.error


def test_skip_empty_rows_uses_only_mapped_row_sources():
    ctx = po_context(
        goods=[{"sku": "", "qty": "", "unit_price": "", "other": "not mapped"}, {"sku": "B"}]
    )
    assert [r["sku"] for r in render(ctx, index=1).rows] == ["B"]


def test_row_count_is_before_required_column_filter():
    def mutate(step):
        step["columns"][2] = {"column": "po_no", "source": {"kind": "sys", "name": "row_count"}}

    result = render(
        po_context(goods=[{"sku": "A"}, {"sku": "", "qty": "1"}, {}]), index=1, mutate=mutate
    )
    assert result.rows[0]["po_no"] == "2"


def test_document_row_count_sums_detail_rows():
    def mutate(step):
        step["columns"][2] = {"column": "po_no", "source": {"kind": "sys", "name": "row_count"}}

    assert (
        render(po_context(goods=[{"sku": "A"}, {}, {"sku": "B"}]), mutate=mutate).rows[0]["po_no"]
        == "2"
    )


def test_concat_can_keep_empty_and_resolve_nested_sources():
    from app.sync.render import source_value
    from app.sync.rule_config import Source

    src = Source.model_validate(
        {
            "kind": "concat",
            "skip_empty": False,
            "parts": [
                {"kind": "field", "path": "vendor.name"},
                {"kind": "const", "value": " / "},
                {
                    "kind": "concat",
                    "parts": [{"kind": "row", "path": "sku"}, {"kind": "const", "value": "!"}],
                },
            ],
        }
    )
    assert source_value(po_context(vendor_name=""), src, {"sku": "A"}, 1, 1) == " / A!"


def test_rule_shape_bounds_and_aliases():
    from app.sync.rule_config import RuleConfig

    config = po_config()
    parsed = RuleConfig.model_validate(config)
    assert (
        parsed.model_dump(by_alias=True)["steps"][0]["columns"][6]["transforms"][0]["else"]
        == "null"
    )
    for change in ({"steps": []}, {"steps": config["steps"] * 6}, {"extra": True}):
        with pytest.raises(ValidationError):
            RuleConfig.model_validate({**config, **change})
    config["steps"][0]["key"] = "Bad-key"
    with pytest.raises(ValidationError):
        RuleConfig.model_validate(config)
