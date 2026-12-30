"""The figures of the three dashboards (FR-REPORT-027, 029, 033..038), computed from the
counted documents. Pure functions over `business_query.Doc`; money is Decimal throughout.

`select` is the only place that decides which documents belong to a figure, so a figure,
the list behind it and its export always have the same total."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from app.business.direction import EXPENSE, SALES
from app.business.periods import Period, month_of

if TYPE_CHECKING:
    from app.repositories.business_query import Doc

ZERO = Decimal("0.00")
AGING = ("not_due", "d1_30", "d31_60", "d61_90", "d90_plus", "no_due_date")
DUE_SOON_DAYS = 30


@dataclass(frozen=True)
class Filters:
    counterparty: str | None = None
    salesman: str | None = None  # "" = documents without a salesman
    month: Period | None = None
    duplicates: bool = False
    # these three look at what is owed on the cut-off date, whatever the period
    aging: str | None = None
    overdue: bool = False
    due_soon: bool = False

    @property
    def owed(self) -> bool:
        return self.aging is not None or self.overdue or self.due_soon


def aging(doc: Doc, cutoff: date) -> str:
    if doc.asof.due_date is None:
        return "no_due_date"
    late = (cutoff - doc.asof.due_date).days
    if late <= 0:
        return "not_due"
    return (
        "d1_30" if late <= 30 else "d31_60" if late <= 60 else "d61_90" if late <= 90 else AGING[4]
    )


def is_overdue(doc: Doc, cutoff: date) -> bool:
    return doc.asof.due_date is not None and doc.asof.due_date < cutoff


def is_due_soon(doc: Doc, cutoff: date) -> bool:
    due = doc.asof.due_date
    return due is not None and cutoff <= due <= cutoff + timedelta(days=DUE_SOON_DAYS)


def outstanding(docs: Iterable[Doc], cutoff: date) -> list[Doc]:
    return [d for d in docs if d.doc_date <= cutoff and d.asof.unpaid > 0]


def select(docs: Iterable[Doc], period: Period, cutoff: date, f: Filters) -> list[Doc]:
    if f.owed:
        found = outstanding(docs, cutoff)
    else:
        within = f.month or period
        found = [d for d in docs if within.has(d.doc_date)]
    tests: list[tuple[bool, Callable[[Doc], bool]]] = [
        (f.counterparty is not None, lambda d: d.party_key == f.counterparty),
        (f.salesman is not None, lambda d: (d.salesman or "") == f.salesman),
        (f.duplicates, lambda d: len(d.scan_job_ids) > 1),
        (f.aging is not None, lambda d: aging(d, cutoff) == f.aging),
        (f.overdue, lambda d: is_overdue(d, cutoff)),
        (f.due_soon, lambda d: is_due_soon(d, cutoff)),
    ]
    for wanted, test in tests:
        if wanted:
            found = [d for d in found if test(d)]
    return sorted(found, key=lambda d: (d.doc_date, d.official_at, d.job_id), reverse=True)


def side(docs: Iterable[Doc], direction: str) -> list[Doc]:
    return [d for d in docs if d.direction == direction]


def total(docs: Iterable[Doc], value: Callable[[Doc], Decimal]) -> Decimal:
    return sum((value(d) for d in docs), ZERO)


def base(docs: Iterable[Doc]) -> Decimal:
    return total(docs, lambda d: d.base)


def balance(docs: Iterable[Doc]) -> Decimal:
    docs = list(docs)
    return base(side(docs, SALES)) - base(side(docs, EXPENSE))


def percent(part: Decimal, whole: Decimal) -> str | None:
    """One decimal; None when there is nothing to compare with."""
    if whole == 0:
        return None
    value = (part * 100 / abs(whole)).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return str(value if value else abs(value))


def money(value: Decimal) -> str:
    return f"{value:.2f}"


def change(docs: list[Doc], before: Period, measure: Callable[[list[Doc]], Decimal], now: Decimal):
    """The same measure in another period, None without documents there."""
    then = [d for d in docs if before.has(d.doc_date)]
    if not then:
        return {"from": before.start, "to": before.end, "value": None, "change_pct": None}
    value = measure(then)
    return {
        "from": before.start,
        "to": before.end,
        "value": money(value),
        "change_pct": percent(now - value, value),
    }


def figure(
    docs: list[Doc],
    period: Period,
    before: Period,
    year_before: Period | None,
    measure: Callable[[list[Doc]], Decimal] = base,
) -> dict:
    now = measure([d for d in docs if period.has(d.doc_date)])
    return {
        "value": money(now),
        "previous": change(docs, before, measure, now),
        "year_before": year_before and change(docs, year_before, measure, now),
    }


def trend(docs: list[Doc], year: int, measure: Callable[[list[Doc]], Decimal] = base) -> dict:
    """January to December of a year and of the year before; None = no documents."""

    def months(y: int) -> list[str | None]:
        found: list[list[Doc]] = [[] for _ in range(12)]
        for d in docs:
            if d.doc_date.year == y:
                found[d.doc_date.month - 1].append(d)
        return [money(measure(m)) if m else None for m in found]

    before = months(year - 1)
    return {
        "year": year,
        "values": months(year),
        "previous": before if any(v is not None for v in before) else None,
    }


def ranking(
    docs: Iterable[Doc], top: int | None, value: Callable[[Doc], Decimal] = lambda d: d.base
) -> list[dict]:
    """The other parties by amount, with their share of all of them."""
    groups: dict[str, list[Doc]] = defaultdict(list)
    for d in docs:
        groups[d.party_key].append(d)
    whole = sum((total(g, value) for g in groups.values()), ZERO)
    rows = sorted(
        ((total(g, value), key, g) for key, g in groups.items()),
        key=lambda r: (-r[0], r[2][0].party_name, r[1]),
    )
    return [
        {
            "counterparty": key,
            "name": g[0].party_name,
            "documents": len(g),
            "amount": money(amount),
            "share_pct": percent(amount, whole),
        }
        for amount, key, g in rows[:top]
        if amount != 0
    ]


def top_share(docs: Iterable[Doc], top: int) -> str | None:
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for d in docs:
        sums[d.party_key] += d.base
    return percent(sum(sorted(sums.values(), reverse=True)[:top], ZERO), sum(sums.values(), ZERO))


def owed(docs: Iterable[Doc], cutoff: date) -> dict:
    """Payable or receivable on the cut-off date by age (FR-REPORT-033)."""
    open_docs = outstanding(docs, cutoff)
    buckets: dict[str, list[Doc]] = {key: [] for key in AGING}
    for d in open_docs:
        buckets[aging(d, cutoff)].append(d)
    return {
        "amount": money(total(open_docs, lambda d: d.asof.unpaid)),
        "documents": len(open_docs),
        "aging": [
            {
                "bucket": key,
                "amount": money(total(b, lambda d: d.asof.unpaid)),
                "documents": len(b),
            }
            for key, b in buckets.items()
        ],
    }


def salesmen(docs: Iterable[Doc]) -> list[dict]:
    groups: dict[str, list[Doc]] = defaultdict(list)
    for d in docs:
        groups[d.salesman or ""].append(d)
    rows = sorted(((base(g), name, len(g)) for name, g in groups.items()), key=lambda r: -r[0])
    return [
        {"salesman": name or None, "amount": money(amount), "documents": n}
        for amount, name, n in rows
    ]


def totals(docs: list[Doc]) -> dict:
    return {
        "documents": len(docs),
        "base": money(base(docs)),
        "discount": money(total(docs, lambda d: d.discount)),
        "vat": money(total(docs, lambda d: d.vat)),
        "total": money(total(docs, lambda d: d.total)),
        "paid": money(total(docs, lambda d: d.now.paid)),
        "unpaid": money(total(docs, lambda d: d.now.unpaid)),
        "owed_at_cutoff": money(total(docs, lambda d: d.asof.unpaid)),
    }


def _side_page(
    docs: list[Doc], direction: str, period: Period, cutoff: date, before: Period, yoy
) -> dict:
    mine = side(docs, direction)
    now = [d for d in mine if period.has(d.doc_date)]
    rank = ranking(now, 5 if direction == EXPENSE else 10)
    return {
        "amount": figure(mine, period, before, yoy),
        "documents": len(now),
        "previous_documents": sum(before.has(d.doc_date) for d in mine),
        "trend": trend(mine, period.end.year),
        "ranking": rank,
        "top1_share_pct": top_share(now, 1),
        "top3_share_pct": top_share(now, 3),
        "discount": money(total(now, lambda d: d.discount)),
        "vat": money(total(now, lambda d: d.vat)),
        "owed": owed(mine, cutoff),
        "duplicate_groups": sum(len(d.scan_job_ids) > 1 for d in now),
        "duplicate_scans": sum(len(d.scan_job_ids) for d in now if len(d.scan_job_ids) > 1),
    }


def expense_page(docs: list[Doc], period: Period, cutoff: date, before: Period, yoy) -> dict:
    mine = side(docs, EXPENSE)
    now = [d for d in mine if period.has(d.doc_date)]
    soon = select(mine, period, cutoff, Filters(due_soon=True))
    soon.sort(key=lambda d: (d.asof.due_date or cutoff, d.job_id))
    return _side_page(docs, EXPENSE, period, cutoff, before, yoy) | {
        "discount_ranking": ranking(now, 5, lambda d: d.discount),
        "due_soon": soon,
    }


def sales_page(docs: list[Doc], period: Period, cutoff: date, before: Period, yoy) -> dict:
    mine = side(docs, SALES)
    late = select(mine, period, cutoff, Filters(overdue=True))
    return _side_page(docs, SALES, period, cutoff, before, yoy) | {
        "salesmen": salesmen(d for d in mine if period.has(d.doc_date)),
        "overdue": ranking(late, None, lambda d: d.asof.unpaid),
    }


def overview_page(docs: list[Doc], period: Period, cutoff: date, before: Period, yoy) -> dict:
    now = [d for d in docs if period.has(d.doc_date)]
    sold, bought = side(docs, SALES), side(docs, EXPENSE)
    vat_out = total(side(now, SALES), lambda d: d.vat)
    vat_in = total(side(now, EXPENSE), lambda d: d.vat)
    return {
        "sales": figure(sold, period, before, yoy),
        "expense": figure(bought, period, before, yoy),
        "balance": figure(docs, period, before, yoy, balance),
        "receivable": owed(sold, cutoff),
        "payable": owed(bought, cutoff),
        "vat_output": money(vat_out),
        "vat_input": money(vat_in),
        "vat_net": money(vat_out - vat_in),
        "trend": trend(docs, period.end.year, balance),
        "top_customers": ranking(side(now, SALES), 3),
        "top_suppliers": ranking(side(now, EXPENSE), 3),
        "invoices": sum(d.doc_type == "INVOICE" for d in now),
        "receipts": sum(d.doc_type == "RECEIPT" for d in now),
    }


def parse_month(value: str) -> Period:
    year, month = value.split("-")
    return month_of(int(year), int(month))
