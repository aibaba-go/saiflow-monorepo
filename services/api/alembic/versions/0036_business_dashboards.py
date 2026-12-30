"""Report summary of invoices and receipts, payments, counterparties and the template report
mapping (invoice-receipt-dashboards, ADR-016).

Downgrade is refused while a payment exists: payments are entered by people and cannot be
computed again from the confirmed results."""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

S = "saiflow_v3"
TS = sa.DateTime(timezone=True)
MONEY = sa.Numeric(14, 2)
TABLES = (
    "document_payments",
    "receipt_invoice_links",
    "business_documents",
    "counterparty_names",
    "counterparties",
    "template_report_mappings",
)


def _fk(target: str, **kw) -> sa.ForeignKey:
    return sa.ForeignKey(f"{S}.{target}", **kw)


def _now(name: str) -> sa.Column:
    return sa.Column(name, TS, server_default=sa.func.now(), nullable=False)


def _flag(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default=sa.text("false"), nullable=False)


def upgrade() -> None:
    app = os.environ.get("DB_APP_USER", "saiflow_v3_app")
    if not app.isascii() or not app.replace("_", "").isalnum():
        raise ValueError("invalid application role")

    op.create_table(
        "template_report_mappings",
        sa.Column(
            "template_id",
            sa.BigInteger(),
            _fk("document_templates.id"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("fields", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("fallbacks", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("status", sa.Text(), server_default="SUGGESTED", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("confirmed_by_user_id", sa.BigInteger(), _fk("users.id")),
        sa.Column("confirmed_by_admin_id", sa.BigInteger(), _fk("admin_accounts.id")),
        sa.Column("confirmed_at", TS),
        _now("updated_at"),
        sa.CheckConstraint(
            "doc_type in ('INVOICE', 'RECEIPT', 'NONE')", name="template_report_mappings_type"
        ),
        sa.CheckConstraint(
            "status in ('SUGGESTED', 'CONFIRMED')", name="template_report_mappings_status"
        ),
        schema=S,
    )

    op.create_table(
        "counterparties",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), _fk("tenants.id"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("tax_id", sa.Text()),
        sa.Column("other_tax_ids", ARRAY(sa.Text()), server_default="{}", nullable=False),
        _flag("is_supplier"),
        _flag("is_customer"),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(
            "tax_id is null or tax_id ~ '^[0-9]{13}$'", name="counterparties_tax_id"
        ),
        sa.CheckConstraint("is_supplier or is_customer", name="counterparties_role"),
        schema=S,
    )
    op.create_index("ix_counterparties_tenant_id", "counterparties", ["tenant_id"], schema=S)
    op.create_index(
        "uq_counterparties_tax_id",
        "counterparties",
        ["tenant_id", "tax_id"],
        unique=True,
        postgresql_where=sa.text("tax_id is not null"),
        schema=S,
    )

    op.create_table(
        "counterparty_names",
        sa.Column("tenant_id", sa.BigInteger(), _fk("tenants.id"), primary_key=True),
        sa.Column("name_key", sa.Text(), primary_key=True),
        sa.Column(
            "counterparty_id",
            sa.BigInteger(),
            _fk("counterparties.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        schema=S,
    )
    op.create_index(
        "ix_counterparty_names_counterparty", "counterparty_names", ["counterparty_id"], schema=S
    )

    op.create_table(
        "business_documents",
        sa.Column("job_id", sa.Text(), _fk("ocr_jobs.id"), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), _fk("tenants.id"), nullable=False),
        sa.Column("template_id", sa.BigInteger(), _fk("document_templates.id")),
        sa.Column("mapping_revision", sa.Integer()),
        sa.Column("doc_type", sa.Text()),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("issues", ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("doc_no", sa.Text()),
        sa.Column("doc_no_key", sa.Text()),
        sa.Column("doc_date", sa.Date()),
        sa.Column("payment_term", sa.Text()),
        sa.Column("due_date", sa.Date()),
        sa.Column("due_source", sa.Text(), server_default="NONE", nullable=False),
        _flag("paid_at_issue"),
        sa.Column("salesman", sa.Text()),
        sa.Column("seller_name", sa.Text()),
        sa.Column("seller_tax_id", sa.Text()),
        sa.Column("seller_branch", sa.Text()),
        sa.Column("buyer_name", sa.Text()),
        sa.Column("buyer_tax_id", sa.Text()),
        sa.Column("buyer_branch", sa.Text()),
        sa.Column("discount_amount", MONEY),
        sa.Column("base_amount", MONEY),
        sa.Column("vat_amount", MONEY),
        sa.Column("total_amount", MONEY),
        sa.Column("currency", sa.Text()),
        sa.Column("extras", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("direction", sa.Text(), server_default="UNKNOWN", nullable=False),
        _flag("direction_manual"),
        _flag("unpaid_manual"),
        _flag("receipt_standalone"),
        sa.Column("counterparty_id", sa.BigInteger(), _fk("counterparties.id")),
        _flag("counterparty_manual"),
        sa.Column("official_at", TS, nullable=False),
        _now("updated_at"),
        sa.CheckConstraint(
            "doc_type is null or doc_type in ('INVOICE', 'RECEIPT')", name="business_documents_type"
        ),
        sa.CheckConstraint(
            "direction in ('SALES', 'EXPENSE', 'UNKNOWN')", name="business_documents_direction"
        ),
        sa.CheckConstraint(
            "due_source in ('PRINTED', 'DERIVED', 'NONE')", name="business_documents_due_source"
        ),
        sa.CheckConstraint(
            "state in ('OK', 'INCOMPLETE', 'FAILED', 'EXCLUDED')", name="business_documents_state"
        ),
        schema=S,
    )
    for name, columns in (
        ("ix_business_documents_period", ["tenant_id", "direction", "doc_date"]),
        ("ix_business_documents_number", ["tenant_id", "doc_no_key"]),
        ("ix_business_documents_counterparty", ["counterparty_id"]),
        ("ix_business_documents_template_id", ["template_id"]),
    ):
        op.create_index(name, "business_documents", columns, schema=S)

    op.create_table(
        "receipt_invoice_links",
        sa.Column(
            "receipt_job_id",
            sa.Text(),
            _fk("business_documents.job_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("invoice_no_key", sa.Text(), primary_key=True),
        sa.Column("invoice_no", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="SUGGESTED", nullable=False),
        _now("updated_at"),
        sa.CheckConstraint(
            "status in ('SUGGESTED', 'CONFIRMED', 'IGNORED')", name="receipt_invoice_links_status"
        ),
        schema=S,
    )

    op.create_table(
        "document_payments",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), _fk("tenants.id"), nullable=False),
        sa.Column("document_job_id", sa.Text(), _fk("business_documents.job_id"), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("source", sa.Text(), server_default="MANUAL", nullable=False),
        sa.Column("receipt_job_id", sa.Text(), _fk("business_documents.job_id")),
        sa.Column("created_by_user_id", sa.BigInteger(), _fk("users.id"), nullable=False),
        _now("created_at"),
        sa.CheckConstraint("amount > 0", name="document_payments_amount"),
        sa.CheckConstraint("source in ('MANUAL', 'RECEIPT')", name="document_payments_source"),
        sa.CheckConstraint(
            "(source = 'RECEIPT') = (receipt_job_id is not null)", name="document_payments_receipt"
        ),
        schema=S,
    )
    for column in ("tenant_id", "document_job_id", "receipt_job_id"):
        op.create_index(f"ix_document_payments_{column}", "document_payments", [column], schema=S)

    for table in TABLES:
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON {S}.{table} TO "{app}"')


def downgrade() -> None:
    op.execute(f"LOCK TABLE {S}.document_payments IN ACCESS EXCLUSIVE MODE")
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.document_payments) THEN "
        "RAISE EXCEPTION 'recorded payments prevent downgrade'; END IF; END $$"
    )
    for table in TABLES:
        op.drop_table(table, schema=S)
