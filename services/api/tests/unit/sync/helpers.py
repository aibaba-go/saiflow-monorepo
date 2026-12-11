from datetime import UTC, datetime

from app.sync.catalog import ColumnInfo

JOB_ID = "po-job"
NUMERIC_14_2 = ColumnInfo("total", "numeric", "numeric", None, 14, 2, True, False)
DATE = ColumnInfo("order_date", "date", "date", None, None, None, True, False)
INTEGER = ColumnInfo("qty", "integer", "int4", None, 32, 0, True, False)
VARCHAR_3 = ColumnInfo("name", "character varying", "varchar", 3, None, None, True, False)
PO_GROUPS = [
    {
        "key": "header",
        "name": "Header",
        "items": [
            {"kind": "field", "key": "po_no", "name": "PO number", "type": "string"},
            {"kind": "field", "key": "order_date", "name": "Date", "type": "date"},
            {"kind": "field", "key": "payment", "name": "Payment", "type": "string"},
        ],
    },
    {
        "key": "vendor",
        "name": "Vendor",
        "items": [
            {"kind": "field", "key": "name", "name": "Name", "type": "string"},
            {"kind": "field", "key": "branch", "name": "Branch", "type": "string"},
        ],
    },
    {
        "key": "summary",
        "name": "Summary",
        "items": [
            {"kind": "field", "key": "grand_total", "name": "Total", "type": "amount"},
        ],
    },
    {
        "key": "items",
        "name": "Items",
        "items": [
            {
                "kind": "table",
                "key": "goods",
                "name": "Goods",
                "columns": [
                    {"key": "sku", "name": "SKU", "type": "string"},
                    {"key": "qty", "name": "Quantity", "type": "decimal"},
                    {"key": "unit_price", "name": "Price", "type": "amount"},
                ],
            },
        ],
    },
]


def T(op, **params):
    from app.sync.rule_config import Transform

    return Transform.model_validate({"op": op, **params})


def po_context(
    *,
    po_no="PO-0012",
    order_date="15/03/2567",
    vendor_name="ACME",
    vendor_branch="HQ",
    payment="Paid",
    grand_total="฿1,234.505",
    goods=None,
    drop_field=None,
    **sys_values,
):
    from app.sync.sources import JobContext, catalog_from_groups

    structured = {
        "header": {"po_no": po_no, "order_date": order_date, "payment": payment},
        "vendor": {"name": vendor_name, "branch": vendor_branch},
        "summary": {"grand_total": grand_total},
        "items": {
            "goods": goods
            if goods is not None
            else [
                {"sku": "A", "qty": "1,200", "unit_price": "฿12.00"},
                {"sku": "B", "qty": "2", "unit_price": "3.50"},
            ]
        },
    }
    if drop_field:
        group, key = drop_field.split(".")
        structured[group].pop(key, None)
    at = datetime(2026, 12, 2, 3, tzinfo=UTC)
    values = {
        "job_id": JOB_ID,
        "tenant_id": 1,
        "tenant_name": "ACME",
        "file_name": "PO.pdf",
        "template_code": "purchase_order",
        "template_version": 3,
        "confirmed_by": "1",
        "confirmed_at": at,
        "official_at": at,
        "synced_at": at,
        **sys_values,
    }
    return JobContext(catalog_from_groups(PO_GROUPS), structured, values)


def po_catalog():
    from app.sync.sources import catalog_from_groups

    return catalog_from_groups(PO_GROUPS)


