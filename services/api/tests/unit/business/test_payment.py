"""Payment due date, payment date and unpaid amount (FR-REPORT-030, 031, 044)."""

from datetime import date
from decimal import Decimal

import pytest

from app.business import due_date
from app.business.payment import standing

D = Decimal
DAY, LATER = date(2026, 11, 25), date(2026, 12, 25)


@pytest.mark.parametrize(
    ("due", "term", "receipt", "expected"),
    [
        (DAY, "เงินสด", False, True),
        (DAY, "Cash", False, True),
        (LATER, "เงินสด", False, False),  # a later printed due date wins
        (LATER, "เงินสด 30 วัน", False, False),
        (None, None, False, False),  # nothing printed: unknown, not paid
        (DAY, "0 วัน", False, False),
        (None, None, True, True),
        (DAY, None, True, True),
        (LATER, "30", True, False),
    ],
)
def test_paid_at_issue(due, term, receipt, expected):
    assert due_date.paid_at_issue(DAY, due, term, receipt=receipt) is expected


def look(**kw):
    base = {
        "total": D("91676.37"),
        "doc_date": DAY,
        "due_date": LATER,
        "due_source": "PRINTED",
        "paid_at_issue": False,
        "unpaid_manual": False,
    }
    s = standing(**(base | kw))
    return s.due_date, s.paid_on, str(s.paid), str(s.unpaid), s.status


def test_credit_partial_and_full():  # AC-FR-REPORT-044-03
    assert look() == (LATER, None, "0.00", "91676.37", "UNPAID")
    first, last = date(2026, 12, 1), date(2026, 12, 15)
    part = look(paid=D("50000.00"), last_paid_on=first)
    assert part == (LATER, first, "50000.00", "41676.37", "PARTIAL")
    full = look(paid=D("91676.37"), last_paid_on=last)
    assert full == (LATER, last, "91676.37", "0.00", "PAID")


def test_cash_and_changed_to_unpaid():  # AC-FR-REPORT-044-01, 02
    assert look(paid_at_issue=True) == (None, DAY, "91676.37", "0.00", "PAID")
    changed = look(paid_at_issue=True, unpaid_manual=True)
    assert changed == (DAY, None, "0.00", "91676.37", "UNPAID")


def test_never_below_zero():
    assert look(paid=D("100000.00"), last_paid_on=DAY)[3:] == ("0.00", "PAID")


@pytest.mark.parametrize(
    ("term", "days"),
    [
        ("เครดิต 30", 30),
        ("Credit 45", 45),
        ("Credit Term: 60", 60),
        ("2/10 net 30", 30),
        ("เครดิต", None),
        ("30", 30),
    ],
)
def test_credit_terms_without_a_day_word(term, days):
    assert due_date.term_days(term) == days


def test_credit_without_days_is_not_paid():
    assert due_date.paid_at_issue(DAY, None, "เครดิต", receipt=True) is False
    assert due_date.paid_at_issue(DAY, None, "โอนเงิน", receipt=True) is True
