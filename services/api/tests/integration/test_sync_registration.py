# ruff: noqa: F811
from copy import deepcopy

import pytest
from sqlalchemy import select, text

from app.clock import utcnow
from app.models import (
    DocumentTemplate,
    DocumentTemplateVersion,
    OcrJob,
    ResultVersion,
    SyncEvent,
    SyncRule,
    SyncRuleVersion,
    SyncState,
    SyncTarget,
    TemplateMapping,
)
from tests.integration.review_helpers import JOBS, confirm, org_job, review_org, set_level
from tests.integration.test_results import ai_settings, llm, sm  # noqa: F401
from tests.integration.test_reviews import decide

pytestmark = pytest.mark.integration


@pytest.fixture
async def sync_case(api, line, mail, store, sm, ai_settings, llm, db):
    org = await review_org(api, line, mail, db)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    admin = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) VALUES ('sync', 'unused') "
            "RETURNING id"
        )
    )
    target = SyncTarget(
        name="PO",
        host="127.0.0.1",
        port=55432,
        database="saiflow_sync_test",
        username="writer",
        password_cipher="not-used",
        ssl_mode="disable",
        created_by_admin_id=admin,
        updated_by_admin_id=admin,
    )
    db.add(target)
    await db.flush()
    template = await db.scalar(
        select(DocumentTemplate).where(DocumentTemplate.code == "tax_invoice")
    )

    async def make_rule(*, status="ACTIVE", tenant_id=None, name="PO rule"):
        rule = SyncRule(
            name=name,
            target_id=target.id,
            template_id=template.id,
            tenant_id=tenant_id,
            status=status,
            config={},
            created_by_admin_id=admin,
            updated_by_admin_id=admin,
        )
        db.add(rule)
        await db.flush()
        db.add(SyncRuleVersion(rule_id=rule.id, version=1, config={}, created_by_admin_id=admin))
        await db.commit()
        return rule

    yield org, job, target, make_rule


async def events(db):
    return list((await db.scalars(select(SyncEvent).order_by(SyncEvent.id))).all())


async def test_confirm_unaffected_when_query_tables_locked(sync_case, db, db_engine):
    org, job, _, make_rule = sync_case
    rule = await make_rule()
    async with db_engine.begin() as locker:
        await locker.execute(
            text("LOCK TABLE integration_rate_windows, integration_leases IN ACCESS EXCLUSIVE MODE")
        )
        response = await confirm(org.clerk, org, job["id"])
        assert response.status_code == 200, response.text
    rows = await events(db)
    assert len(rows) == 1 and rows[0].rule_id == rule.id


async def test_level0_confirm_registers_one_event(sync_case, db):
    org, job, _, make_rule = sync_case
    rule = await make_rule()
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    rows = await events(db)
    assert len(rows) == 1
    event = rows[0]
    assert (event.job_id, event.tenant_id, event.rule_id) == (job["id"], org.tenant_id, rule.id)
    assert (event.status, event.trigger, event.action, event.rule_version) == (
        "PENDING",
        "CONFIRM",
        None,
        None,
    )


async def test_level2_registers_only_after_final_approval(sync_case, db):
    org, job, _, make_rule = sync_case
    await make_rule()
    await set_level(db, org.tenant_id, 2)
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert await events(db) == []
    assert (await decide(org.r1, org, job["id"], 1)).status_code == 200
    assert await events(db) == []
    assert (await decide(org.r2, org, job["id"], 2)).status_code == 200
    assert len(await events(db)) == 1


async def test_generic_result_not_registered(sync_case, db):
    org, job, _, make_rule = sync_case
    await make_rule()
    response = await org.clerk.client.post(f"{JOBS}/{job['id']}/generic", headers=org.h)
    assert response.status_code == 200
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert await events(db) == []


async def test_paused_registered_disabled_not(sync_case, db):
    org, job, _, make_rule = sync_case
    paused = await make_rule(status="PAUSED")
    await make_rule(status="DISABLED", name="Disabled")
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert [e.rule_id for e in await events(db)] == [paused.id]


async def test_tenant_scoped_rule_only_matches_its_tenant(sync_case, db):
    org, job, _, make_rule = sync_case
    own = await make_rule(tenant_id=org.tenant_id)
    personal = await db.scalar(
        text("SELECT id FROM tenants WHERE kind = 'personal' AND owner_user_id = :u"),
        {"u": org.owner.user_id},
    )
    await make_rule(tenant_id=personal, name="Other tenant")
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert [e.rule_id for e in await events(db)] == [own.id]


