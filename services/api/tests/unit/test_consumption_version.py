from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import SecretStr

DOMAIN = {
    "target_id": 7,
    "schema": "public",
    "mode": "DOCUMENT",
    "main_table": "header",
    "identity_columns": ["id"],
}


@pytest.fixture
def version_settings(settings):
    return settings.model_copy(update={"data_source_key": SecretStr("12" * 32)})


def test_complete_content_version(version_settings):
    from app.integration.consumption_version import canonical, document_digest, version_digest

    header = canonical({"id": "j1", "amount": Decimal("1234.50"), "internal": "hidden"})
    rows = [canonical({"table": "lines", "qty": n}) for n in (2, 5)]
    first = version_digest(version_settings, DOMAIN, [header, *rows])
    assert first == version_digest(version_settings, DOMAIN, [header, *reversed(rows)])
    assert first != version_digest(
        version_settings, DOMAIN, [header, rows[0], canonical({"table": "lines", "qty": 6})]
    )
    assert first != version_digest(version_settings, DOMAIN, [header, *rows, rows[0]])
    assert len(first) == 64 and all(c in "0123456789abcdef" for c in first)
    identity = document_digest(version_settings, DOMAIN, ("j1",))
    assert identity != document_digest(version_settings, {**DOMAIN, "target_id": 8}, ("j1",))
    assert identity != document_digest(version_settings, DOMAIN, (1,))
    assert identity != first


def test_canonical_precision_and_order(version_settings):
    from app.integration.consumption_version import canonical, version_digest

    assert canonical({"a": [1], "b": 2}) == canonical({"b": 2, "a": [1]})
    assert canonical(Decimal("1.00")) == canonical(Decimal("1.0"))
    assert canonical(Decimal("9007199254740993.10")) != canonical(Decimal("9007199254740993.11"))
    assert canonical(True) != canonical(1) != canonical("1")
    assert canonical(datetime(2026, 12, 1, tzinfo=UTC)) == canonical(
        datetime(2026, 12, 1, 7, tzinfo=timezone(timedelta(hours=7)))
    )
    assert version_digest(
        version_settings, DOMAIN, [canonical(9007199254740993)]
    ) != version_digest(version_settings, DOMAIN, [canonical(9007199254740992)])
    with pytest.raises(ValueError):
        canonical(float("nan"))


def test_minimal_identity_cipher_binds_preserved_scope(version_settings):
    from uuid import uuid4

    from app.errors import AppError
    from app.integration.consumption_types import ConsumptionScope
    from app.integration.consumption_version import decrypt_identity, encrypt_identity

    scope = ConsumptionScope(1, 2, 3, "R_TEST")
    record_id = uuid4()
    identity = (
        "private-document",
        9007199254740993,
        Decimal("1234.50"),
        datetime(2026, 12, 1, tzinfo=UTC),
    )
    cipher = encrypt_identity(version_settings, identity, record_id, scope, "a" * 64, "b" * 64)
    assert "private-document" not in cipher
    assert (
        decrypt_identity(version_settings, cipher, record_id, scope, "a" * 64, "b" * 64) == identity
    )
    preserved = ConsumptionScope(1, 2, None, "R_TEST")
    assert (
        decrypt_identity(version_settings, cipher, record_id, preserved, "a" * 64, "b" * 64)
        == identity
    )
    for other_id, other_scope, document_id, version in (
        (uuid4(), scope, "a" * 64, "b" * 64),
        (record_id, ConsumptionScope(9, 2, 3, "R_TEST"), "a" * 64, "b" * 64),
        (record_id, scope, "c" * 64, "b" * 64),
        (record_id, scope, "a" * 64, "c" * 64),
    ):
        with pytest.raises(AppError) as exc:
            decrypt_identity(version_settings, cipher, other_id, other_scope, document_id, version)
        assert exc.value.status == 503


@pytest.mark.parametrize("value", [{"a": [1, 2]}, [1, 2]])
def test_identity_cipher_preserves_json_and_array_values(version_settings, value):
    from uuid import uuid4

    from app.integration.consumption_types import ConsumptionScope
    from app.integration.consumption_version import decrypt_identity, encrypt_identity

    scope, record_id = ConsumptionScope(1, 2, 3, "R_TEST"), uuid4()
    identity = (value,)
    cipher = encrypt_identity(version_settings, identity, record_id, scope, "a" * 64, "b" * 64)
    assert (
        decrypt_identity(version_settings, cipher, record_id, scope, "a" * 64, "b" * 64) == identity
    )


@pytest.mark.parametrize("value", [{"a": [1, 2]}, [1, 2]])
async def test_scans_unhashable_typed_identity(version_settings, value):
    from app.integration.executor import _scan_batch
    from app.integration.query_config import QueryConfig
    from app.integration.runtime import IntegrationRuntime

    cfg = QueryConfig.model_validate(
        {
            "main": {
                "table": "header",
                "identity_columns": ["id"],
                "tenant_column": "tenant_id",
                "columns": [{"column": "amount", "name": "amount"}],
            }
        }
    )
    rows = [{"id": value, "tenant_id": 1, "amount": Decimal("1.00")}]
    candidates = await _scan_batch(
        None, "public", cfg, rows, {}, UTC, IntegrationRuntime(), version_settings, 7, 1
    )
    assert candidates[0].identity == (value,)
    assert len(candidates[0].version) == 64


def test_hmac_key_is_not_app_secret(version_settings):
    from app.integration.consumption_version import canonical, document_digest, version_digest

    other_key = version_settings.model_copy(update={"data_source_key": SecretStr("13" * 32)})
    assert document_digest(version_settings, DOMAIN, ("j1",)) != document_digest(
        other_key, DOMAIN, ("j1",)
    )
    assert version_digest(version_settings, DOMAIN, [canonical(1)]) != version_digest(
        other_key, DOMAIN, [canonical(1)]
    )
