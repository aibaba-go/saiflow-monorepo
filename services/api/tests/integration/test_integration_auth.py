from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.errors import AppError
from app.integration.request import ParsedQuery
from app.models import Tenant, User
from tests.integration.test_integration_apps import PATH, create
from tests.integration.test_integration_apps import grant as _grant
from tests.integration.test_integration_publish import po_target as _po_target
from tests.integration.test_integration_publish import publish
from tests.integration.test_integration_publish import reader_case as _reader_case
from tests.integration.test_integration_publish import rule_case as _rule_case
from tests.integration.test_integration_publish import sync_admin as _sync_admin
from tests.integration.test_sync_api_rules import create_rule

pytestmark = pytest.mark.integration
po_target = _po_target
reader_case = _reader_case
rule_case = _rule_case
sync_admin = _sync_admin
grant = _grant


@pytest.fixture
async def auth_case(sync_admin, grant, db, api):
    saved = await create(sync_admin, grants=[grant])
    code = await db.scalar(
        text("SELECT rule_code FROM sync_rules WHERE id=:id"), {"id": grant["rule_id"]}
    )
    return saved, api.app.state.settings, ParsedQuery(code, grant["tenant_id"], None, 1, 100)


async def auth(db, case, secret=None):
    from app.integration.auth import authenticate

    saved, settings, _ = case
    return await authenticate(db, settings, saved["appid"], secret or saved["app_secret"])


async def test_missing_wrong_body_only_or_disabled_returns_401(db, auth_case):
    from app.integration.auth import authenticate

    saved, settings, _ = auth_case
    failures = []
    for appid, secret in (
        (None, None),
        ("", ""),
        (" ", " "),
        (None, saved["app_secret"]),
        (saved["appid"], None),
        ("app_unknown", saved["app_secret"]),
        (saved["appid"], "incorrect"),
        (saved["appid"], "密钥"),
    ):
        with pytest.raises(AppError) as caught:
            await authenticate(db, settings, appid, secret)
        error = caught.value
        assert error.status == 401 and error.code == "integration_unauthorized"
        assert "appSecret" not in str(error) + error.message_key
        failures.append((error.code, error.message_key, error.fields))
    await db.execute(text("UPDATE integration_apps SET enabled=false"))
    await db.commit()
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    failures.append((caught.value.code, caught.value.message_key, caught.value.fields))
    assert caught.value.status == 401 and len(set(failures)) == 1


async def test_valid_secret_and_fresh_disable_on_same_session(db, auth_case, reader_case):
    saved, _, _ = auth_case
    assert (await auth(db, auth_case)).id == saved["id"]
    async with reader_case[0].maker() as writer:
        await writer.execute(text("UPDATE integration_apps SET enabled=false"))
        await writer.commit()
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    assert caught.value.status == 401


async def test_grants_are_pairs_not_cartesian(sync_admin, reader_case, grant, db, api):
    from app.integration.auth import authenticate, resolve_entry

    second = await create_rule(sync_admin, *reader_case, name="Second rule")
    response = await publish(sync_admin, second)
    assert response.status_code == 200, response.text
    second = response.json()
    owner = User(display_name="Second owner", registered_at=datetime.now(UTC))
    db.add(owner)
    await db.flush()
    tenant = Tenant(kind="personal", owner_user_id=owner.id)
    db.add(tenant)
    await db.commit()
    saved = await create(
        sync_admin, grants=[grant, {"tenant_id": tenant.id, "rule_id": second["id"]}]
    )
    app = await authenticate(db, api.app.state.settings, saved["appid"], saved["app_secret"])
    first_code = await db.scalar(
        text("SELECT rule_code FROM sync_rules WHERE id=:id"), {"id": grant["rule_id"]}
    )
    for tenant_id, code in ((grant["tenant_id"], first_code), (tenant.id, second["rule_code"])):
        rule, target, config = await resolve_entry(db, app, code, tenant_id)
        assert rule.rule_code == code and target.id == second["target_id"]
        assert config.main.table == "po_header"
    for tenant_id, code in ((grant["tenant_id"], second["rule_code"]), (tenant.id, first_code)):
        with pytest.raises(AppError) as caught:
            await resolve_entry(db, app, code, tenant_id)
        assert caught.value.status == 403 and caught.value.code == "integration_forbidden"


