from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.errors import AppError
from app.ocr.templates import normalize
from app.services import result_service

GROUPS = [
    {
        "key": "document",
        "items": [{"kind": "field", "key": "invoice_date", "type": "date", "required": True}],
    },
    {
        "key": "goods",
        "items": [
            {
                "kind": "table",
                "key": "line_items",
                "columns": [
                    {"key": "quantity", "type": "integer", "role": "quantity"},
                    {"key": "unit_price", "type": "amount", "role": "unit_price"},
                    {"key": "amount", "type": "amount", "role": "line_total"},
                ],
            }
        ],
    },
]


def content(date="2026-02-28", quantity=3):
    return {
        "document": {"invoice_date": date},
        "goods": {
            "line_items": [{"quantity": quantity, "unit_price": "100.00", "amount": "310.00"}]
        },
    }


@pytest.fixture
def confirmation(monkeypatch):
    db = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(registered_at=True)),
        flush=AsyncMock(),
        add=Mock(),
    )
    monkeypatch.setattr(
        result_service.metering_service, "may_confirm", AsyncMock(return_value=True)
    )
    principal = SimpleNamespace(kind="user", user_id=1)
    ctx = SimpleNamespace(tenant_id=1, user_id=1)
    job = SimpleNamespace(id="j", status="SUCCEEDED", review_status="EDITED", confirmed_at=None)
    current = SimpleNamespace(id="r", version=2, structured=content(), mapping_id=None)
    monkeypatch.setattr(
        result_service.mapping_service, "next_version_no", AsyncMock(return_value=3)
    )
    monkeypatch.setattr(result_service.change_log, "record_save", AsyncMock())
    tpl = SimpleNamespace(id=1, name="Tax Invoice", groups=GROUPS)
    monkeypatch.setattr(result_service, "_may_edit", lambda *_: None)
    monkeypatch.setattr(
        result_service.mapping_service, "current_version", AsyncMock(return_value=current)
    )
    monkeypatch.setattr(result_service, "_template", AsyncMock(return_value=tpl))
    monkeypatch.setattr(result_service, "_mapping_state", AsyncMock(return_value=None))
    monkeypatch.setattr(result_service, "_match", AsyncMock(return_value=None))
    monkeypatch.setattr(result_service.review_service, "review_state", AsyncMock(return_value={}))

    async def on_confirm(_db, _ctx, confirmed_job, _target):
        confirmed_job.review_status = "CONFIRMED"

    monkeypatch.setattr(result_service.review_service, "on_confirm", on_confirm)
    return db, ctx, principal, job, current


async def test_confirm_rejects_latest_invalid_fields_without_writing(confirmation):
    db, ctx, principal, job, current = confirmation
    with pytest.raises(AppError) as caught:
        await result_service.save(
            db,
            ctx,
            principal,
            job,
            expected_version=2,
            structured=content("31/02/2026", "abc"),
            confirm=True,
        )
    assert (caught.value.status, caught.value.code) == (422, "field_format_invalid")
    assert caught.value.fields == [
        "structured.document.invoice_date",
        "structured.goods.line_items[0].quantity",
    ]
    assert current.structured == content()
    assert job.confirmed_at is None and job.review_status == "EDITED"
    db.add.assert_not_called()
    db.flush.assert_not_awaited()


async def test_amount_difference_remains_a_warning_when_confirmed(confirmation):
    db, ctx, principal, job, current = confirmation
    assert normalize.type_warnings(GROUPS, current.structured) == []
    out, _ = await result_service.save(
        db,
        ctx,
        principal,
        job,
        expected_version=2,
        structured=None,
        confirm=True,
    )
    assert out["confirmed"] is True
    assert out["amount_issues"] == [
        {"path": "goods.line_items[0].amount", "computed": "300.00", "recognised": "310.00"}
    ]
