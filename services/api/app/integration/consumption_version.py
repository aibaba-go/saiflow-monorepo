import hashlib
import hmac
import json
import math
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.config import Settings
from app.errors import AppError


def _typed(value: Any, session_tz: tzinfo) -> Any:
    if value is None:
        return ["null"]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, int):
        return ["int", str(value)]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite numeric")
        number = format(value, "f")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        return ["decimal", "0" if value == 0 else number]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("nonfinite numeric")
        return ["float", repr(value)]
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=session_tz)
        return ["datetime", aware.astimezone(UTC).isoformat()]
    if isinstance(value, date):
        return ["date", value.isoformat()]
    if isinstance(value, time):
        if value.tzinfo:
            value = datetime.combine(date(2000, 1, 1), value).astimezone(UTC).time()
            return ["timetz", value.isoformat()]
        return ["time", value.isoformat()]
    if isinstance(value, timedelta):
        return [
            "interval",
            str((value.days * 86400 + value.seconds) * 1000000 + value.microseconds),
        ]
    if isinstance(value, UUID):
        return ["uuid", str(value)]
    if isinstance(value, dict):
        return ["object", {key: _typed(item, session_tz) for key, item in value.items()}]
    if isinstance(value, (list, tuple)):
        return ["array", [_typed(item, session_tz) for item in value]]
    return [type(value).__qualname__, str(value)]


def canonical(value: Any, session_tz: tzinfo = UTC) -> bytes:
    return json.dumps(
        _typed(value, session_tz),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def _key(settings: Settings, purpose: bytes) -> bytes:
    try:
        key = (
            bytes.fromhex(settings.data_source_key.get_secret_value())
            if settings.data_source_key
            else b""
        )
        if len(key) != 32:
            raise ValueError
    except ValueError:
        raise AppError(503, "integration_unavailable", "error.integration_unavailable") from None
    return hmac.digest(key, b"saiflow:consumption:v1:" + purpose, "sha256")


def document_digest(settings: Settings, domain: dict[str, Any], identity: tuple[Any, ...]) -> str:
    return hmac.new(
        _key(settings, b"identity"), canonical([domain, identity]), hashlib.sha256
    ).hexdigest()


class VersionBuilder:
    def __init__(self):
        self.digests: list[bytes] = []

    def add(self, row: bytes) -> None:
        self.digests.append(hashlib.sha256(row).digest())

    def finish(self, settings: Settings, domain: dict[str, Any]) -> str:
        value = hmac.new(_key(settings, b"version"), canonical(domain), hashlib.sha256)
        for digest in sorted(self.digests):
            value.update(digest)
        return value.hexdigest()


def version_digest(settings: Settings, domain: dict[str, Any], rows: Iterable[bytes]) -> str:
    builder = VersionBuilder()
    for row in rows:
        builder.add(row)
    return builder.finish(settings, domain)


def _identity_context(record_id, scope, document_id: str, version: str) -> bytes:
    return canonical(
        [str(record_id), scope.app_id, scope.tenant_id, scope.rule_code, document_id, version]
    )


def encrypt_identity(
    settings: Settings, identity: tuple[Any, ...], record_id, scope, document_id: str, version: str
) -> str:
    from app.services.data_source_security import encrypt_secret

    return encrypt_secret(
        settings,
        canonical(identity).decode(),
        _identity_context(record_id, scope, document_id, version),
    )


def _restore(value: Any) -> Any:
    kind = value[0]
    if kind == "null":
        return None
    item = value[1]
    if kind == "int":
        return int(item)
    if kind == "decimal":
        return Decimal(item)
    if kind == "float":
        return float(item)
    if kind == "datetime":
        return datetime.fromisoformat(item)
    if kind == "date":
        return date.fromisoformat(item)
    if kind in {"time", "timetz"}:
        parsed = time.fromisoformat(item)
        return parsed.replace(tzinfo=UTC) if kind == "timetz" else parsed
    if kind == "interval":
        return timedelta(microseconds=int(item))
    if kind == "uuid":
        return UUID(item)
    if kind == "array":
        return [_restore(v) for v in item]
    if kind == "object":
        return {k: _restore(v) for k, v in item.items()}
    return item


def decrypt_identity(
    settings: Settings, cipher: str, record_id, scope, document_id: str, version: str
) -> tuple[Any, ...]:
    from app.services.data_source_security import decrypt_secret

    try:
        plain = decrypt_secret(
            settings, cipher, _identity_context(record_id, scope, document_id, version)
        )
        return tuple(_restore(json.loads(plain)))
    except (AppError, ValueError, TypeError, IndexError, KeyError):
        raise AppError(503, "integration_unavailable", "error.integration_unavailable") from None