@pytest.mark.parametrize("change", ["api_published=false", "status='DELETING'", "rule_code=NULL"])
async def test_unpublished_and_deleting_return_404(db, auth_case, change):
    from app.integration.auth import resolve_entry

    app = await auth(db, auth_case)
    await db.execute(text("UPDATE sync_rules SET " + change))
    await db.commit()
    with pytest.raises(AppError) as caught:
        await resolve_entry(db, app, auth_case[2].rule_code, auth_case[2].tenant_id)
    assert caught.value.status == 404


@pytest.mark.parametrize("status", ["PAUSED", "DISABLED"])
async def test_paused_rule_still_resolves(db, auth_case, status):
    from app.integration.auth import resolve_entry

    await db.execute(text("UPDATE sync_rules SET status=:status"), {"status": status})
    await db.commit()
    app = await auth(db, auth_case)
    rule, _, _ = await resolve_entry(db, app, auth_case[2].rule_code, auth_case[2].tenant_id)
    assert rule.status == status


async def test_disabled_target_returns_503(db, auth_case):
    from app.integration.auth import resolve_entry

    await db.execute(text("UPDATE sync_targets SET status='DISABLED'"))
    await db.commit()
    with pytest.raises(AppError) as caught:
        await resolve_entry(
            db, await auth(db, auth_case), auth_case[2].rule_code, auth_case[2].tenant_id
        )
    assert caught.value.status == 503 and caught.value.code == "integration_unavailable"


async def test_target_without_reader_resolves_with_write_account(db, auth_case):
    from app.integration.auth import resolve_entry

    await db.execute(
        text("UPDATE sync_targets SET reader_username=NULL, reader_password_cipher=NULL")
    )
    await db.commit()
    _, target, _ = await resolve_entry(
        db, await auth(db, auth_case), auth_case[2].rule_code, auth_case[2].tenant_id
    )
    assert target.reader_username is None


async def rotate(client, saved, expires):
    response = await client.post(
        f"{PATH}/{saved['id']}/rotate",
        json={
            "previous_expires_at": expires,
            "revision": saved["revision"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_previous_secret_valid_until_expiry(sync_admin, db, auth_case):
    from app.integration.auth import authenticate

    saved, settings, _ = auth_case
    rotated = await rotate(sync_admin, saved, (datetime.now(UTC) + timedelta(hours=1)).isoformat())
    assert (await auth(db, auth_case)).id == saved["id"]
    assert (await authenticate(db, settings, saved["appid"], rotated["app_secret"])).id == saved[
        "id"
    ]
    await db.execute(
        text("UPDATE integration_apps SET previous_secret_expires_at=now()-interval '1s'")
    )
    await db.commit()
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    assert caught.value.status == 401


async def test_previous_secret_expiry_uses_database_clock(sync_admin, db, auth_case, monkeypatch):
    saved, _, _ = auth_case
    await rotate(sync_admin, saved, (datetime.now(UTC) + timedelta(hours=1)).isoformat())
    await db.execute(
        text("UPDATE integration_apps SET previous_secret_expires_at=now()-interval '1s'")
    )
    await db.commit()
    monkeypatch.setattr("app.clock.utcnow", lambda: datetime(2000, 1, 1, tzinfo=UTC))
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    assert caught.value.status == 401


async def test_immediate_rotation_rejects_old(sync_admin, db, auth_case):
    saved, _, _ = auth_case
    await rotate(sync_admin, saved, None)
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    assert caught.value.status == 401


async def test_corrupt_secret_fails_closed(db, auth_case):
    await db.execute(text("UPDATE integration_apps SET secret_cipher='invalid'"))
    await db.commit()
    with pytest.raises(AppError) as caught:
        await auth(db, auth_case)
    assert caught.value.status == 503 and caught.value.code == "integration_unavailable"


async def test_malformed_query_config_is_unavailable(db, auth_case):
    from app.integration.auth import resolve_entry

    await db.execute(text("UPDATE sync_rules SET query_config='{}'::jsonb"))
    await db.commit()
    with pytest.raises(AppError) as caught:
        await resolve_entry(
            db, await auth(db, auth_case), auth_case[2].rule_code, auth_case[2].tenant_id
        )
    assert caught.value.status == 503
