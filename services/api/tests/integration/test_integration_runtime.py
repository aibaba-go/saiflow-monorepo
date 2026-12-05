import asyncio

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.errors import AppError
from tests.integration.db_fixtures import login
from tests.integration.tenancy_helpers import admin_client

pytestmark = pytest.mark.integration
PATH = "/api/v1/admin/integration/settings/runtime"


@pytest.fixture
async def integration_admin(api, db):
    client = await admin_client(api, db)
    try:
        yield client
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "values, fields",
    [
        ({"default_page_size": 101, "max_page_size": 100}, {"default_page_size", "max_page_size"}),
        ({"max_page_size": 501}, {"max_page_size"}),
    ],
    ids=["default_larger_than_max_rejected", "max_page_over_500_rejected"],
)
async def test_invalid_save_keeps_values(integration_admin, values, fields):
    before = await integration_admin.get(PATH)
    assert before.status_code == 200, before.text
    body = {k: v for k, v in before.json().items() if k != "limits"}
    result = await integration_admin.put(PATH, json={**body, **values})
    assert result.status_code == 422, result.text
    assert result.json()["code"] == "integration_runtime_invalid"
    assert set(result.json()["fields"]) == fields
    assert (await integration_admin.get(PATH)).json() == before.json()


async def test_save_bumps_revision_and_audits(integration_admin, db):
    response = await integration_admin.get(PATH)
    assert response.status_code == 200, response.text
    before = response.json()
    assert before["log_retention_days"] == 30
    assert before["limits"]["max_page_size"] == {"min": 1, "max": 500, "default": 500}
    body = {k: v for k, v in before.items() if k != "limits"}
    saved = await integration_admin.put(PATH, json={**body, "query_timeout_seconds": 20})
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == before["revision"] + 1
    assert saved.json()["updated_by_admin_id"] is not None
    assert (await integration_admin.get(PATH)).json() == saved.json()
    assert (
        await db.scalar(
            text("SELECT count(*) FROM audit_log WHERE action='integration.runtime.save'")
        )
        == 1
    )


async def test_stale_revision_conflicts(integration_admin):
    response = await integration_admin.get(PATH)
    assert response.status_code == 200, response.text
    body = {k: v for k, v in response.json().items() if k != "limits"}
    assert (await integration_admin.put(PATH, json=body)).status_code == 200
    stale = await integration_admin.put(PATH, json=body)
    assert stale.status_code == 409
    assert stale.json()["code"] == "sync_revision_conflict"


async def test_user_session_gets_401(api, line):
    await login(api, line)
    assert (await api.get(PATH)).status_code == 401
    assert (await api.put(PATH, json={"revision": 0})).status_code == 401


async def test_concurrent_first_save_has_one_winner(db, db_engine):
    from app.integration.runtime import (
        IntegrationRuntime,
        load_integration_runtime,
        save_integration_runtime,
    )

    admin_id = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) "
            "VALUES ('runtime', 'unused') RETURNING id"
        )
    )
    await db.commit()
    maker = create_sessionmaker(db_engine)

    async def attempt():
        async with maker() as session:
            try:
                return await save_integration_runtime(session, IntegrationRuntime(), admin_id)
            except AppError as exc:
                await session.rollback()
                return exc

    results = await asyncio.gather(attempt(), attempt())
    assert sum(isinstance(r, AppError) and r.status == 409 for r in results) == 1
    assert (await load_integration_runtime(db)).revision == 1


async def test_invalid_model_copy_is_revalidated(db):
    from app.integration.runtime import (
        IntegrationRuntime,
        load_integration_runtime,
        save_integration_runtime,
    )

    with pytest.raises(AppError) as error:
        await save_integration_runtime(
            db, IntegrationRuntime().model_copy(update={"max_page_size": 501}), 1
        )
    assert error.value.status == 422
    assert error.value.fields == ["max_page_size"]
    assert await load_integration_runtime(db) == IntegrationRuntime()
