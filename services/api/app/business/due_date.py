"""The due date of a document: as printed, otherwise from its payment term (FR-REPORT-030)."""

import re
from datetime import date, timedelta

PRINTED, DERIVED, NONE = "PRINTED", "DERIVED", "NONE"
SOURCES = (PRINTED, DERIVED, NONE)
MAX_DAYS = 365

_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_NET = re.compile(r"\bnet\s*(\d{1,4})\b", re.IGNORECASE)
_DAYS = re.compile(r"(\d{1,4})\s*(?:วัน|days?\b)", re.IGNORECASE)
# "เครดิต 30", "Credit Term: 60"; "2/10" is an early-payment discount, "1.5%" interest
_CREDIT = re.compile(r"เครดิต|\bcredit\b|\bterms?\b", re.IGNORECASE)
_CREDIT_DAYS = re.compile(
    r"(?:เครดิต|\bcredit(?:\s*terms?)?|\bterms?)\s*[:.\-]?\s*(\d{1,4})(?![\d.%/])", re.IGNORECASE
)
_ONLY = re.compile(r"\s*(\d{1,4})\s*")
_CASH = re.compile(r"เงินสด|\bcash\b|\bc\.?o\.?d\b", re.IGNORECASE)


def term_days(term: str | None) -> int | None:
    text = (term or "").translate(_THAI_DIGITS)
    found = (
        _NET.search(text)
        or _DAYS.search(text)
        or _CREDIT_DAYS.search(text)
        or _ONLY.fullmatch(text)
    )
    if found:
        days = int(found.group(1))
        return days if days <= MAX_DAYS else None
    return 0 if _CASH.search(text) else None


def paid_at_issue(
    day: date | None,
    due: date | None,
    term: str | None,
    *,
    receipt: bool,
    unreadable: bool = False,
) -> bool:
    """Paid on its own date (FR-REPORT-044): a receipt, or an invoice on cash terms, that is
    not due later. `due` is the printed or derived due date. A receipt on credit whose due
    date nobody can tell (or read: `unreadable`) is owed, not paid."""
    if day is None or (due is not None and due > day):
        return False
    if _CASH.search(term or ""):
        return True
    return receipt and not (due is None and (unreadable or _CREDIT.search(term or "")))


def resolve(day: date | None, printed: date | None, term: str | None) -> tuple[date | None, str]:
    if printed is not None:
        return printed, PRINTED
    days = term_days(term)
    if day is None or days is None:
        return None, NONE
    return day + timedelta(days=days), DERIVED
