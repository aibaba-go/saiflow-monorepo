# ruff: noqa: F811  (pytest fixtures imported from test_results)
"""Confirming into review, the lock, stages, the export gate and reviewers' read access
(FR-VERIFY-011, 009, 006, 017; FR-ENTRY-015; review-flow Task 4)."""

import asyncio

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.db import create_sessionmaker
from tests.integration.db_fixtures import login
from tests.integration.review_helpers import JOBS, confirm, org_job, review_org, set_level
from tests.integration.tenancy_helpers import client_like
from tests.integration.test_results import (  # noqa: F401  (fixtures)
    ai_settings,
    llm,
    registered,
    result,
    save,
    sm,
    tax_job,
)
from tests.integration.test_template_mapping import mapping_pass


async def test_delete_unconfirmed_keeps_file_usage_and_audit(
    api, line, mail, store, sm, ai_settings, llm, db
):
    await registered(api, line, mail)
    job = await tax_job(api, store, sm, ai_settings, llm, db)
    body = await result(api, job["id"])
    await db.execute(
        text("UPDATE ocr_jobs SET idempotency_key='delete-key' WHERE id=:j"), {"j": job["id"]}
    )
    await db.commit()
    objects = dict(store.objects)
    tables = ("files", "ocr_raw_results", "result_versions", "quota_reservations")
    before = {
        table: (await db.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY id"))).all()
        for table in tables
    }
    usage = (await api.get("/api/v1/billing/usage")).json()
    got = await api.get(f"{JOBS}/{job['id']}")
    assert got.json().get("library_delete_eligible") is True
    response = await api.delete(f"{JOBS}/{job['id']}")
    assert response.status_code == 204, response.text
    for stage in (None, "VERIFYING"):
        params = {"stage": stage} if stage else {}
        assert (await api.get(JOBS, params=params)).json()["items"] == []
    for path in ("", "/result", "/changes", "/template-options"):
        assert (await api.get(f"{JOBS}/{job['id']}{path}")).status_code == 404
    assert (
        await save(api, job["id"], body["version"], body["structured"], confirm=True)
    ).status_code == 404
    for path in ("", "/results"):
        assert (await api.delete(f"{JOBS}/{job['id']}{path}")).status_code == 404
    assert (await save(api, job["id"], body["version"], body["structured"])).status_code == 404
    for path in ("rerun", "cancel", "generic"):
        assert (await api.post(f"{JOBS}/{job['id']}/{path}")).status_code == 404
    assert (
        await api.post(f"{JOBS}/{job['id']}/template", json={"template_version_id": 1})
    ).status_code == 404
    replay = await api.post(JOBS, json={"file_id": job["file_id"], "idempotency_key": "delete-key"})
    assert replay.status_code == 404
    occupied = await api.post(JOBS, json={"file_id": job["file_id"]})
    assert (occupied.status_code, occupied.json()["code"]) == (409, "file_in_use")
    assert (await api.get("/api/v1/files/pending")).json() == []
    assert (await api.get(f"/api/v1/files/{job['file_id']}/pages/1/preview")).status_code == 200
    assert (await api.get("/api/v1/billing/usage")).json() == usage
    assert store.objects == objects
    for table in tables:
        assert (
            await db.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY id"))
        ).all() == before[table]
    assert (
        await db.execute(
            text("SELECT library_removed_at FROM ocr_jobs WHERE id=:j"), {"j": job["id"]}
        )
    ).scalar() is not None
    assert (await db.execute(text("SELECT count(*) FROM sync_events"))).scalar() == 0
    assert (
        await db.execute(
            text(
                "SELECT count(*) FROM audit_log WHERE target_id=:j "
                "AND action='job.delete_unconfirmed' AND result='success'"
            ),
            {"j": job["id"]},
        )
    ).scalar() == 1
    api.app.state.settings.report_db_password = SecretStr("local-reporter")
    dashboard = await api.get("/api/v1/me/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["recent"] == []
    assert dashboard.json()["counts"]["VERIFYING"] == 0


async def test_delete_unconfirmed_after_confirmation_and_delete_results_forbidden(
    api, line, mail, store, sm, ai_settings, llm, db
):
    await registered(api, line, mail)
    job = await tax_job(api, store, sm, ai_settings, llm, db)
    body = await result(api, job["id"])
    assert (
        await save(api, job["id"], body["version"], body["structured"], confirm=True)
    ).status_code == 200
    assert (await api.delete(f"{JOBS}/{job['id']}/results")).status_code == 204
    got = (await api.get(f"{JOBS}/{job['id']}")).json()
    assert got["stage"] == "VERIFYING"
    assert got.get("library_delete_eligible") is False
    response = await api.delete(f"{JOBS}/{job['id']}")
    assert (response.status_code, response.json()["code"]) == (409, "job_state_changed")


async def test_delete_unconfirmed_rejects_matching_and_returned_jobs(
    api, line, mail, store, sm, ai_settings, llm, db
):
    from tests.integration.test_reviews import decide, pending_job

    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await pending_job(org, store, sm, ai_settings, llm, db)
    assert (await decide(org.r1, org, job["id"], 1, "return", "Correct invoice")).status_code == 200
    got = await org.clerk.client.get(f"{JOBS}/{job['id']}", headers=org.h)
    assert got.json()["stage"] == "VERIFYING"
    assert got.json()["library_delete_eligible"] is False
    rejected = await org.clerk.client.delete(f"{JOBS}/{job['id']}", headers=org.h)
    assert (rejected.status_code, rejected.json()["code"]) == (409, "job_state_changed")
    assert (
        await org.clerk.client.delete(f"{JOBS}/{job['id']}/results", headers=org.h)
    ).status_code == 204
    assert (await org.clerk.client.delete(f"{JOBS}/{job['id']}", headers=org.h)).status_code == 409
    matching = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    await db.execute(
        text("UPDATE ocr_jobs SET pending_mapping_id=current_mapping_id WHERE id=:j"),
        {"j": matching["id"]},
    )
    await db.commit()
    got = await org.clerk.client.get(f"{JOBS}/{matching['id']}", headers=org.h)
    assert got.json()["stage"] == "TEMPLATE_MATCHING"
    assert got.json()["library_delete_eligible"] is False
    assert (
        await org.clerk.client.delete(f"{JOBS}/{matching['id']}", headers=org.h)
    ).status_code == 409


@pytest.mark.parametrize("confirm_first", [True, False])
async def test_delete_unconfirmed_serializes_with_confirmation(
    api, line, mail, store, sm, ai_settings, llm, db, db_engine, confirm_first
):
    await registered(api, line, mail)
    second = client_like(api)
    await login(second, line, "R1")
    job = await tax_job(api, store, sm, ai_settings, llm, db)
    body = await result(api, job["id"])
    await db.rollback()
    maker = create_sessionmaker(db_engine)
    async with maker() as blocker, maker() as observer:
        await blocker.execute(
            text("SELECT id FROM ocr_jobs WHERE id=:j FOR UPDATE"), {"j": job["id"]}
        )

        async def wait_blocked(count):
            async def ready():
                while True:
                    await observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                    n = await observer.scalar(
                        text(
                            "SELECT count(*) FROM pg_stat_activity "
                            "WHERE datname=current_database() "
                            "AND wait_event_type='Lock' AND query LIKE '%ocr_jobs%'"
                        )
                    )
                    if n >= count:
                        return

            await asyncio.wait_for(ready(), timeout=5)

        def confirm_call():
            return save(api, job["id"], body["version"], body["structured"], confirm=True)

        def delete_call():
            return second.delete(f"{JOBS}/{job['id']}")

        first = asyncio.create_task(confirm_call() if confirm_first else delete_call())
        try:
            await wait_blocked(1)
            last = asyncio.create_task(delete_call() if confirm_first else confirm_call())
            try:
                await wait_blocked(2)
                await blocker.commit()
                a, b = await asyncio.wait_for(asyncio.gather(first, last), 10)
            finally:
                if not last.done():
                    last.cancel()
                    await asyncio.gather(last, return_exceptions=True)
        finally:
            await blocker.rollback()
            if not first.done():
                first.cancel()
                await asyncio.gather(first, return_exceptions=True)
        assert (a.status_code, b.status_code) == ((200, 409) if confirm_first else (204, 404)), (
            a.text,
            b.text,
        )
    row = (
        await db.execute(
            text(
                "SELECT confirmed_at IS NOT NULL, library_removed_at IS NOT NULL "
                "FROM ocr_jobs WHERE id=:j"
            ),
            {"j": job["id"]},
        )
    ).one()
    assert row == (confirm_first, not confirm_first)
    assert (await db.execute(text("SELECT count(*) FROM sync_events"))).scalar() == 0
    await second.aclose()


async def test_level0_confirm_is_official(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-VERIFY-010-01, AC-FR-VERIFY-009-04
    org = await review_org(api, line, mail, db)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    r = await confirm(org.clerk, org, job["id"])
    assert r.status_code == 200, r.text
    assert r.json()["review"]["stage"] == "CONFIRMED"
    got = (await org.clerk.client.get(f"{JOBS}/{job['id']}", headers=org.h)).json()
    assert got["stage"] == "CONFIRMED" and got["review_level"] is None
    official = (
        await db.execute(text("select official_at from ocr_jobs where id=:j"), {"j": job["id"]})
    ).scalar()
    assert official is not None
    e = await org.clerk.client.post(f"{JOBS}/{job['id']}/exports", headers=org.h)
    assert e.status_code == 201, e.text


async def test_level1_confirm_pending(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-VERIFY-011-01, AC-FR-VERIFY-009-06
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    r = await confirm(org.clerk, org, job["id"])
    assert r.status_code == 200, r.text
    review = r.json()["review"]
    assert review["stage"] == "PENDING_L1" and review["required_level"] == 1
    assert r.json()["confirmed"] is True
    got = (await org.clerk.client.get(f"{JOBS}/{job['id']}", headers=org.h)).json()
    assert got["stage"] == "PENDING_REVIEW" and got["review_level"] == 1
    rounds = (
        await db.execute(
            text(
                "select round_no, required_level, current_level, review_rounds.status, "
                "review_rounds.confirmed_by_user_id, "
                "official_at is null from review_rounds join ocr_jobs j on j.id = job_id "
                "where job_id = :j"
            ),
            {"j": job["id"]},
        )
    ).all()
    assert [tuple(x) for x in rounds] == [(1, 1, 1, "OPEN", org.clerk.user_id, True)]


async def test_personal_confirm_official(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-VERIFY-011-02
    await registered(api, line, mail)
    job = await tax_job(api, store, sm, ai_settings, llm, db)
    body = await result(api, job["id"])
    r = await save(api, job["id"], body["version"], body["structured"], confirm=True)
    assert r.json()["review"]["stage"] == "CONFIRMED"


async def test_pending_locked_409(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-VERIFY-006-02
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    await confirm(org.clerk, org, job["id"])
    body = await result(org.clerk.client, job["id"], org.h)
    c = org.clerk.client
    r = await save(
        c, job["id"], body["version"], body["structured"] | {"x": {"y": "1"}}, False, org.h
    )
    assert (r.status_code, r.json()["code"]) == (409, "result_confirmed")
    r = await save(c, job["id"], body["version"], body["structured"], True, org.h)
    assert r.status_code == 409
    assert (await c.post(f"{JOBS}/{job['id']}/generic", headers=org.h)).status_code == 409


async def test_pending_export_409(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-ENTRY-015-05
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    await confirm(org.clerk, org, job["id"])
    r = await org.clerk.client.post(f"{JOBS}/{job['id']}/exports", headers=org.h)
    assert r.status_code == 409


async def test_history_filter_pending(api, line, mail, store, sm, ai_settings, llm, db):
    # AC-FR-VERIFY-017-03
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 2)
    pending = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    other = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    await confirm(org.clerk, org, pending["id"])
    await db.execute(
        text("update ocr_jobs set review_status='CONFIRMED' where id=:j"), {"j": other["id"]}
    )
    await db.execute(
        text("update review_rounds set current_level = 2 where job_id = :j"), {"j": pending["id"]}
    )
    await db.execute(
        text("update ocr_jobs set review_status='PENDING_L2' where id=:j"), {"j": pending["id"]}
    )
    await db.commit()
    r = await org.clerk.client.get(f"{JOBS}?stage=PENDING_REVIEW", headers=org.h)
    items = r.json()["items"]
    assert [(i["id"], i["review_level"]) for i in items] == [(pending["id"], 2)]


async def test_late_conversion_does_not_replace_pending(
    api, line, mail, store, sm, ai_settings, llm, db
):  # Review Focus 1
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1, None)  # the generic result needs level 1
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    c = org.clerk.client
    assert (await c.post(f"{JOBS}/{job['id']}/generic", headers=org.h)).status_code == 200
    billing = (
        await db.execute(
            text(
                "select v.id from document_template_versions v join document_templates t "
                "on t.id = v.template_id where t.code = 'billing_note'"
            )
        )
    ).scalar()
    r = await c.post(
        f"{JOBS}/{job['id']}/template", json={"template_version_id": billing}, headers=org.h
    )
    assert r.status_code == 202, r.text
    before = await result(c, job["id"], org.h)
    r = await confirm(org.clerk, org, job["id"])
    assert r.status_code == 200, r.text
    assert r.json()["review"]["stage"] == "PENDING_L1"
    llm.replies["convert"] = [{"document": {"billing_no": "B-1", "billing_date": "01/10/2569"}}]
    await mapping_pass(sm, ai_settings, llm)
    after = await result(c, job["id"], org.h)
    assert after["version"] == before["version"] and after["review"]["stage"] == "PENDING_L1"


async def test_reviewer_reads_pending_job_and_file(
    api, line, mail, store, sm, ai_settings, llm, db
):  # Review Focus 2
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    await confirm(org.clerk, org, job["id"])
    r1 = org.r1.client
    assert (await r1.get(f"{JOBS}/{job['id']}", headers=org.h)).status_code == 200
    assert (await r1.get(f"{JOBS}/{job['id']}/result", headers=org.h)).status_code == 200
    assert (await r1.get(f"{JOBS}/{job['id']}/changes", headers=org.h)).status_code == 200
    page = await r1.get(f"/api/v1/files/{job['file_id']}/pages/1/preview", headers=org.h)
    assert page.status_code == 200, page.text
    listed = (await r1.get(JOBS, headers=org.h)).json()["items"]
    assert job["id"] not in [i["id"] for i in listed]
    assert (await org.r2.client.get(f"{JOBS}/{job['id']}", headers=org.h)).status_code == 404
    # a reviewer still cannot change it
    body = await result(r1, job["id"], org.h)
    r = await save(r1, job["id"], body["version"], body["structured"], False, org.h)
    assert r.status_code == 404  # saving is not a review action


async def test_delete_results_while_pending(api, line, mail, store, sm, ai_settings, llm, db):
    org = await review_org(api, line, mail, db)
    await set_level(db, org.tenant_id, 1)
    job = await org_job(org.clerk, org, store, sm, ai_settings, llm, db)
    body = await result(org.clerk.client, job["id"], org.h)
    body["structured"]["document"]["invoice_no"] = "X-1"
    await save(org.clerk.client, job["id"], body["version"], body["structured"], True, org.h)
    r = await org.clerk.client.delete(f"{JOBS}/{job['id']}/results", headers=org.h)
    assert r.status_code == 204, r.text
    for table in ("review_rounds", "review_records", "result_changes"):
        n = (
            await db.execute(
                text(f"select count(*) from {table} where job_id=:j"), {"j": job["id"]}
            )
        ).scalar()
        assert n == 0, table
    assert (await org.r1.client.get(f"{JOBS}/{job['id']}", headers=org.h)).status_code == 404
