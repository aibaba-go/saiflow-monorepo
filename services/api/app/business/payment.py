"""What is paid and what is still owed on a document (FR-REPORT-030, 031, 044)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.business import due_date as due

UNPAID, PARTIAL, PAID = "UNPAID", "PARTIAL", "PAID"
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class Standing:
    settled: bool  # paid on its own date (现结), nothing was recorded
    due_date: date | None
    due_source: str
    paid_on: date | None
    paid: Decimal
    unpaid: Decimal
    status: str


def standing(
    *,
    total: Decimal,
    doc_date: date,
    due_date: date | None,
    due_source: str,
    paid_at_issue: bool,
    unpaid_manual: bool,
    paid: Decimal = ZERO,
    last_paid_on: date | None = None,
) -> Standing:
    """`paid` and `last_paid_on` come from the recorded payments of all scans of the paper."""
    if paid_at_issue and not unpaid_manual and last_paid_on is None:
        return Standing(True, None, due.NONE, doc_date, total, ZERO, PAID)
    if paid_at_issue:
        due_date, due_source = doc_date, due.DERIVED
    unpaid = max(total - paid, ZERO)
    status = PAID if unpaid == 0 else PARTIAL if paid > 0 else UNPAID
    return Standing(False, due_date, due_source, last_paid_on, paid, unpaid, status)
