from datetime import date

import pytest
from pydantic import ValidationError


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"ids": []},
        {"ids": [True]},
        {"ids": [0]},
        {"ids": ["1"]},
        {"ids": list(range(1, 502))},
        {"ids": [1], "filter": {"status": "FINISHED", "before": "2026-11-01"}},
        {"filter": {"status": "PENDING", "before": "2026-11-01"}},
        {"filter": {"status": "FINISHED"}},
    ],
)
def test_delete_selection_rejects_unsafe_shapes(data):
    from app.schemas.sync import SyncEventDeleteIn

    with pytest.raises(ValidationError):
        SyncEventDeleteIn.model_validate(data)


def test_delete_defaults_to_preview_and_preserves_filter():
    from app.schemas.sync import SyncEventDeleteIn

    selected = SyncEventDeleteIn.model_validate({"ids": [1, 2]})
    assert selected.preview is True
    filtered = SyncEventDeleteIn.model_validate(
        {
            "filter": {"target_id": 1, "status": "FINISHED", "before": "2026-11-01"},
            "preview": False,
        }
    )
    assert filtered.filter.before == date(2026, 11, 1) and filtered.preview is False


@pytest.mark.parametrize("ids", [[], [True], [0], ["1"], list(range(1, 502))])
def test_retry_ids_are_bounded_strict_integers(ids):
    from app.schemas.sync import SyncEventRetryIn

    with pytest.raises(ValidationError):
        SyncEventRetryIn.model_validate({"ids": ids})


def test_backfill_rejects_reversed_range():
    from app.schemas.sync import SyncBackfillIn

    with pytest.raises(ValidationError):
        SyncBackfillIn.model_validate({"date_from": "2026-11-10", "date_to": "2026-11-01"})
