import json
from uuid import UUID

import pytest

from app.errors import AppError

BODY = {
    "ruleCode": "R_CONSUME",
    "tenantId": "1",
    "recordId": "11111111-1111-4111-8111-111111111111",
    "version": "a" * 64,
    "attemptId": "22222222-2222-4222-8222-222222222222",
}


def test_single_item_result_protocol():
    from app.schemas.integration_consumption import parse_result

    value = parse_result(json.dumps(BODY).encode(), "application/json", "SUCCESS")
    assert value.recordId == UUID(BODY["recordId"])
    assert value.tenantId == "1" and value.version == "a" * 64
    failed = parse_result(json.dumps(BODY).encode(), "application/json", "FAILURE")
    assert failed.errorCode == "CLIENT_PROCESSING_FAILED"


@pytest.mark.parametrize(
    "changes",
    [
        {"tenantId": 1},
        {"tenantId": True},
        {"tenantId": "0"},
        {"tenantId": "9223372036854775808"},
        {"version": "a" * 63},
        {"version": "z" * 64},
        {"recordId": "not-a-uuid"},
        {"attemptId": None},
        {"items": [{"secret": "sensitive-business"}]},
        {"errorCode": "password=sensitive-secret"},
        {"password=sensitive-field": "value"},
    ],
)
def test_reports_reject_invalid_references_without_echo(changes):
    from app.schemas.integration_consumption import parse_result

    with pytest.raises(AppError) as error:
        parse_result(json.dumps({**BODY, **changes}).encode(), "application/json", "FAILURE")
    assert error.value.status == 400
    assert "sensitive" not in str(error.value.fields)


def test_success_does_not_accept_failure_classification():
    from app.schemas.integration_consumption import parse_result

    with pytest.raises(AppError):
        parse_result(
            json.dumps({**BODY, "errorCode": "CLIENT_PROCESSING_FAILED"}).encode(),
            "application/json",
            "SUCCESS",
        )
