"""Tables of the scan flow (ocr-scan-flow Task 2; ADR-009 §2 T1–T9) and the seed templates
(FR-TEMPLATE-006)."""

import importlib.util
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.services.claim_service import tenant_scoped_tables

S = "saiflow_v3"
MIGRATION = Path(__file__).parents[2] / "alembic" / "versions" / "0009_ocr_scan_flow.py"


def _migration():
    spec = importlib.util.spec_from_file_location("m0009", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _tenant(conn) -> int:
    return await conn.scalar(
        text(f"insert into {S}.tenants (kind, status) values ('guest', 'active') returning id")
    )


async def _job(conn, tenant_id: int, key: str | None = None) -> str:
    file_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
    await conn.execute(
        text(
            f"insert into {S}.files (id, tenant_id, original_name, status, page_count) "
            "values (:f, :t, 'a.png', 'READY', 1)"
        ),
        {"f": file_id, "t": tenant_id},
    )
    await conn.execute(
        text(
            f"insert into {S}.ocr_jobs (id, tenant_id, file_id, status, idempotency_key) "
            "values (:j, :t, :f, 'QUEUED', :k)"
        ),
        {"j": job_id, "t": tenant_id, "f": file_id, "k": key},
    )
    return job_id


async def test_seed_templates_once(db_engine):
    async with db_engine.begin() as conn:
        assert await conn.scalar(text(f"select count(*) from {S}.document_templates")) == 3
        codes = (await conn.execute(text(f"select code from {S}.document_templates"))).scalars()
        assert set(codes) == {"tax_invoice", "billing_note", "receipt"}
        assert await conn.scalar(text(f"select count(*) from {S}.document_template_versions")) == 3
        await conn.run_sync(_migration().seed_templates)
        assert await conn.scalar(text(f"select count(*) from {S}.document_template_versions")) == 3
        missing = await conn.scalar(
            text(
                f"select count(*) from {S}.document_templates t where t.current_version_id is null"
            )
        )
        assert missing == 0


async def test_raw_result_is_immutable_for_app_role(db_engine, app_role_db):
    async with db_engine.begin() as conn:
        job_id = await _job(conn, await _tenant(conn))
    await app_role_db.execute(
        text(
            f"insert into {S}.ocr_raw_results (id, job_id, engine, payload) "
            "values (:r, :j, 'textin', '{}'::jsonb)"
        ),
        {"r": str(uuid.uuid4()), "j": job_id},
    )
    await app_role_db.commit()
    assert await app_role_db.scalar(text(f"select count(*) from {S}.ocr_raw_results")) == 1
    for sql in (
        f"update {S}.ocr_raw_results set payload = '[]'::jsonb",
        f"delete from {S}.ocr_raw_results",
    ):
        with pytest.raises(DBAPIError):
            await app_role_db.execute(text(sql))
        await app_role_db.rollback()


async def test_status_check_rejects_unknown(db_engine):
    with pytest.raises(IntegrityError):
        async with db_engine.begin() as conn:
            job_id = await _job(conn, await _tenant(conn))
            await conn.execute(
                text(f"update {S}.ocr_jobs set status = 'DONE' where id = :j"), {"j": job_id}
            )


async def test_one_current_version_per_job(db_engine):
    with pytest.raises(IntegrityError):
        async with db_engine.begin() as conn:
            job_id = await _job(conn, await _tenant(conn))
            for n in (1, 2):
                await conn.execute(
                    text(
                        f"insert into {S}.result_versions (id, job_id, version, is_current) "
                        "values (:i, :j, :n, true)"
                    ),
                    {"i": str(uuid.uuid4()), "j": job_id, "n": n},
                )


async def test_idempotency_key_unique_per_tenant_only(db_engine):
    async with db_engine.begin() as conn:
        a, b = await _tenant(conn), await _tenant(conn)
        await _job(conn, a, "K")
        await _job(conn, b, "K")  # another tenant may use the same key (A8)
    with pytest.raises(IntegrityError):
        async with db_engine.begin() as conn:
            await _job(conn, a, "K")


def test_tenant_scoped_tables_include_files_and_jobs():
    names = {t.name for t in tenant_scoped_tables()}
    assert {"files", "ocr_jobs"} <= names
    assert "ocr_raw_results" not in names  # immutable; it follows its job


def _alembic(settings, *args):
    import os
    import subprocess
    import sys

    env = {
        **os.environ,
        "DB_HOST": settings.db_host,
        "DB_PORT": str(settings.db_port),
        "DB_NAME": settings.db_name,
        "DB_USER": settings.db_user,
        "DB_PASSWORD": settings.db_password.get_secret_value(),
    }
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=MIGRATION.parents[2],
        env=env,
        capture_output=True,
        text=True,
    )


