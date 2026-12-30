"""The chosen period and what it is compared with (FR-REPORT-037)."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Kind = Literal["month", "mtd", "ytd", "custom"]


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    def has(self, day: date) -> bool:
        return self.start <= day <= self.end


def month_of(year: int, month: int) -> Period:
    return Period(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


def is_whole_month(p: Period) -> bool:
    return p == month_of(p.start.year, p.start.month)


def _month_before(day: date) -> Period:
    last = day.replace(day=1) - timedelta(days=1)
    return month_of(last.year, last.month)


def _year_before(day: date) -> date:
    """29 February becomes 28 February."""
    last = calendar.monthrange(day.year - 1, day.month)[1]
    return date(day.year - 1, day.month, min(day.day, last))


def compared(p: Period, kind: Kind) -> tuple[Period, Period | None]:
    """(the period before, the same month a year ago for whole months). `mtd` and `ytd` say
    that the dates are "this month" and "year to date"; they cannot be told from the dates
    alone, since 1 to 15 January is both."""
    if is_whole_month(p) and kind != "ytd":
        return _month_before(p.start), month_of(p.start.year - 1, p.start.month)
    if kind == "mtd" and p.start.day == 1 and p.start.replace(day=1) == p.end.replace(day=1):
        before = _month_before(p.start)
        return Period(before.start, min(before.end, before.start + (p.end - p.start))), None
    if kind == "ytd" and (p.start.month, p.start.day) == (1, 1) and p.start.year == p.end.year:
        return Period(_year_before(p.start), _year_before(p.end)), None
    length = p.end - p.start + timedelta(days=1)
    return Period(p.start - length, p.end - length), None
