from dataclasses import asdict

import pytest

from app.errors import AppError


def draft(**changes):
    from app.sync.connection import TargetDraft

    return TargetDraft(
        **{
            "name": "PO",
            "description": "",
            "host": "db.invalid",
            "port": 5432,
            "database": "saiflow_sync",
            "schema": "public",
            "username": "writer",
            "password": "hidden-password",
            "ssl_mode": "disable",
            **changes,
        }
    )


async def test_disable_ssl_only_for_platform_host(settings):
    from app.sync.connection import check_target

    settings = settings.model_copy(update={"data_source_allowed_hosts": "sync.invalid"})
    result = await check_target(settings, draft(host="sync.invalid"), "secret", [])
    assert not result.ok
    assert result.items[0].code == "host" and not result.items[0].ok
    assert all(i.detail == "skipped" for i in result.items[1:])


async def test_host_not_allowed(settings):
    from app.sync.connection import check_target

    result = await check_target(
        settings, draft(host="unlisted.invalid", ssl_mode="require"), "secret", []
    )
    assert not result.ok and not result.items[0].ok
    assert "secret" not in str(asdict(result))


async def test_link_local_resolution_rejected(settings, monkeypatch):
    from app.sync import connection

    async def addresses(host, port):
        return ["169.254.169.254"]

    monkeypatch.setattr(connection, "_addresses", addresses)
    result = await connection.check_target(settings, draft(), "secret", [])
    assert not result.items[0].ok


async def test_platform_localhost_accepts_ipv6_loopback(settings):
    from app.sync.connection import _target_address

    settings = settings.model_copy(update={"db_host": "localhost"})
    address = await _target_address(settings, draft(host="localhost"))
    assert address in {"::1", "127.0.0.1"}


@pytest.mark.parametrize("address", ["::", "fe80::1", "ff02::1", "240.0.0.1"])
async def test_platform_host_still_rejects_unsafe_addresses(settings, monkeypatch, address):
    from app.sync import connection

    async def addresses(host, port):
        return [address]

    monkeypatch.setattr(connection, "_addresses", addresses)
    with pytest.raises(AppError) as denied:
        await connection._target_address(settings, draft())
    assert denied.value.code == "sync_host_denied"


async def test_external_allowlist_does_not_allow_ipv6_loopback(settings, monkeypatch):
    from app.sync import connection

    settings = settings.model_copy(update={"data_source_allowed_hosts": "sync.invalid"})

    async def addresses(host, port):
        return ["::1"]

    monkeypatch.setattr(connection, "_addresses", addresses)
    with pytest.raises(AppError) as denied:
        await connection._target_address(settings, draft(host="sync.invalid", ssl_mode="require"))
    assert denied.value.code == "sync_host_denied"


def test_session_options_values():
    from app.sync.connection import session_options
    from app.sync.runtime import DEFAULTS

    assert session_options("public", DEFAULTS) == (
        "-c statement_timeout=10000 -c lock_timeout=3000 "
        "-c search_path=public -c idle_in_transaction_session_timeout=35000"
    )


def test_schema_cannot_inject_session_options():
    from app.sync.connection import session_options
    from app.sync.runtime import DEFAULTS

    with pytest.raises(AppError):
        session_options("public\x00 -c statement_timeout=0", DEFAULTS)


def test_password_is_not_in_draft_repr():
    assert "hidden-password" not in repr(draft())


def test_target_defaults_use_platform_host(settings):
    from app.services.sync_target_service import defaults

    assert defaults(settings) == {
        "host": "db.invalid",
        "port": 5432,
        "database": "saiflow_sync",
        "schema": "public",
        "username": "saiflow_sync_writer",
        "ssl_mode": "disable",
    }


async def test_target_check_requires_master_key(settings):
    from app.services.sync_target_service import test_target

    with pytest.raises(AppError) as denied:
        await test_target(None, settings, draft())
    assert denied.value.status == 503


async def test_catalog_cache_tracks_revision_and_expiry(monkeypatch):
    from app.sync import catalog

    now = [0]
    monkeypatch.setattr(catalog.time, "monotonic", lambda: now[0])
    cache = catalog.CatalogCache()
    calls = []

    async def loader():
        calls.append(1)
        return {"po": len(calls)}

    assert await cache.get(1, 1, loader) == {"po": 1}
    assert await cache.get(1, 1, loader) == {"po": 1}
    assert await cache.get(1, 2, loader) == {"po": 2}
    now[0] = 61
    assert await cache.get(1, 2, loader) == {"po": 3}
