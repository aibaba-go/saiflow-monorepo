"""Seed the Receipt system template (FR-TEMPLATE-015) and the report mappings of the system
templates (FR-REPORT-040): Tax Invoice and Receipt count, Billing Note does not.

A mapping is confirmed only when the template's current version has every field it names:
an admin may have changed the template since it was seeded. Otherwise it is a suggestion.
An existing mapping is never overwritten. Downgrade keeps the template (template versions are
never deleted)."""

import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "saiflow_v3"

_COMMON = {
    "payment_term": "document.payment_term",
    "due_date": "document.due_date",
    "salesman": "document.salesman",
    "seller_name": "seller.name",
    "seller_tax_id": "seller.tax_id",
    "seller_branch": "seller.branch",
    "buyer_name": "buyer.name",
    "buyer_tax_id": "buyer.tax_id",
    "buyer_branch": "buyer.branch",
    "discount_amount": "summary.discount_amount",
    "base_amount": "summary.total_before_vat",
    "vat_amount": "summary.vat_amount",
    "total_amount": "summary.net_total",
}
MAPPINGS = {
    "tax_invoice": (
        "INVOICE",
        {"doc_no": "document.invoice_no", "doc_date": "document.invoice_date", **_COMMON},
    ),
    "receipt": (
        "RECEIPT",
        {
            "doc_no": "document.receipt_no",
            "doc_date": "document.receipt_date",
            "delivery_date": "document.delivery_date",
            "invoice_refs": "document.invoice_refs",
            "currency": "summary.currency",
            **_COMMON,
        },
    ),
    "billing_note": ("NONE", {}),
}


def _load(name: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(f"migration_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def seed(conn) -> None:
    """Safe to run again (a sync Connection)."""
    seeding = _load("0009_ocr_scan_flow.py")
    seeding.SEED_CODES = ("receipt",)
    seeding.seed_templates(conn)
    _load("0014_template_management.py").grant_system_templates(conn)
    for code, (doc_type, fields) in MAPPINGS.items():
        row = conn.execute(
            sa.text(
                f"select t.id, v.groups from {S}.document_templates t "
                f"left join {S}.document_template_versions v on v.id = t.current_version_id "
                "where t.tenant_id is null and t.code = :c and t.deleted_at is null"
            ),
            {"c": code},
        ).first()
        if row is None:
            continue
        paths = {
            f"{group['key']}.{item['key']}"
            for group in row.groups or []
            for item in group["items"]
            if item["kind"] == "field"
        }
        confirmed = set(fields.values()) <= paths
        conn.execute(
            sa.text(
                f"insert into {S}.template_report_mappings "
                "(template_id, doc_type, fields, status, confirmed_at) values "
                "(:t, :d, cast(:f as jsonb), :s, case when :s = 'CONFIRMED' then now() end) "
                "on conflict (template_id) do nothing"
            ),
            {
                "t": row.id,
                "d": doc_type,
                "f": json.dumps(fields),
                "s": "CONFIRMED" if confirmed else "SUGGESTED",
            },
        )


def upgrade() -> None:
    seed(op.get_bind())


def downgrade() -> None:
    op.execute(f"DELETE FROM {S}.template_report_mappings")