async def test_registered_even_without_enabled_target(sync_case, db):
    org, job, target, make_rule = sync_case
    await make_rule()
    target.status = "DISABLED"
    await db.commit()
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert len(await events(db)) == 1


@pytest.mark.parametrize("synced", [False, True])
async def test_delete_results_registers_revoke_only_if_synced(sync_case, db, synced):
    org, job, target, make_rule = sync_case
    rule = await make_rule()
    if synced:
        db.add(
            SyncState(
                job_id=job["id"],
                rule_id=rule.id,
                target_id=target.id,
                rule_version=1,
                tenant_id=org.tenant_id,
                tenant_name="Organization",
                file_name="invoice.png",
                template_code="tax_invoice",
                template_version=1,
                synced_at=utcnow(),
            )
        )
        rule.status = "DISABLED"
        await db.commit()
    response = await org.clerk.client.delete(f"{JOBS}/{job['id']}/results", headers=org.h)
    assert response.status_code == 204, response.text
    rows = await events(db)
    assert len(rows) == int(synced)
    if synced:
        assert rows[0].trigger == "RESULT_DELETED"
        assert rows[0].rule_id == rule.id
        assert await db.scalar(select(SyncState).where(SyncState.job_id == job["id"]))
    assert not await db.scalar(select(ResultVersion).where(ResultVersion.job_id == job["id"]))


async def test_rollback_of_confirm_leaves_no_event(sync_case, db):
    from app.permissions import ALL
    from app.services import result_service
    from app.services.session_service import Principal
    from app.services.tenant_access import TenantContext

    org, job, _, make_rule = sync_case
    await make_rule()
    current = await db.scalar(
        select(ResultVersion).where(ResultVersion.job_id == job["id"], ResultVersion.is_current)
    )
    locked = await db.get(OcrJob, job["id"], with_for_update=True)
    ctx = TenantContext(org.tenant_id, "organization", org.clerk.user_id, False, None, ALL)
    principal = Principal("user", 0, org.tenant_id, org.clerk.user_id)
    await result_service.save(
        db,
        ctx,
        principal,
        locked,
        expected_version=current.version,
        structured=current.structured,
        confirm=True,
    )
    assert len(await events(db)) == 1
    await db.rollback()
    assert await events(db) == []
    restored = await db.get(OcrJob, job["id"])
    assert restored.official_at is None and restored.confirmed_version_id is None


async def test_load_context_uses_confirmed_template_version(sync_case, db):
    from app.sync.jobdata import load_context, load_identity
    from app.sync.sources import REVOKE_SYS_VARS

    org, job, _, make_rule = sync_case
    await make_rule()
    assert await load_context(db, job["id"], now=utcnow()) is None
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    stored_job = await db.get(OcrJob, job["id"], populate_existing=True)
    result = await db.get(ResultVersion, stored_job.confirmed_version_id)
    mapping = await db.get(TemplateMapping, result.mapping_id)
    original = await db.get(DocumentTemplateVersion, mapping.template_version_id)
    template = await db.get(DocumentTemplate, original.template_id)
    groups = deepcopy(original.groups)
    groups[0]["items"].append(
        {
            "kind": "field",
            "key": "new_field",
            "name": "New",
            "type": "string",
            "required": False,
        }
    )
    upgraded = DocumentTemplateVersion(
        template_id=template.id,
        version=original.version + 1,
        name=original.name,
        groups=groups,
        content_hash="new-version",
    )
    db.add(upgraded)
    await db.flush()
    template.current_version_id = upgraded.id
    await db.commit()
    now = utcnow()
    context = await load_context(db, job["id"], now=now)
    assert context is not None
    assert not any(path.endswith(".new_field") for path in context.catalog.fields)
    assert context.structured == result.structured
    assert context.sys["template_version"] == original.version
    assert context.sys["confirmed_by"] == str(org.clerk.user_id)
    assert context.sys["synced_at"] == now
    expected_name = await db.scalar(
        text("SELECT name FROM organizations WHERE tenant_id = :t"),
        {"t": org.tenant_id},
    )
    assert context.sys["tenant_name"] == expected_name
    assert set(await load_identity(db, job["id"])) == set(REVOKE_SYS_VARS)
