# ruff: noqa: E501
"""The period a period is compared with (FR-REPORT-037)."""

from datetime import date

import pytest

from app.business.periods import Period, compared


def p(a: str, b: str) -> Period:
    return Period(date.fromisoformat(a), date.fromisoformat(b))


@pytest.mark.parametrize(
    ("kind", "chosen", "before", "year_before"),
    [
        ("month", ("2026-11-01", "2026-11-30"), ("2026-10-01", "2026-10-31"), ("2025-11-01", "2025-11-30")),
        ("month", ("2026-01-01", "2026-01-31"), ("2025-12-01", "2025-12-31"), ("2025-01-01", "2025-01-31")),
        ("custom", ("2024-02-01", "2024-02-29"), ("2024-01-01", "2024-01-31"), ("2023-02-01", "2023-02-28")),
        ("mtd", ("2026-12-01", "2026-12-15"), ("2026-11-01", "2026-11-15"), None),
        ("mtd", ("2026-03-01", "2026-03-30"), ("2026-02-01", "2026-02-28"), None),
        ("mtd", ("2026-12-01", "2026-12-31"), ("2026-11-01", "2026-11-30"), ("2025-12-01", "2025-12-31")),
        ("ytd", ("2026-01-01", "2026-12-30"), ("2025-01-01", "2025-12-30"), None),
        ("ytd", ("2024-01-01", "2024-02-29"), ("2023-01-01", "2023-02-28"), None),
        ("ytd", ("2026-01-01", "2026-01-31"), ("2025-01-01", "2025-01-31"), None),
        ("custom", ("2026-10-01", "2026-12-30"), ("2026-07-02", "2026-09-30"), None),
        ("custom", ("2026-12-05", "2026-12-05"), ("2026-12-04", "2026-12-04"), None),
        ("mtd", ("2026-12-05", "2026-12-07"), ("2026-12-02", "2026-12-04"), None),
    ],
)  # fmt: skip
def test_compared(kind, chosen, before, year_before):
    expected = p(*before), year_before and p(*year_before)
    assert compared(p(*chosen), kind) == expected
