import pytest
from pydantic import ValidationError


def test_defaults_match_spec():
    from app.sync.runtime import DEFAULTS

    assert DEFAULTS.model_dump(exclude={"revision", "updated_by_admin_id"}) == {
        "enabled": True,
        "poll_seconds": 5,
        "max_retries": 8,
        "retry_first_seconds": 10,
        "retry_max_seconds": 7200,
        "job_timeout_seconds": 30,
        "statement_timeout_seconds": 10,
        "backfill_max_days": 31,
        "backfill_max_jobs": 10000,
    }
    assert DEFAULTS.revision == 0
    assert DEFAULTS.updated_by_admin_id is None


def test_statement_timeout_above_job_timeout_rejected():
    from app.sync.runtime import DEFAULTS, RuntimeSettings

    with pytest.raises(ValidationError):
        RuntimeSettings(**{**DEFAULTS.model_dump(), "statement_timeout_seconds": 40})


@pytest.mark.parametrize(
    "field,bad",
    [
        ("poll_seconds", 0),
        ("poll_seconds", 61),
        ("max_retries", -1),
        ("max_retries", 21),
        ("retry_first_seconds", 4),
        ("retry_first_seconds", 601),
        ("retry_max_seconds", 59),
        ("retry_max_seconds", 86401),
        ("job_timeout_seconds", 4),
        ("job_timeout_seconds", 121),
        ("statement_timeout_seconds", 0),
        ("statement_timeout_seconds", 61),
        ("backfill_max_days", 0),
        ("backfill_max_days", 367),
        ("backfill_max_jobs", 0),
        ("backfill_max_jobs", 100001),
        ("revision", -1),
    ],
)
def test_out_of_range_rejected(field, bad):
    from app.sync.runtime import DEFAULTS, RuntimeSettings

    with pytest.raises(ValidationError):
        RuntimeSettings(**{**DEFAULTS.model_dump(), field: bad})


def test_retry_delay_doubles_and_caps():
    from app.sync.runtime import DEFAULTS, retry_delay

    assert [retry_delay(DEFAULTS, n) for n in (1, 2, 3, 10, 11)] == [10, 20, 40, 5120, 7200]


def test_default_settings_cannot_be_mutated():
    from app.sync.runtime import DEFAULTS

    with pytest.raises(ValidationError):
        DEFAULTS.poll_seconds = 60
