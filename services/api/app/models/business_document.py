"""Report summary of invoices and receipts (invoice-receipt-dashboards, ADR-016).

`business_documents` is computed from the confirmed result and can be rebuilt at any time;
the confirmed result stays the original. What a person entered is kept by a rebuild:
`direction_manual`, `counterparty_manual`, `receipt_standalone`, `unpaid_manual`, the payments,
the link states and the counterparties. Duplicates, payment state and aging are never
stored.

Only organizations have rows, so guest claiming (claim_service) never touches them."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

_TS = DateTime(timezone=True)
_MONEY = Numeric(14, 2)

MAPPING_STATES = ("SUGGESTED", "CONFIRMED")
# OK = counted; INCOMPLETE = a needed value is missing; FAILED = the summary could not be
# computed; EXCLUDED = its template no longer counts as an invoice or receipt
DOCUMENT_STATES = ("OK", "INCOMPLETE", "FAILED", "EXCLUDED")
LINK_STATES = ("SUGGESTED", "CONFIRMED", "IGNORED")
PAYMENT_SOURCES = ("MANUAL", "RECEIPT")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class TemplateReportMapping(Base):
    """What a template means for the dashboards (FR-REPORT-040): its document type and
    {standard field: "group.field"}. Only CONFIRMED mappings count."""

    __tablename__ = "template_report_mappings"
    __table_args__ = (
        CheckConstraint(
            "doc_type in ('INVOICE', 'RECEIPT', 'NONE')", name="template_report_mappings_type"
        ),
        CheckConstraint(
            f"status in ({_in(MAPPING_STATES)})", name="template_report_mappings_status"
        ),
    )

    template_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("document_templates.id"), primary_key=True, autoincrement=False
    )
    doc_type: Mapped[str] = mapped_column(Text)
    fields: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # {standard field: [paths of earlier versions]}: documents confirmed before a template
    # field was renamed still have the old path
    fallbacks: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default="SUGGESTED")
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    confirmed_by_user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    confirmed_by_admin_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admin_accounts.id")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(_TS)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class Counterparty(Base):
    """A supplier and / or customer of an organization (FR-REPORT-042)."""

    __tablename__ = "counterparties"
    __table_args__ = (
        CheckConstraint("tax_id is null or tax_id ~ '^[0-9]{13}$'", name="counterparties_tax_id"),
        CheckConstraint("is_supplier or is_customer", name="counterparties_role"),
        Index(
            "uq_counterparties_tax_id",
            "tenant_id",
            "tax_id",
            unique=True,
            postgresql_where=text("tax_id is not null"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(Text)
    tax_id: Mapped[str | None] = mapped_column(Text)
    # numbers its documents also carry, e.g. a misread one or that of a merged entry
    other_tax_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    is_supplier: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_customer: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class CounterpartyName(Base):
    """Every name a counterparty is known by, its main name included. Two counterparties may
    share a name; matching then asks a person (FR-REPORT-043)."""

    __tablename__ = "counterparty_names"
    __table_args__ = (Index("ix_counterparty_names_counterparty", "counterparty_id"),)

    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"), primary_key=True)
    name_key: Mapped[str] = mapped_column(Text, primary_key=True)
    counterparty_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("counterparties.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(Text)


class BusinessDocument(Base):
    __tablename__ = "business_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_type is null or doc_type in ('INVOICE', 'RECEIPT')", name="business_documents_type"
        ),
        CheckConstraint(
            "direction in ('SALES', 'EXPENSE', 'UNKNOWN')", name="business_documents_direction"
        ),
        CheckConstraint(
            "due_source in ('PRINTED', 'DERIVED', 'NONE')", name="business_documents_due_source"
        ),
        CheckConstraint(f"state in ({_in(DOCUMENT_STATES)})", name="business_documents_state"),
        Index("ix_business_documents_period", "tenant_id", "direction", "doc_date"),
        Index("ix_business_documents_number", "tenant_id", "doc_no_key"),
        Index("ix_business_documents_counterparty", "counterparty_id"),
    )

    job_id: Mapped[str] = mapped_column(Text, ForeignKey("ocr_jobs.id"), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    template_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("document_templates.id"), index=True
    )
    # of template_report_mappings; another one = this row waits to be computed again
    mapping_revision: Mapped[int | None] = mapped_column(Integer)
    doc_type: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    issues: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")

    doc_no: Mapped[str | None] = mapped_column(Text)
    doc_no_key: Mapped[str | None] = mapped_column(Text)
    doc_date: Mapped[date | None] = mapped_column(Date)
    payment_term: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    due_source: Mapped[str] = mapped_column(Text, server_default="NONE")
    # cash terms or a receipt that is not due later: paid on its own date (FR-REPORT-044)
    paid_at_issue: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    salesman: Mapped[str | None] = mapped_column(Text)
    seller_name: Mapped[str | None] = mapped_column(Text)
    seller_tax_id: Mapped[str | None] = mapped_column(Text)
    seller_branch: Mapped[str | None] = mapped_column(Text)
    buyer_name: Mapped[str | None] = mapped_column(Text)
    buyer_tax_id: Mapped[str | None] = mapped_column(Text)
    buyer_branch: Mapped[str | None] = mapped_column(Text)
    discount_amount: Mapped[Decimal | None] = mapped_column(_MONEY)
    base_amount: Mapped[Decimal | None] = mapped_column(_MONEY)  # before VAT, after discount
    vat_amount: Mapped[Decimal | None] = mapped_column(_MONEY)
    total_amount: Mapped[Decimal | None] = mapped_column(_MONEY)  # with VAT
    currency: Mapped[str | None] = mapped_column(Text)
    extras: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    direction: Mapped[str] = mapped_column(Text, server_default="UNKNOWN")
    direction_manual: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # a person said such a document is not paid after all; one flagged scan counts for all
    unpaid_manual: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # a receipt whose invoice reference a person overruled (FR-REPORT-028)
    receipt_standalone: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    counterparty_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("counterparties.id"))
    counterparty_manual: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))

    official_at: Mapped[datetime] = mapped_column(_TS)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class ReceiptInvoiceLink(Base):
    """An invoice number a receipt refers to (FR-REPORT-032). The invoice itself is looked up
    when reading, since it may be scanned later."""

    __tablename__ = "receipt_invoice_links"
    __table_args__ = (
        CheckConstraint(f"status in ({_in(LINK_STATES)})", name="receipt_invoice_links_status"),
    )

    receipt_job_id: Mapped[str] = mapped_column(
        Text, ForeignKey("business_documents.job_id", ondelete="CASCADE"), primary_key=True
    )
    invoice_no_key: Mapped[str] = mapped_column(Text, primary_key=True)
    invoice_no: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="SUGGESTED")
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class DocumentPayment(Base):
    """A payment a person recorded (FR-REPORT-031). It counts for every scan of the same
    document, not only for the one it was entered on (FR-REPORT-027)."""

    __tablename__ = "document_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="document_payments_amount"),
        CheckConstraint(f"source in ({_in(PAYMENT_SOURCES)})", name="document_payments_source"),
        CheckConstraint(
            "(source = 'RECEIPT') = (receipt_job_id is not null)",
            name="document_payments_receipt",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"), index=True)
    document_job_id: Mapped[str] = mapped_column(
        Text, ForeignKey("business_documents.job_id"), index=True
    )
    paid_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(_MONEY)
    source: Mapped[str] = mapped_column(Text, server_default="MANUAL")
    receipt_job_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("business_documents.job_id"), index=True
    )
    created_by_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
