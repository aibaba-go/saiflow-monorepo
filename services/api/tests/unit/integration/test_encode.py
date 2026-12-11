import json
from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest


def test_amount_bigint_bool_null_json_and_timestamp():
    from app.integration.encode import encode_value

    tz = ZoneInfo("UTC")
    assert encode_value(Decimal("1234.50"), tz) == "1234.50"
    assert encode_value(2**53, tz) == "9007199254740992"
    assert encode_value(-(2**53), tz) == "-9007199254740992"
    assert encode_value(2**53 - 1, tz) == 2**53 - 1
    assert encode_value(True, tz) is True
    assert encode_value(None, tz) is None
    assert encode_value({"a": [1]}, tz) == {"a": [1]}
    assert (
        encode_value(datetime(2026, 12, 4, 3, 15, 26, tzinfo=UTC), tz)
        == "2026-12-04T10:15:26+07:00"
    )
    assert encode_value(datetime(2026, 12, 4, 3, 15, 26), tz) == "2026-12-04T10:15:26+07:00"
    assert (
        encode_value(datetime(2026, 12, 4, 3, 15, 26), ZoneInfo("Asia/Bangkok"))
        == "2026-12-04T03:15:26+07:00"
    )


def test_date_time_uuid_and_unicode():
    from app.integration.encode import dumps, encode_value

    tz = ZoneInfo("UTC")
    assert encode_value(date(2026, 12, 4), tz) == "2026-12-04"
    assert encode_value(time(3, 15, 26, 123), tz) == "03:15:26.000123"
    uuid = UUID("00000000-0000-0000-0000-000000000001")
    assert encode_value(uuid, tz) == str(uuid)
    data = dumps({"name": "泰国", "amount": "1234.50"})
    assert isinstance(data, bytes) and json.loads(data)["name"] == "泰国"
    assert b"\\u" not in data and b": " not in data


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_nonfinite_float_is_not_emitted_as_invalid_json(value):
    from app.integration.encode import dumps

    with pytest.raises(ValueError):
        dumps({"value": value})