def po_config():
    def mapping(column, kind, **options):
        source = {"kind": kind, **options.pop("source", {})}
        source.update(
            {k: options.pop(k) for k in ("path", "name", "value", "parts") if k in options}
        )
        return {"column": column, "source": source, **options}

    return {
        "revoke": "DELETE",
        "steps": [
            {
                "key": "header",
                "name": "PO header",
                "table": "po_header",
                "mode": "FIELDS",
                "grain": {"kind": "DOCUMENT"},
                "write": "UPSERT",
                "link_column": "saiflow_job_id",
                "columns": [
                    mapping("saiflow_job_id", "sys", name="job_id"),
                    mapping("tenant_id", "sys", name="tenant_id"),
                    mapping(
                        "po_no",
                        "field",
                        path="header.po_no",
                        transforms=[{"op": "trim"}, {"op": "upper"}],
                    ),
                    mapping(
                        "order_date",
                        "field",
                        path="header.order_date",
                        transforms=[{"op": "date", "order": "DMY"}],
                        on_error="NULL",
                    ),
                    mapping(
                        "vendor",
                        "concat",
                        parts=[
                            {"kind": "field", "path": "vendor.name"},
                            {"kind": "const", "value": " / "},
                            {"kind": "field", "path": "vendor.branch"},
                        ],
                        transforms=[{"op": "trim"}],
                    ),
                    mapping(
                        "total_amount",
                        "field",
                        path="summary.grand_total",
                        transforms=[{"op": "number"}, {"op": "round", "places": 2}],
                    ),
                    mapping(
                        "pay_status",
                        "field",
                        path="header.payment",
                        transforms=[
                            {"op": "map", "values": {"Paid": "P", "Unpaid": "U"}, "else": "null"}
                        ],
                        default="U",
                        on_error="NULL",
                    ),
                    mapping("official_at", "sys", name="official_at"),
                ],
            },
            {
                "key": "lines",
                "name": "PO lines",
                "table": "po_lines",
                "mode": "FIELDS",
                "grain": {
                    "kind": "LINE",
                    "table": "items.goods",
                    "skip_empty_rows": True,
                    "require_column": "sku",
                },
                "write": "UPSERT",
                "link_column": "saiflow_job_id",
                "row_no_column": "row_no",
                "columns": [
                    mapping("saiflow_job_id", "sys", name="job_id"),
                    mapping("row_no", "sys", name="row_no"),
                    mapping(
                        "po_no",
                        "field",
                        path="header.po_no",
                        transforms=[{"op": "trim"}, {"op": "upper"}],
                    ),
                    mapping("sku", "row", path="sku", transforms=[{"op": "trim"}]),
                    mapping("qty", "row", path="qty", transforms=[{"op": "number"}]),
                    mapping(
                        "unit_price",
                        "row",
                        path="unit_price",
                        transforms=[{"op": "number"}, {"op": "round", "places": 2}],
                    ),
                ],
            },
        ],
    }


SQL_HEADER = """INSERT INTO po_header (saiflow_job_id, tenant_id, po_no, order_date, vendor,
    total_amount, pay_status, official_at)
SELECT sys__job_id, sys__tenant_id, upper(trim(header__po_no)), header__order_date,
    concat_ws(' / ', vendor__name, vendor__branch), round(summary__grand_total, 2),
    CASE header__payment WHEN 'Paid' THEN 'P' ELSE 'U' END, sys__official_at
FROM src_document
ON CONFLICT (saiflow_job_id) DO UPDATE SET po_no = EXCLUDED.po_no,
    order_date = EXCLUDED.order_date, vendor = EXCLUDED.vendor,
    total_amount = EXCLUDED.total_amount, pay_status = EXCLUDED.pay_status,
    official_at = EXCLUDED.official_at;"""
SQL_HEADER_DELETE = (
    "DELETE FROM po_header WHERE saiflow_job_id = (SELECT sys__job_id FROM src_document)"
)
SQL_LINES = """INSERT INTO po_lines(saiflow_job_id, row_no, po_no, sku, qty, unit_price)
SELECT l.sys__job_id, l.sys__row_no, upper(trim(d.header__po_no)), trim(l.sku),
    l.qty, round(l.unit_price, 2)
FROM src_items__goods l CROSS JOIN src_document d WHERE coalesce(trim(l.sku), '') <> ''"""
SQL_LINES_DELETE = "DELETE FROM po_lines WHERE saiflow_job_id = :sys.job_id"


def po_tables():
    from app.sync.catalog import TableInfo

    def col(name, data_type="text", *, size=None, precision=None, scale=None, nullable=True):
        return ColumnInfo(name, data_type, data_type, size, precision, scale, nullable, False)

    header = [
        col("saiflow_job_id", nullable=False),
        col("tenant_id", "bigint", nullable=False),
        col("po_no", "character varying", size=50, nullable=False),
        col("order_date", "date"),
        col("vendor", "character varying", size=200),
        col("total_amount", "numeric", precision=14, scale=2),
        col("pay_status", "character", size=1),
        col("official_at", "timestamp with time zone", nullable=False),
        col("erp_status"),
    ]
    lines = [
        col("saiflow_job_id", nullable=False),
        col("row_no", "integer", nullable=False),
        col("po_no", "character varying", size=50),
        col("sku", "character varying", size=50, nullable=False),
        col("qty", "numeric", precision=12, scale=3),
        col("unit_price", "numeric", precision=14, scale=2),
    ]
    return {
        "po_header": TableInfo("po_header", {c.name: c for c in header}, [("saiflow_job_id",)]),
        "po_lines": TableInfo(
            "po_lines", {c.name: c for c in lines}, [("saiflow_job_id", "row_no")]
        ),
    }
