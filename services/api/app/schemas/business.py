"""Invoices and receipts as the dashboards see them: payment state, payments and payment
suggestions (invoice-receipt-dashboards). Amounts are strings with two decimals."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _positive(value: str) -> str:
    if Decimal(value) == 0:
        raise ValueError("must be above 0")
    return value


Amount = Annotated[
    str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$", max_length=15), AfterValidator(_positive)
]


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paid_on: date
    amount: Amount


class ConfirmLinkIn(BaseModel):
    """Left out: the receipt's date and the smaller of its amount and the unpaid amount."""

    model_config = ConfigDict(extra="forbid")
    paid_on: date | None = None
    amount: Amount | None = None


class DocumentPatchIn(BaseModel):
    """Exactly one choice per request."""

    model_config = ConfigDict(extra="forbid")
    direction: Literal["SALES", "EXPENSE"] | None = None
    counterparty_id: Annotated[int, Field(gt=0, lt=2**63)] | None = None
    standalone: bool | None = None  # count a receipt whose invoice was never scanned
    unpaid: bool | None = None  # a cash document that is not paid after all

    @model_validator(mode="after")
    def one_choice(self) -> "DocumentPatchIn":
        if len(self.model_dump(exclude_none=True)) != 1:
            raise ValueError("exactly one field")
        return self


class PaymentOut(BaseModel):
    id: int
    paid_on: date
    amount: str
    source: Literal["MANUAL", "RECEIPT"]
    receipt_job_id: str | None


class InvoiceLinkOut(BaseModel):
    invoice_no_key: str
    invoice_no: str
    status: Literal["SUGGESTED", "CONFIRMED", "IGNORED"]
    invoice_found: bool
    invoice_job_id: str | None  # null when the caller may not see the invoice
    can_confirm: bool
    suggested_paid_on: date | None
    suggested_amount: str | None
    excess: str | None  # how much the receipt is above what its invoices still owe


class BusinessDocumentOut(BaseModel):
    job_id: str
    counted_job_id: str | None  # the scan of this document the dashboards count
    state: Literal["OK", "INCOMPLETE", "FAILED", "EXCLUDED"]
    issues: list[str]
    doc_type: Literal["INVOICE", "RECEIPT"] | None
    direction: Literal["SALES", "EXPENSE", "UNKNOWN"]
    counterparty_id: int | None
    standalone: bool
    doc_no: str | None
    doc_date: date | None
    total_amount: str | None
    # null when the document is not counted
    status: Literal["UNPAID", "PARTIAL", "PAID"] | None
    due_date: date | None
    due_source: Literal["PRINTED", "DERIVED", "NONE"] | None
    payment_date: date | None
    paid_amount: str | None
    unpaid_amount: str | None
    paid_at_issue: bool  # cash terms, or a receipt that is not due later
    can_edit: bool
    payments: list[PaymentOut]
    links: list[InvoiceLinkOut]
