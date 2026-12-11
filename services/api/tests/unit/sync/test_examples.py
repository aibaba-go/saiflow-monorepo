from copy import deepcopy

import pytest

from tests.unit.sync.helpers import po_catalog, po_tables


def test_header_lines_preset():
    from app.sync.examples import preset

    config = preset(
        "HEADER_LINES",
        "FIELDS",
        po_catalog(),
        po_tables(),
        ["po_header", "po_lines"],
        "items.goods",
    )
    header, lines = config["steps"]
    assert header["grain"]["kind"] == "DOCUMENT"
    assert lines["grain"] == {
        "kind": "LINE",
        "table": "items.goods",
        "skip_empty_rows": True,
        "require_column": None,
    }
    assert header["link_column"] == "saiflow_job_id" and lines["row_no_column"] == "row_no"
    assert next(c for c in header["columns"] if c["column"] == "po_no")["source"] == {
        "kind": "field",
        "path": "header.po_no",
    }


def test_auto_match_leaves_unmatched_unmapped_and_preserves_edits():
    from app.sync.examples import auto_match

    step = {
        "grain": {"kind": "DOCUMENT"},
        "link_column": "saiflow_job_id",
        "columns": [{"column": "po_no", "source": {"kind": "const", "value": "fixed"}}],
    }
    before = deepcopy(step)
    result = auto_match(step, po_catalog(), po_tables()["po_header"])
    assert step == before
    assert (
        next(c for c in result["columns"] if c["column"] == "po_no")["source"]["value"] == "fixed"
    )
    assert "erp_status" not in {c["column"] for c in result["columns"]}


def test_example_sql_passes_validation():
    from app.sync.examples import example_sql
    from app.sync.rule_config import SqlSpec
    from app.sync.sqlmode import validate_step_sql

    write, delete = example_sql(po_catalog(), po_tables()["po_lines"], "items.goods")
    assert not validate_step_sql(
        0, SqlSpec(write=write, delete=delete), po_catalog(), "public", po_tables()
    )[0]
    assert "src_items__goods" in write


def test_example_sql_lists_unmatched_columns():
    from app.sync.examples import example_sql

    write, delete = example_sql(po_catalog(), po_tables()["po_header"], None)
    assert "-- 未对应：" in write and "erp_status" in write
    assert "WHERE saiflow_job_id = (SELECT sys__job_id FROM src_document)" in delete


def test_ddl_suggestion():
    from app.sync.examples import ddl_suggestion

    ddl = ddl_suggestion("purchase_order", po_catalog())
    assert "saiflow_job_id text PRIMARY KEY" in ddl
    assert "PRIMARY KEY (saiflow_job_id, row_no)" in ddl
    assert "grand_total numeric(18,2)" in ddl
    assert "order_date date" in ddl and "qty numeric" in ddl
    assert "CREATE TABLE purchase_order_header" in ddl
    assert "CREATE TABLE purchase_order_items_goods" in ddl


@pytest.mark.parametrize(
    "kind,names,detail",
    [
        ("HEADER", ["po_header"], None),
        ("HEADER_LINES", ["po_header", "po_lines"], "items.goods"),
        ("LINES", ["po_lines"], "items.goods"),
        ("BLANK", [], None),
    ],
)
@pytest.mark.parametrize("mode", ["FIELDS", "SQL"])
def test_presets_validate_clean(kind, names, detail, mode):
    from app.sync.examples import preset
    from app.sync.validate import validate_rule

    config = preset(kind, mode, po_catalog(), po_tables(), names, detail)
    if kind == "BLANK":
        assert config["steps"] == []
    else:
        assert not validate_rule(config, po_catalog(), po_tables(), "public").errors


def test_match_group_field_names_and_detail_priority():
    from dataclasses import replace

    from app.sync.examples import auto_match

    tables = po_tables()
    header = tables["po_header"]
    header.columns["vendor_name"] = replace(header.columns["vendor"], name="vendor_name")
    step = {"grain": {"kind": "DOCUMENT"}, "columns": []}
    matched = auto_match(step, po_catalog(), header)
    assert next(c for c in matched["columns"] if c["column"] == "vendor_name")["source"] == {
        "kind": "field",
        "path": "vendor.name",
    }


def test_special_table_names_are_quoted_not_interpolated():
    from dataclasses import replace

    from app.sync.examples import ddl_suggestion, example_sql

    table = replace(po_tables()["po_header"], name='PO"; DROP TABLE other; --')
    write, delete = example_sql(po_catalog(), table, None)
    assert '"PO""; DROP TABLE other; --"' in write and '"PO""; DROP TABLE other; --"' in delete
    assert 'CREATE TABLE "purchase.order_header"' in ddl_suggestion("purchase.order", po_catalog())
