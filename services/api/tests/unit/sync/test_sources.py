from datetime import UTC, datetime

import pytest

from tests.unit.sync.helpers import PO_GROUPS, po_context


def test_sys_values_and_missing_field():
    from app.sync.sources import field_value

    ctx = po_context()
    assert ctx.sys["template_code"] == "purchase_order"
    assert ctx.sys["template_version"] == 3
    assert ctx.sys["official_at"] == datetime(2026, 12, 2, 3, tzinfo=UTC)
    assert field_value(ctx, "header.foo") is None
    assert field_value(ctx, "header.po_no") == "PO-0012"


def test_catalog_includes_fields_tables_and_types():
    from app.sync.sources import catalog_from_groups

    cat = catalog_from_groups(PO_GROUPS)
    assert list(cat.fields) == [
        "header.po_no",
        "header.order_date",
        "header.payment",
        "vendor.name",
        "vendor.branch",
        "summary.grand_total",
    ]
    assert cat.fields["summary.grand_total"].type == "amount"
    assert cat.tables["items.goods"].columns[1].key == "qty"
    assert not cat.has_sys_group


def test_doc_prefix_reaches_group_named_sys():
    from app.sync.sources import JobContext, catalog_from_groups, field_value, resolve_param_name

    cat = catalog_from_groups(
        [
            {
                "key": "sys",
                "items": [
                    {"kind": "field", "key": "job_id", "name": "Business ID", "type": "string"},
                ],
            }
        ]
    )
    ctx = JobContext(cat, {"sys": {"job_id": "business"}}, {"job_id": "internal"})
    assert cat.has_sys_group
    assert field_value(ctx, "doc.sys.job_id") == "business"
    assert resolve_param_name(cat, "sys.job_id") == ("sys", "job_id")
    assert resolve_param_name(cat, "doc.sys.job_id") == ("field", "sys.job_id")


def test_detail_rows_skip_all_empty():
    from app.sync.sources import detail_rows

    rows = [{"sku": "A", "qty": 0}, {"sku": " ", "qty": None}, {"sku": "B", "qty": 2}]
    assert detail_rows(po_context(goods=rows), "items.goods") == [rows[0], rows[2]]
    assert detail_rows(po_context(goods=[]), "items.goods") == []
    assert detail_rows(po_context(), "items.missing") == []


@pytest.mark.parametrize("name", ["row.sku", "sys.row_no"])
def test_row_param_rejected(name):
    from app.sync.issues import IssueError
    from app.sync.sources import resolve_param_name

    with pytest.raises(IssueError) as exc:
        resolve_param_name(po_context().catalog, name)
    assert exc.value.issue.code == "sync_param_row_unavailable"


@pytest.mark.parametrize("name", ["header.foo", "sys.unknown", "items.goods", "doc.sys.unknown"])
def test_unknown_param_rejected(name):
    from app.sync.issues import IssueError
    from app.sync.sources import resolve_param_name

    with pytest.raises(IssueError) as exc:
        resolve_param_name(po_context().catalog, name)
    assert exc.value.issue.code == "sync_param_unknown"


def test_issue_response_splits_errors_and_warnings():
    from app.sync.issues import Issue, issues_error

    error = issues_error(
        [
            Issue("missing", "steps[0]", "Missing table"),
            Issue("unmapped", "steps[1]", "Column", severity="warning"),
        ]
    )
    assert error.status == 422
    assert error.details["errors"][0]["location"] == "steps[0]"
    assert error.details["warnings"][0]["code"] == "unmapped"
