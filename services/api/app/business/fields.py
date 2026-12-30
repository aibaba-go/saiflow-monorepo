"""The standard fields a template can be mapped to (FR-REPORT-040)."""

from dataclasses import dataclass
from typing import Literal

INVOICE, RECEIPT, NONE = "INVOICE", "RECEIPT", "NONE"
DOC_TYPES = (INVOICE, RECEIPT, NONE)

FieldType = Literal["string", "date", "amount"]


@dataclass(frozen=True)
class StandardField:
    key: str
    type: FieldType
    required: bool = False  # must be mapped before a mapping is confirmed


STANDARD_FIELDS: tuple[StandardField, ...] = (
    StandardField("doc_no", "string", True),
    StandardField("doc_date", "date", True),
    StandardField("delivery_date", "date"),
    StandardField("payment_term", "string"),
    StandardField("due_date", "date"),
    StandardField("invoice_refs", "string"),
    StandardField("salesman", "string"),
    StandardField("seller_name", "string", True),
    StandardField("seller_tax_id", "string"),
    StandardField("seller_branch", "string"),
    StandardField("buyer_name", "string", True),
    StandardField("buyer_tax_id", "string"),
    StandardField("buyer_branch", "string"),
    StandardField("discount_amount", "amount"),
    StandardField("base_amount", "amount"),
    StandardField("vat_amount", "amount"),
    StandardField("total_amount", "amount", True),
    StandardField("currency", "string"),
)
BY_KEY = {f.key: f for f in STANDARD_FIELDS}
