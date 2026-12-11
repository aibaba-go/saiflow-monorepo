import re
from datetime import date
from decimal import Decimal

import pytest

from tests.unit.sync.helpers import JOB_ID, po_catalog, po_context


def test_document_view_columns_and_types():
    from app.sync.views import view_defs

    doc = view_defs(po_catalog())["src_document"]
    assert ("header__order_date", "date", "header.order_date") in doc.columns
    assert ("summary__grand_total", "numeric", "summary.grand_total") in doc.columns
    assert ("sys__tenant_id", "bigint", "sys.tenant_id") in doc.columns
    assert all(c[0] != "sys__row_no" for c in doc.columns)


def test_detail_view_rows_skip_empty_and_number():
    from app.sync.views import view_defs, view_rows

    ctx = po_context(goods=[{"sku": "A", "qty": "1,200"}, {}, {"sku": "B", "qty": "2"}])
    data = view_rows(
        view_defs(po_catalog())["src_items__goods"], ctx, revoke=False, on_type_error="FAIL"
    )
    assert [r[1] for r in data.rows] == [1, 2]
    assert data.rows[0][0] == JOB_ID and data.rows[0][3] == Decimal("1200")


def test_document_view_thai_date_and_row_count():
    from app.sync.views import view_defs, view_rows

    doc = view_defs(po_catalog())["src_document"]
    row = dict(
        zip(
            (c[0] for c in doc.columns),
            view_rows(doc, po_context(), revoke=False, on_type_error="FAIL").rows[0],
            strict=True,
        )
    )
    assert row["header__order_date"] == date(2024, 3, 15)
    assert row["sys__row_count"] == 2


def test_revoke_fills_only_identity_sys():
    from app.sync.sources import REVOKE_SYS_VARS
    from app.sync.views import view_defs, view_rows

    defs = view_defs(po_catalog())
    doc = defs["src_document"]
    values = view_rows(
        doc, po_context(order_date="invalid"), revoke=True, on_type_error="FAIL"
    ).rows[0]
    present = {c[0] for c, value in zip(doc.columns, values, strict=True) if value is not None}
    assert present == {"sys__" + key for key in REVOKE_SYS_VARS}
    assert (
        view_rows(defs["src_items__goods"], po_context(), revoke=True, on_type_error="FAIL").rows
        == []
    )


def test_long_names_truncated_with_hash():
    from app.sync.views import pg_name

    name = "src_" + "a" * 40 + "__" + "b" * 40
    actual = pg_name(name)
    assert len(actual.encode()) == 63 and re.fullmatch(r".{56}_[0-9a-f]{6}", actual)
    assert pg_name(name) == actual and pg_name(name + "c") != actual
    assert pg_name("src_items__goods") == "src_items__goods"
    assert len(pg_name("ไทย" * 30).encode()) <= 63


def test_type_error_null_and_fail():
    from app.sync.render import RenderError
    from app.sync.views import view_defs, view_rows

    detail = view_defs(po_catalog())["src_items__goods"]
    ctx = po_context(goods=[{"sku": "A", "qty": "invalid"}])
    assert view_rows(detail, ctx, revoke=False, on_type_error="NULL").rows[0][3] is None
    with pytest.raises(RenderError) as exc:
        view_rows(detail, ctx, revoke=False, on_type_error="FAIL")
    assert exc.value.column == "qty" and exc.value.row_no == 1 and exc.value.raw == "invalid"


def test_create_sql_is_temp_on_commit_drop_and_insert_is_bound():
    from app.sync.views import create_sql, insert_sql, view_defs

    doc = view_defs(po_catalog())["src_document"]
    ddl = create_sql(doc).as_string()
    assert ddl.startswith('CREATE TEMP TABLE "src_document"') and ddl.endswith("ON COMMIT DROP")
    assert '"header__order_date" date' in ddl
    insert = insert_sql(doc).as_string()
    assert insert.count("%s") == len(doc.columns)
    assert "PO-0012" not in insert


def test_field_in_sys_group_is_not_a_system_variable():
    from dataclasses import replace

    from app.sync.sources import FieldDef
    from app.sync.views import view_defs, view_rows

    ctx = po_context()
    ctx.catalog = replace(
        ctx.catalog,
        fields={
            **ctx.catalog.fields,
            "sys.custom_flag": FieldDef("sys", "custom_flag", "string", "Custom flag"),
        },
        has_sys_group=True,
    )
    ctx.structured["sys"] = {"custom_flag": "document value"}
    doc = view_defs(ctx.catalog)["src_document"]
    values = view_rows(doc, ctx, revoke=False, on_type_error="FAIL").rows[0]
    assert values[[c[0] for c in doc.columns].index("sys__custom_flag")] == "document value"


def test_view_column_collision_is_an_actionable_issue():
    from dataclasses import replace

    from app.sync.issues import IssueError
    from app.sync.sources import FieldDef
    from app.sync.views import view_defs

    catalog = po_catalog()
    catalog = replace(
        catalog,
        fields={
            **catalog.fields,
            "sys.job_id": FieldDef("sys", "job_id", "string", "Document job ID"),
        },
        has_sys_group=True,
    )
    with pytest.raises(IssueError) as exc:
        view_defs(catalog)
    assert exc.value.issue.code == "sync_view_name_collision" and exc.value.issue.fix


def test_missing_fields_and_empty_detail_table():
    from app.sync.views import view_defs, view_rows

    defs = view_defs(po_catalog())
    ctx = po_context(goods=[], drop_field="header.order_date")
    doc = defs["src_document"]
    row = view_rows(doc, ctx, revoke=False, on_type_error="FAIL").rows[0]
    values = dict(zip((c[0] for c in doc.columns), row, strict=True))
    assert values["header__order_date"] is None and values["sys__row_count"] == 0
    assert view_rows(defs["src_items__goods"], ctx, revoke=False, on_type_error="FAIL").rows == []
