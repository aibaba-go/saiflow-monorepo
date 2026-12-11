from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.sync.catalog import ColumnInfo
from tests.unit.sync.helpers import DATE, INTEGER, NUMERIC_14_2, VARCHAR_3, T


def test_amount_thai_date_and_map():
    from app.sync.values import apply_transforms, coerce

    assert coerce(
        apply_transforms("฿1,234.505", [T("number"), T("round", places=2)]), NUMERIC_14_2
    ) == Decimal("1234.51")
    assert coerce("15/03/2567", DATE) == date(2024, 3, 15)
    assert (
        apply_transforms(
            "Paid", [T("map", values={"Paid": "P", "Unpaid": "U"}, **{"else": "null"})]
        )
        == "P"
    )


@pytest.mark.parametrize("value", ["1e131072", "1e-16384"])
def test_numbers_outside_postgres_numeric_limits_fail(value):
    from app.sync.values import clean_number

    with pytest.raises(ValueError):
        clean_number(value)


def test_large_numeric_precision_is_not_rounded_by_default_context():
    from app.sync.values import coerce

    column = ColumnInfo("n", "numeric", "numeric", None, 29, 0, True, False)
    assert coerce("9" * 29, column) == Decimal("9" * 29)


def test_integer_from_text_fails():
    from app.sync.values import coerce

    with pytest.raises(ValueError):
        coerce("abc", INTEGER)


def test_varchar_length_counts_characters():
    from app.sync.values import coerce

    assert coerce("ไทย", VARCHAR_3) == "ไทย"
    with pytest.raises(ValueError):
        coerce("สวัสดี", VARCHAR_3)


def test_round_half_up_decimal():
    from app.sync.values import apply_transforms

    assert apply_transforms("2.675", [T("round", places=2)]) == Decimal("2.68")


@pytest.mark.parametrize("value", ["(1,234.50)", "(฿1,234.50)", "-$1,234.50"])
def test_parenthesized_negative(value):
    from app.sync.values import clean_number

    assert clean_number(value) == Decimal("-1234.50")


def test_integer_with_nonzero_fraction_fails():
    from app.sync.values import coerce

    assert coerce("2.00", INTEGER) == 2
    with pytest.raises(ValueError):
        coerce("1.5", INTEGER)
    with pytest.raises(ValueError):
        coerce(2**31, INTEGER)


def test_numeric_precision_overflow_fails():
    from app.sync.values import coerce

    col = ColumnInfo("n", "numeric", "numeric", None, 5, 2, True, False)
    assert coerce("999.99", col) == Decimal("999.99")
    for value in ("12345.6", "999.995"):
        with pytest.raises(ValueError):
            coerce(value, col)


def test_timestamp_without_zone_is_bangkok():
    from app.sync.values import param_value

    assert param_value("timestamp", "2026-12-02 10:00") == datetime(2026, 12, 2, 3, tzinfo=UTC)
    assert param_value("timestamp", "2026-12-02T10:00:00+07:00") == datetime(
        2026, 12, 2, 3, tzinfo=UTC
    )


@pytest.mark.parametrize("text,expected", [("是", True), ("NO", False), ("1", True), ("0", False)])
def test_boolean_words(text, expected):
    from app.sync.values import param_value

    assert param_value("bool", text) is expected


def test_left_prefix_suffix_replace_trim_upper():
    from app.sync.values import apply_transforms

    assert apply_transforms("  a   b  ", [T("trim"), T("upper")]) == "A B"
    assert apply_transforms("ABC", [T("lower"), T("left", n=2)]) == "ab"
    assert apply_transforms("abc", [T("replace", find="b", **{"with": "x"})]) == "axc"
    assert (
        apply_transforms("value", [T("prefix", text="pre"), T("suffix", text="end")])
        == "prevalueend"
    )
    assert apply_transforms(None, [T("prefix", text="pre")]) is None
    assert apply_transforms("", [T("suffix", text="end")]) == ""


def test_map_else_keep_null_value():
    from app.sync.values import apply_transforms

    assert apply_transforms(" X ", [T("map", values={"X": "Y"})]) == "Y"
    assert apply_transforms("Z", [T("map", values={"X": "Y"})]) == "Z"
    assert apply_transforms("Z", [T("map", values={}, **{"else": "null"})]) is None
    assert apply_transforms("Z", [T("map", values={}, **{"else": {"value": "U"}})]) == "U"


@pytest.mark.parametrize(
    "value,order,expected",
    [
        ("03/15/2567", "MDY", date(2024, 3, 15)),
        ("2567.03.15", "YMD", date(2024, 3, 15)),
        ("2024-03-15", "DMY", date(2024, 3, 15)),
    ],
)
def test_date_order_and_iso(value, order, expected):
    from app.sync.values import parse_date

    assert parse_date(value, order) == expected


@pytest.mark.parametrize("value", ["NaN", "Infinity", True, {"n": 1}, "1x"])
def test_bad_numbers_rejected(value):
    from app.sync.values import clean_number

    with pytest.raises(ValueError):
        clean_number(value)


def test_view_and_parameter_types():
    from app.sync.values import param_value, view_value

    assert view_value("integer", "12.0") == 12
    assert view_value("amount", "฿1,200") == Decimal("1200")
    assert view_value("date", "15/03/2567") == date(2024, 3, 15)
    assert view_value("string", 0) == "0"
    assert view_value("integer", " ") is None
    assert param_value("text", None) is None
    assert param_value("text", 12) == "12"
    assert param_value("json", {"a": [1]}).obj == {"a": [1]}
    with pytest.raises(ValueError):
        param_value("bool", "sometimes")


def test_null_and_unsupported_types():
    from app.sync.values import coerce

    assert coerce("", INTEGER) is None
    with pytest.raises(ValueError, match="unsupported_type"):
        coerce("text", ColumnInfo("n", "uuid", "uuid", None, None, None, True, False))
