"""One confirmed result as standard report fields (FR-REPORT-025, 028, 029)."""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.business import due_date as due
from app.business.fields import BY_KEY, RECEIPT
from app.ocr.templates.normalize import normalize_value
from app.services.report_config import THB_ALIASES

MAX_AMOUNT = Decimal("1000000000000")  # numeric(14,2)
_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_NOT_DIGIT = re.compile(r"\D")
_SPACE = re.compile(r"[\s ​]+")
_REFS = re.compile(r"[,;、\n]+")  # invoice numbers contain slashes, dashes and spaces


@dataclass
class Extracted:
    doc_no: str | None = None
    doc_date: date | None = None
    payment_term: str | None = None
    due_date: date | None = None
    due_source: str = due.NONE
    paid_at_issue: bool = False
    invoice_refs: list[str] = field(default_factory=list)
    salesman: str | None = None
    seller_name: str | None = None
    seller_tax_id: str | None = None
    seller_branch: str | None = None
    buyer_name: str | None = None
    buyer_tax_id: str | None = None
    buyer_branch: str | None = None
    discount_amount: Decimal | None = None
    base_amount: Decimal | None = None
    vat_amount: Decimal | None = None
    total_amount: Decimal | None = None
    currency: str = "THB"
    extras: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)


def tax_id(value: Any) -> str | None:
    """A complete 13-digit tax ID, or None; a partly covered number is never completed."""
    digits = _NOT_DIGIT.sub("", str(value or "").translate(_THAI_DIGITS))
    return digits if len(digits) == 13 else None


def name_key(value: str | None) -> str:
    return _SPACE.sub("", value or "").casefold()


def number_key(value: str | None) -> str:
    return _SPACE.sub("", value or "").upper()


def split_refs(value: str | None) -> list[str]:
    found: dict[str, str] = {}
    for part in _REFS.split(value or ""):
        key = number_key(part)
        if any(c.isdigit() for c in key):  # not "-" or "N/A"
            found.setdefault(key, part.strip())
    return list(found.values())


def _header(structured: Any) -> dict[str, Any]:
    """{"group.field": value} of the header fields; tables are left out."""
    out: dict[str, Any] = {}
    for group, items in (structured if isinstance(structured, dict) else {}).items():
        if isinstance(items, dict):
            out.update(
                {f"{group}.{k}": v for k, v in items.items() if not isinstance(v, (list, dict))}
            )
    return out


def extract(
    doc_type: str,
    structured: Any,
    mapping: dict[str, str],
    fallbacks: dict[str, list[str]] | None = None,
) -> Extracted:
    """`mapping` is {standard field: "group.field"}; `fallbacks` are the paths earlier
    template versions used, for documents that do not have the current one. Problems are
    listed in `issues`; an amount or date that cannot be read is None."""
    header = _header(structured)
    mapping = {
        key: next((p for p in (path, *(fallbacks or {}).get(key, ())) if p in header), path)
        for key, path in mapping.items()
    }
    out = Extracted()
    values: dict[str, Any] = {}
    invalid: set[str] = set()
    for key, path in mapping.items():
        spec = BY_KEY.get(key)
        if spec is None:
            continue
        value, warning = normalize_value(spec.type, header.get(path))
        if value is None:
            continue
        if spec.type == "string":
            values[key] = str(value)
        elif warning:
            invalid.add(key)
        elif spec.type == "date":
            values[key] = date.fromisoformat(value)
        elif abs(amount := Decimal(value)) >= MAX_AMOUNT:
            invalid.add(key)
        else:
            values[key] = amount
    if values.get("total_amount", Decimal(0)) < 0:
        invalid.add("total_amount")
        del values["total_amount"]

    for key in (
        "doc_no",
        "payment_term",
        "salesman",
        "seller_name",
        "seller_branch",
        "buyer_name",
        "buyer_branch",
        "vat_amount",
        "total_amount",
        "base_amount",
        "doc_date",
    ):
        setattr(out, key, values.get(key))
    out.seller_tax_id = tax_id(values.get("seller_tax_id"))
    out.buyer_tax_id = tax_id(values.get("buyer_tax_id"))

    if doc_type == RECEIPT:
        out.doc_date = out.doc_date or values.get("delivery_date")
        own = number_key(out.doc_no)
        refs = split_refs(values.get("invoice_refs"))
        out.invoice_refs = [r for r in refs if number_key(r) != own]
    out.due_date, out.due_source = due.resolve(
        out.doc_date, values.get("due_date"), out.payment_term
    )
    out.paid_at_issue = due.paid_at_issue(
        out.doc_date,
        out.due_date,
        out.payment_term,
        receipt=doc_type == RECEIPT,
        unreadable="due_date" in invalid,
    )

    if out.base_amount is None and out.total_amount is not None:
        if "vat_amount" in invalid:  # the total alone would count the VAT as turnover
            out.issues.append("invalid_vat_amount")
        out.base_amount = out.total_amount - (out.vat_amount or Decimal(0))
    if "discount_amount" in values:
        out.discount_amount = abs(values["discount_amount"])

    currency = (values.get("currency") or "THB").upper()
    out.currency = "THB" if currency in THB_ALIASES else currency[:16]

    for key in ("doc_no", "doc_date", "seller_name", "buyer_name", "total_amount"):
        if getattr(out, key) is None:
            out.issues.append(f"{'invalid' if key in invalid else 'missing'}_{key}")
    if out.currency != "THB":
        out.issues.append("currency_not_thb")

    mapped = set(mapping.values())
    out.extras = {p: v for p, v in header.items() if p not in mapped and v not in (None, "")}
    return out