def test_downgrade_0009_refuses_with_files_and_round_trips_when_empty(db_settings_session):
    import asyncio

    from app.db import create_engine

    async def run(sql: str):
        engine = create_engine(db_settings_session)
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL session_replication_role = replica"))
            res = await conn.execute(text(sql))
            value = res.scalar() if sql.startswith("select") else None
        await engine.dispose()
        return value

    asyncio.run(run(f"insert into {S}.tenants (kind) values ('guest')"))
    asyncio.run(
        run(
            f"insert into {S}.files (id, tenant_id, original_name) "
            f"select 'f-downgrade', max(id), 'a.png' from {S}.tenants"
        )
    )
    try:
        r = _alembic(db_settings_session, "downgrade", "0008")
        assert r.returncode != 0 and "document data" in r.stderr
        assert asyncio.run(run(f"select count(*) from {S}.files")) == 1
    finally:
        asyncio.run(run(f"delete from {S}.files"))
        asyncio.run(run(f"delete from {S}.tenants"))
    down = _alembic(db_settings_session, "downgrade", "0008")
    assert down.returncode == 0, down.stderr
    up = _alembic(db_settings_session, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert asyncio.run(run(f"select count(*) from {S}.document_template_versions")) == 3


async def test_0010_moves_an_old_billing_note_to_the_new_version(db_engine):
    """A database seeded before the Billing Note fix (the dev VPS) gets a new current
    version whose primary fields are date and total; the old version stays."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0010_reseed_templates.py"
    spec = importlib.util.spec_from_file_location("m0010", path)
    m0010 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m0010)
    async with db_engine.begin() as conn:
        # pretend the stored version predates the fix (versions are append-only since 0014;
        # the superuser test DB may bypass the trigger to fake the old state)
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text(
                f"update {S}.document_template_versions v set content_hash = 'old' "
                f"from {S}.document_templates t "
                "where t.id = v.template_id and t.code = 'billing_note'"
            )
        )
        await conn.execute(text("SET LOCAL session_replication_role = origin"))
        await conn.run_sync(lambda c: m0010._seeding().seed_templates(c))
        rows = (
            await conn.execute(
                text(
                    f"select v.version, v.groups, t.current_version_id = v.id "
                    f"from {S}.document_template_versions v join {S}.document_templates t "
                    f"on t.id = v.template_id where t.code = 'billing_note' order by v.version"
                )
            )
        ).all()
    assert [r[0] for r in rows] == [1, 2] and rows[1][2] is True and rows[0][2] is False
    doc = next(g for g in rows[1][1] if g["key"] == "document")
    primary = {i["key"] for i in doc["items"] if i.get("primary")}
    assert primary == {"billing_date"}


async def test_0011_reseeds_roles(db_engine):
    """The current system template versions carry the amount roles (FR-OCR-013)."""
    async with db_engine.begin() as conn:
        groups = (
            await conn.execute(
                text(
                    f"select v.groups from {S}.document_template_versions v "
                    f"join {S}.document_templates t on t.current_version_id = v.id "
                    "where t.code = 'tax_invoice'"
                )
            )
        ).scalar_one()
    summary = next(g for g in groups if g["key"] == "summary")
    roles = {i["key"]: i.get("role") for i in summary["items"]}
    assert roles["net_total"] == "grand_total" and roles["vat_amount"] == "tax"


def test_0020_moves_vision_to_document_ai_and_keeps_history(db_settings_session):
    """AC-FR-SYS-005-06: a saved Vision selection becomes Document AI, Vision health goes,
    and Vision jobs and raw results recorded before the upgrade stay valid (FR-OCR-028)."""
    import asyncio

    from app.db import create_engine

    async def run(*sqls: str, replica: bool = False):
        engine = create_engine(db_settings_session)
        values = []
        try:
            async with engine.begin() as conn:
                if replica:
                    await conn.execute(text("SET LOCAL session_replication_role = replica"))
                for sql in sqls:
                    res = await conn.execute(text(sql))
                    values.append(res.all() if sql.lstrip().startswith("select") else None)
        finally:
            await engine.dispose()
        return values[-1]

    settings = (
        f"select key, value #>> '{{}}' from {S}.system_settings where key like 'ocr_%_engine'"
    )
    down = _alembic(db_settings_session, "downgrade", "0019")
    assert down.returncode == 0, down.stderr
    try:
        asyncio.run(
            run(
                f"insert into {S}.system_settings (key, value) values "
                "('ocr_primary_engine', '\"google_vision\"'), "
                "('ocr_backup_engine', '\"textin\"') "
                "on conflict (key) do update set value = excluded.value",
                f"insert into {S}.ocr_engine_health (engine, consecutive_failures) "
                "values ('google_vision', 3), ('textin', 1)",
                f"insert into {S}.tenants (kind, status) values ('guest', 'active')",
                f"insert into {S}.files (id, tenant_id, original_name, status, page_count) "
                f"select 'f-0020', max(id), 'a.png', 'READY', 1 from {S}.tenants",
                f"insert into {S}.ocr_jobs (id, tenant_id, file_id, status, engine) "
                f"select 'j-0020', max(id), 'f-0020', 'SUCCEEDED', 'google_vision' "
                f"from {S}.tenants",
                f"insert into {S}.ocr_raw_results (id, job_id, engine, payload) "
                "values ('r-0020', 'j-0020', 'google_vision', '{\"pages\": []}')",
            )
        )
        up = _alembic(db_settings_session, "upgrade", "head")
        assert up.returncode == 0, up.stderr
        assert dict(asyncio.run(run(settings))) == {
            "ocr_primary_engine": "google_docai",
            "ocr_backup_engine": "textin",
        }
        health = asyncio.run(run(f"select engine from {S}.ocr_engine_health"))
        assert [r[0] for r in health] == ["textin"]
        history = asyncio.run(
            run(f"select engine from {S}.ocr_raw_results where job_id = 'j-0020'")
        )
        assert history == [("google_vision",)]
        with pytest.raises(DBAPIError):  # Vision can no longer be selected or tracked
            asyncio.run(run(f"insert into {S}.ocr_engine_health (engine) values ('google_vision')"))
        # a Document AI result blocks the downgrade
        asyncio.run(
            run(
                f"insert into {S}.ocr_raw_results (id, job_id, engine, payload) "
                "values ('r-0020-docai', 'j-0020', 'google_docai', '{\"documents\": []}')"
            )
        )
        refused = _alembic(db_settings_session, "downgrade", "0019")
        assert refused.returncode != 0 and "Document AI results exist" in refused.stderr
    finally:
        asyncio.run(
            run(
                f"delete from {S}.ocr_raw_results where job_id = 'j-0020'",
                f"delete from {S}.ocr_jobs where id = 'j-0020'",
                f"delete from {S}.files where id = 'f-0020'",
                f"delete from {S}.tenants",
                f"delete from {S}.ocr_engine_health",
                f"delete from {S}.system_settings where key like 'ocr_%_engine'",
                replica=True,
            )
        )
    # with no Document AI results the downgrade restores Vision, then upgrade again
    asyncio.run(
        run(
            f"insert into {S}.system_settings (key, value) values "
            "('ocr_backup_engine', '\"google_docai\"')"
        )
    )
    try:
        down = _alembic(db_settings_session, "downgrade", "0019")
        assert down.returncode == 0, down.stderr
        assert dict(asyncio.run(run(settings))) == {"ocr_backup_engine": "google_vision"}
    finally:
        up = _alembic(db_settings_session, "upgrade", "head")
        assert up.returncode == 0, up.stderr
        asyncio.run(run(f"delete from {S}.system_settings where key like 'ocr_%_engine'"))


def test_0021_result_versions_keep_key_order(db_settings_session):
    """FR-OCR-023: result versions are json (written order), jsonb before 0021; both ways
    keep the saved content."""
    import asyncio

    from app.db import create_engine

    async def run(*sqls: str):
        engine = create_engine(db_settings_session)
        try:
            async with engine.begin() as conn:
                rows = None
                for sql in sqls:
                    res = await conn.execute(text(sql))
                    rows = res.all() if res.returns_rows else None
                return rows
        finally:
            await engine.dispose()

    kind = (
        "select data_type from information_schema.columns where table_schema = 'saiflow_v3' "
        "and table_name = 'result_versions' and column_name = 'structured'"
    )
    assert asyncio.run(run(kind)) == [("json",)]
    body = '{"transaction_date": "1", "posting_date": "2", "description": "3", "amount": "4"}'
    try:
        asyncio.run(
            run(
                f"insert into {S}.tenants (kind, status) values ('guest', 'active')",
                f"insert into {S}.files (id, tenant_id, original_name, status) "
                f"select 'f-0021', max(id), 'a.png', 'READY' from {S}.tenants",
                f"insert into {S}.ocr_jobs (id, tenant_id, file_id, status) "
                f"select 'j-0021', max(id), 'f-0021', 'SUCCEEDED' from {S}.tenants",
                f"insert into {S}.result_versions (id, job_id, version, structured) "
                f"values ('v-0021', 'j-0021', 1, '{body}')",
            )
        )
        saved = f"select structured::text from {S}.result_versions where id = 'v-0021'"
        assert asyncio.run(run(saved)) == [(body,)]
        down = _alembic(db_settings_session, "downgrade", "0020")
        assert down.returncode == 0, down.stderr
        assert asyncio.run(run(kind)) == [("jsonb",)]
        up = _alembic(db_settings_session, "upgrade", "head")
        assert up.returncode == 0, up.stderr
        assert asyncio.run(run(kind)) == [("json",)]
        assert json.loads(asyncio.run(run(saved))[0][0]) == json.loads(body)
    finally:
        asyncio.run(
            run(
                f"delete from {S}.result_versions where id = 'v-0021'",
                f"delete from {S}.ocr_jobs where id = 'j-0021'",
                f"delete from {S}.files where id = 'f-0021'",
                f"delete from {S}.tenants where id = (select max(id) from {S}.tenants)",
            )
        )
