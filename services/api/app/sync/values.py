import math
import re
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Any, Literal
from zoneinfo import ZoneInfo

from psycopg.types.json import Json, Jsonb

from app.ocr.templates.normalize import _CURRENCY_RE, BUDDHIST_OFFSET, is_empty
from app.sync.catalog import ColumnInfo
from app.sync.rule_config import Transform

SUPPORTED_TYPES = frozenset(
    {
        "text",
        "character varying",
        "character",
        "smallint",
        "integer",
        "bigint",
        "numeric",
        "real",
        "double precision",
        "date",
        "timestamp without time zone",
        "timestamp with time zone",
        "boolean",
        "json",
        "jsonb",
    }
)
_INT_BITS = {"smallint": 16, "integer": 32, "bigint": 64}
_BANGKOK = ZoneInfo("Asia/Bangkok")


def clean_number(value: Any) -> Decimal:
    if isinstance(value, (bool, dict, list)) or value is None:
        raise ValueError("invalid_number")
    text = _CURRENCY_RE.sub("", str(value)).strip()
    text = re.sub(r"[\s,$€\u200b]+", "", text)
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError("invalid_number") from None
    if not number.is_finite() or number.adjusted() > 131071 or number.as_tuple().exponent < -16383:
        raise ValueError("invalid_number")
    return number


def parse_date(value: Any, order: Literal["DMY", "MDY", "YMD"] = "DMY") -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
        order = "YMD"
    parts = re.split(r"[/.-]", text)
    if len(parts) != 3:
        raise ValueError("invalid_date")
    parsed = dict(zip(order, map(int, parts), strict=True))
    year = parsed["Y"] - BUDDHIST_OFFSET if parsed["Y"] >= 2400 else parsed["Y"]
    return date(year, parsed["M"], parsed["D"])


def _timestamp(value: Any) -> datetime:
    value = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).strip())
    if value.tzinfo is None:
        value = value.replace(tzinfo=_BANGKOK)
    return value.astimezone(UTC)


def _boolean(value: Any) -> bool:
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "是"}:
        return True
    if text in {"false", "0", "no", "否"}:
        return False
    raise ValueError("invalid_boolean")


def _integer(value: Any) -> int:
    number = clean_number(value)
    if number != number.to_integral_value():
        raise ValueError("fractional_integer")
    return int(number)


def apply_transforms(value: Any, transforms: list[Transform]) -> Any:
    for t in transforms:
        if value is None:
            continue
        match t.op:
            case "trim":
                value = re.sub(r"\s+", " ", str(value)).strip()
            case "upper":
                value = str(value).upper()
            case "lower":
                value = str(value).lower()
            case "replace":
                value = str(value).replace(t.find, t.with_)
            case "left":
                value = str(value)[: t.n]
            case "prefix":
                value = t.text + str(value) if not is_empty(value) else value
            case "suffix":
                value = str(value) + t.text if not is_empty(value) else value
            case "map":
                key = str(value).strip()
                if key in t.values:
                    value = t.values[key]
                elif t.else_ == "null":
                    value = None
                elif isinstance(t.else_, dict):
                    value = t.else_["value"]
            case "number":
                value = clean_number(value)
            case "round":
                number = clean_number(value)
                with localcontext() as ctx:
                    ctx.prec = max(
                        28, len(number.as_tuple().digits) + abs(number.adjusted()) + t.places + 2
                    )
                    value = number.quantize(Decimal(1).scaleb(-t.places), rounding=ROUND_HALF_UP)
            case "date":
                value = parse_date(value, t.order)
    return value


def coerce(value: Any, col: ColumnInfo, *, date_order: str = "DMY") -> Any:
    kind = col.data_type
    if kind not in SUPPORTED_TYPES:
        raise ValueError("unsupported_type")
    if is_empty(value):
        return None
    if kind in {"text", "character varying", "character"}:
        text = str(value)
        if col.char_max is not None and len(text) > col.char_max:
            raise ValueError("text_too_long")
        return text
    if kind in _INT_BITS:
        number = _integer(value)
        bits = _INT_BITS[kind]
        if not -(2 ** (bits - 1)) <= number < 2 ** (bits - 1):
            raise ValueError("integer_overflow")
        return number
    if kind == "numeric":
        number = clean_number(value)
        if col.scale is not None:
            with localcontext() as ctx:
                ctx.prec = max(
                    28, len(number.as_tuple().digits) + abs(number.adjusted()) + abs(col.scale) + 2
                )
                number = number.quantize(Decimal(1).scaleb(-col.scale), rounding=ROUND_HALF_UP)
        if col.precision is not None and number.copy_abs() >= Decimal(10) ** (
            col.precision - (col.scale or 0)
        ):
            raise ValueError("numeric_overflow")
        return number
    if kind in {"real", "double precision"}:
        number = float(clean_number(value))
        if not math.isfinite(number):
            raise ValueError("float_overflow")
        return number
    if kind == "date":
        return parse_date(value, date_order)
    if kind.startswith("timestamp"):
        return _timestamp(value)
    if kind == "boolean":
        return _boolean(value)
    return Jsonb(value) if kind == "jsonb" else Json(value)


def view_value(ftype: str, value: Any) -> Any:
    if is_empty(value):
        return None
    match ftype:
        case "integer":
            return coerce(value, ColumnInfo("", "bigint", "int8", None, 64, 0, True, False))
        case "decimal" | "amount":
            return clean_number(value)
        case "date":
            return parse_date(value)
        case _:
            return str(value)


def param_value(
    kind: Literal["text", "int", "number", "date", "timestamp", "bool", "json"], value: Any
) -> Any:
    if is_empty(value):
        return None
    match kind:
        case "text":
            return str(value)
        case "int":
            return view_value("integer", value)
        case "number":
            return clean_number(value)
        case "date":
            return parse_date(value)
        case "timestamp":
            return _timestamp(value)
        case "bool":
            return _boolean(value)
        case "json":
            return Jsonb(value)
    raise ValueError("unsupported_type")
