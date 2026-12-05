import json
from datetime import UTC, datetime

import pytest

from app.errors import AppError
from app.integration.runtime import IntegrationRuntime


def parse(**changes):
    from app.integration.request import parse_query

    return parse_query(
        json.dumps({"ruleCode": "R_00000001", "tenantId": "1", **changes}).encode(),
        "application/json; charset=utf-8",
        IntegrationRuntime(),
    )


def test_from_and_ms_are_equivalent():
    a = parse(**{"from": "2026-12-01 00:00:00"})
    b = parse(timestemp=1796058000000)
    assert a.since == b.since == datetime(2026, 11, 30, 17, tzinfo=UTC)
    assert (a.rule_code, a.tenant_id, a.page, a.page_size) == ("R_00000001", 1, 1, 100)
    assert parse(timestemp=1733270400).since.year == 1970


def test_both_time_fields_rejected():
    with pytest.raises(AppError) as exc:
        parse(**{"from": "2026-12-01 00:00:00", "timestemp": 1796058000000})
    assert exc.value.status == 400 and set(exc.value.fields) == {"from", "timestemp"}


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30 00:00:00",
        "2026-12-01T00:00:00",
        "2026-1-1 00:00:00",
        "0000-01-01 00:00:00",
        None,
    ],
)
def test_invalid_date_rejected(value):
    with pytest.raises(AppError) as exc:
        parse(**{"from": value})
    assert exc.value.status == 400 and exc.value.fields == ["from"]


@pytest.mark.parametrize("value", [True, "1796058000000", 1.5, -1, 253402300800000, None])
def test_timestemp_rejects_bool_string_float_and_out_of_range(value):
    with pytest.raises(AppError) as exc:
        parse(timestemp=value)
    assert exc.value.status == 400 and exc.value.fields == ["timestemp"]


@pytest.mark.parametrize("field", ["stepKey", "appid", "appSecret", "sql", "table", "columns"])
def test_extra_fields_rejected(field):
    with pytest.raises(AppError) as exc:
        parse(**{field: "SECRET_OR_SQL_NOT_ECHOED"})
    assert exc.value.status == 400 and exc.value.fields == [field]
    assert "SECRET_OR_SQL_NOT_ECHOED" not in str(exc.value)


@pytest.mark.parametrize("field", ["ruleCode", "tenantId"])
def test_missing_required(field):
    from app.integration.request import parse_query

    body = {"ruleCode": "R_00000001", "tenantId": "1"}
    del body[field]
    with pytest.raises(AppError) as exc:
        parse_query(json.dumps(body).encode(), "application/json", IntegrationRuntime())
    assert exc.value.fields == [field]


@pytest.mark.parametrize(
    "changes",
    [
        {"page": 0},
        {"page": True},
        {"page": 2**31},
        {"pageSize": 0},
        {"pageSize": 501},
        {"pageSize": "1"},
    ],
)
def test_page_bounds(changes):
    with pytest.raises(AppError) as exc:
        parse(**changes)
    assert exc.value.status == 400


@pytest.mark.parametrize("value", ["01", "abc", 1024, "0", "-1", "9223372036854775808"])
def test_tenant_id_must_name_valid_bigint(value):
    with pytest.raises(AppError) as exc:
        parse(tenantId=value)
    assert exc.value.status == 400 and exc.value.fields == ["tenantId"]


@pytest.mark.parametrize(
    "raw, content_type",
    [
        (b"{}", None),
        (b"{}", "text/plain"),
        (b"no json", "application/json"),
        (b"[]", "application/json"),
        (b"null", "application/json"),
        (b"{}\xff", "application/json"),
    ],
)
def test_invalid_json_and_content_type(raw, content_type):
    from app.integration.request import parse_query

    with pytest.raises(AppError) as exc:
        parse_query(raw, content_type, IntegrationRuntime())
    assert exc.value.status == 400 and exc.value.code == "integration_bad_request"


def test_runtime_page_defaults_and_boundaries():
    from app.integration.request import parse_query

    rt = IntegrationRuntime(default_page_size=5, max_page_size=10)
    raw = b'{"ruleCode":"R_00000001","tenantId":"9223372036854775807"}'
    assert parse_query(raw, "application/json", rt).page_size == 5
    assert parse(timestemp=0).since == datetime(1970, 1, 1, tzinfo=UTC)
    assert parse(timestemp=253402300799999).since == datetime(
        9999, 12, 31, 23, 59, 59, 999000, tzinfo=UTC
    )
