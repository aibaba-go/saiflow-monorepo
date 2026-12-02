from datetime import UTC, date, datetime

import pytest

from app.errors import AppError


def test_backfill_bounds_include_both_bangkok_calendar_days():
    from app.services.sync_event_service import backfill_bounds

    start, end = backfill_bounds(date(2026, 11, 1), date(2026, 11, 10), 31)
    assert start == datetime(2026, 10, 31, 17, tzinfo=UTC)
    assert end == datetime(2026, 11, 10, 16, 59, 59, 999999, tzinfo=UTC)


def test_backfill_bounds_reject_32_inclusive_days():
    from app.services.sync_event_service import backfill_bounds

    with pytest.raises(AppError) as error:
        backfill_bounds(date(2026, 11, 1), date(2026, 12, 2), 31)
    assert error.value.status == 422 and error.value.code == "sync_backfill_too_large"


def test_backfill_bounds_accept_last_supported_date_without_next_day_overflow():
    from app.services.sync_event_service import backfill_bounds

    start, end = backfill_bounds(date.max, date.max, 31)
    assert start < end and end.year == 9999
