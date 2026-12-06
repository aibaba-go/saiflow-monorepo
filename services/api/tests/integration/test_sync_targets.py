from dataclasses import asdict, replace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import text

from app.errors import AppError
from tests.db_target_guard import check_settings
from tests.integration.sync_fixtures import SYNC_DB, SYNC_PASSWORD, SYNC_USER, conninfo

pytestmark = pytest.mark.integration


@pytest.fixture
async def target_context(db, sync_db):
    from app.sync.connection import TargetDraft

    admin = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) VALUES ('sync', 'unused') "
            "RETURNING id"
        )
    )
    await db.commit()
    settings = sync_db.model_copy(update={"data_source_key": SecretStr("a" * 64)})
    draft = TargetDraft(
        "PO",
        "",
        settings.db_host,
        settings.db_port,
        SYNC_DB,
        "public",
        SYNC_USER,
        SYNC_PASSWORD,
        "disable",
    )
    return settings, draft, admin


async def test_check_accepts_writer_as_reader(db, target_context):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    report = await service.test_target(
        db, settings, replace(draft, reader_username=SYNC_USER, reader_password=SYNC_PASSWORD)
    )
    assert report.ok
    reader_items = [i for i in report.items if i.code.startswith("reader_")]
    assert reader_items and all(i.ok and i.skipped for i in reader_items)


async def test_without_reader_queries_use_read_only_write_account(db, target_context, sync_conn):
    from app.integration.runtime import IntegrationRuntime
    from app.services import sync_target_service as service
    from app.sync.connection import connect_reader

    settings, draft, admin = target_context
    target = await service.save_target(db, settings, draft, None, admin)
    await sync_conn.execute("CREATE TABLE writer_query_probe (id int PRIMARY KEY)")
    await sync_conn.execute("INSERT INTO writer_query_probe VALUES (1)")
    options = await connect_reader(settings, target, IntegrationRuntime())
    assert options["user"] == SYNC_USER
    assert options["application_name"] == "saiflow-query"
    async with await psycopg.AsyncConnection.connect(**options, autocommit=True) as conn:
        assert (await (await conn.execute("SHOW default_transaction_read_only")).fetchone()) == (
            "on",
        )
        assert (await (await conn.execute("SELECT id FROM writer_query_probe")).fetchone()) == (1,)
        for statement in (
            "UPDATE writer_query_probe SET id=2",
            "DELETE FROM writer_query_probe",
            "CREATE TABLE writer_ddl_probe (id int)",
        ):
            with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
                await conn.execute(statement)
    assert (await (await sync_conn.execute("SELECT id FROM writer_query_probe")).fetchone()) == (1,)


async def test_same_reader_reuses_writer_password(db, target_context):
    from app.integration.runtime import IntegrationRuntime
    from app.services import sync_target_service as service
    from app.sync.connection import connect_reader

    settings, draft, admin = target_context
    target = await service.save_target(
        db, settings, replace(draft, reader_username=SYNC_USER, reader_password=None), None, admin
    )
    options = await connect_reader(settings, target, IntegrationRuntime())
    assert options["user"] == SYNC_USER and options["password"] == SYNC_PASSWORD
    assert target.reader_password_cipher is None


async def test_missing_separate_reader_cipher_does_not_use_writer(db, target_context):
    from app.integration.runtime import IntegrationRuntime
    from app.services import sync_target_service as service
    from app.sync.connection import connect_reader

    settings, draft, admin = target_context
    target = await service.save_target(db, settings, draft, None, admin)
    target.reader_username = "saiflow_sync_test_reader"
    with pytest.raises(AppError) as caught:
        await connect_reader(settings, target, IntegrationRuntime())
    assert caught.value.status == 503


async def test_blank_reader_password_keeps_cipher(db, target_context):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    draft = replace(
        draft, reader_username="saiflow_sync_test_reader", reader_password="local-reader"
    )
    target = await service.save_target(db, settings, draft, None, admin)
    cipher = target.reader_password_cipher
    assert cipher and "local-reader" not in cipher
    saved = await service.save_target(
        db, settings, replace(draft, id=target.id, reader_password=""), target.revision, admin
    )
    assert saved.reader_password_cipher == cipher
    assert service.target_out(saved)["reader_configured"]
    report = await service.test_target(
        db, settings, replace(draft, id=target.id, reader_password="")
    )
    assert report.ok
    assert "local-reader" not in str(asdict(report)) + str(saved.last_check)
    removed = await service.save_target(
        db,
        settings,
        replace(draft, id=target.id, reader_username=None, reader_password=None),
        saved.revision,
        admin,
    )
    assert removed.reader_username is None and removed.reader_password_cipher is None


async def test_reader_connection_options_are_read_only(db, target_context):
    from app.integration.runtime import IntegrationRuntime
    from app.services import sync_target_service as service
    from app.sync.connection import connect_reader

    settings, draft, admin = target_context
    draft = replace(
        draft, reader_username="saiflow_sync_test_reader", reader_password="local-reader"
    )
    target = await service.save_target(db, settings, draft, None, admin)
    options = await connect_reader(settings, target, IntegrationRuntime())
    assert options["user"] == "saiflow_sync_test_reader"
    assert options["application_name"] == "saiflow-query"
    async with await psycopg.AsyncConnection.connect(**options, autocommit=True) as conn:
        assert (await (await conn.execute("SHOW default_transaction_read_only")).fetchone()) == (
            "on",
        )
        assert (await (await conn.execute("SHOW statement_timeout")).fetchone()) == ("10s",)
        assert (await (await conn.execute("SHOW lock_timeout")).fetchone()) == ("1s",)


async def test_default_target_passes_all_checks(db, target_context):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    report = await service.test_target(db, settings, draft)
    assert report.ok
    assert [i.code for i in report.items] == [
        "host",
        "not_business",
        "unique",
        "connect",
        "no_admin_role",
        "privileges",
        "no_business_access",
        "reader_connect",
        "reader_read_only",
        "reader_no_business_access",
    ]
    assert report.server_version.startswith("PostgreSQL")
    target = await service.save_target(db, settings, draft, None, admin)
    out = service.target_out(target)
    assert out["password_configured"]
    assert "password_cipher" not in out
    assert SYNC_PASSWORD not in str(out)
    assert target.last_check["ok"]


@pytest.mark.parametrize(
    "case,code",
    [
        ("business_db", "not_business"),
        ("superuser", "no_admin_role"),
        ("host_denied", "host"),
        ("duplicate", "unique"),
    ],
)
async def test_rejected_configs_leave_saved_row_unchanged(db, target_context, case, code):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    saved = await service.save_target(db, settings, draft, None, admin)
    revision, cipher, target_id = saved.revision, saved.password_cipher, saved.id
    changes = {
        "business_db": {"database": settings.db_name},
        "superuser": {
            "username": settings.db_user,
            "password": settings.db_password.get_secret_value(),
        },
        "host_denied": {"host": "unlisted.invalid"},
        "duplicate": {"name": "Other"},
    }[case]
    candidate = replace(draft, id=None if case == "duplicate" else target_id, **changes)
    with pytest.raises(AppError) as rejected:
        await service.save_target(
            db, settings, candidate, None if case == "duplicate" else revision, admin
        )
    assert rejected.value.status == 422
    assert rejected.value.code == "sync_target_check_failed"
    assert any(i["code"] == code and not i["ok"] for i in rejected.value.details["items"])
    assert SYNC_PASSWORD not in str(rejected.value.details)
    await db.rollback()
    unchanged = await service.get_target(db, target_id)
    assert unchanged.revision == revision and unchanged.password_cipher == cipher


async def test_business_probe_network_failure_is_not_permission_denial(
    db,
    target_context,
    monkeypatch,
):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    real_connect = psycopg.AsyncConnection.connect

    async def connect(**options):
        if options["dbname"] == settings.db_name:
            raise psycopg.OperationalError("network unavailable; password=" + SYNC_PASSWORD)
        return await real_connect(**options)

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", connect)
    report = await service.test_target(db, settings, draft)
    assert not report.ok
    assert not next(i for i in report.items if i.code == "no_business_access").ok
    assert SYNC_PASSWORD not in str(asdict(report))


async def test_blank_password_reuses_saved_cipher_and_revisions(db, target_context):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    target = await service.save_target(db, settings, draft, None, admin)
    cipher, first_revision, target_id = target.password_cipher, target.revision, target.id
    updated = await service.save_target(
        db, settings, replace(draft, id=target_id, password=""), first_revision, admin
    )
    assert updated.password_cipher == cipher
    assert updated.revision == first_revision + 1
    with pytest.raises(AppError) as stale:
        await service.save_target(
            db, settings, replace(draft, id=target_id, password=""), first_revision, admin
        )
    assert stale.value.status == 409
    await db.rollback()
    disabled = await service.set_status(db, target_id, "DISABLED", first_revision + 1, admin)
    assert disabled.status == "DISABLED" and disabled.revision == first_revision + 2


async def test_delete_referenced_target_lists_rules(db, target_context):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    target = await service.save_target(db, settings, draft, None, admin)
    target_id = target.id
    template = await db.scalar(text("SELECT id FROM document_templates ORDER BY id LIMIT 1"))
    rule = await db.scalar(
        text(
            "INSERT INTO sync_rules (name, target_id, template_id, config, created_by_admin_id, "
            "updated_by_admin_id) VALUES ('PO rule', :t, :tpl, '{}', :a, :a) RETURNING id"
        ),
        {"t": target.id, "tpl": template, "a": admin},
    )
    await db.commit()
    with pytest.raises(AppError) as used:
        await service.delete_target(db, target.id, admin)
    assert used.value.status == 409
    assert used.value.details["rules"] == [{"id": rule, "name": "PO rule"}]
    await db.rollback()
    await db.execute(text("DELETE FROM sync_rules WHERE id = :r"), {"r": rule})
    await db.commit()
    await service.delete_target(db, target_id, admin)
    with pytest.raises(AppError) as missing:
        await service.get_target(db, target_id)
    assert missing.value.status == 404


async def test_read_tables_returns_columns_and_uniques(sync_conn):
    from app.sync.catalog import read_tables

    await sync_conn.execute(
        "CREATE TABLE po_header (saiflow_job_id text PRIMARY KEY, po_no varchar(50) NOT NULL, "
        "total numeric(14,2), row_no int DEFAULT 1, UNIQUE (po_no, row_no))"
    )
    tables = await read_tables(sync_conn, "public")
    table = tables["po_header"]
    assert table.uniques == [("saiflow_job_id",), ("po_no", "row_no")]
    assert table.columns["po_no"].char_max == 50
    assert not table.columns["po_no"].nullable
    assert table.columns["total"].precision == 14 and table.columns["total"].scale == 2
    assert table.columns["row_no"].has_default


@pytest.fixture
async def isolated_writer(sync_conn, sync_db):
    check_settings(sync_db)
    role_name = "saiflow_sync_test_check_" + uuid4().hex[:10]
    role = sql.Identifier(role_name)
    await sync_conn.execute(
        sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
            role, sql.Literal(SYNC_PASSWORD)
        )
    )
    await sync_conn.execute(
        sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(
            sql.Identifier(SYNC_DB), role
        )
    )
    await sync_conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    try:
        yield role_name
    finally:
        async with await psycopg.AsyncConnection.connect(
            **conninfo(sync_db, sync_db.db_name),
            autocommit=True,
        ) as business:
            await business.execute(sql.SQL("DROP OWNED BY {}").format(role))
        await sync_conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
        await sync_conn.execute(sql.SQL("DROP ROLE {}").format(role))


@pytest.mark.parametrize(
    "case,code",
    [
        ("create_on_schema", "privileges"),
        ("can_connect_business", "no_business_access"),
    ],
)
async def test_privilege_rejection(db, target_context, sync_conn, isolated_writer, case, code):
    from app.services import sync_target_service as service

    settings, draft, admin = target_context
    role = sql.Identifier(isolated_writer)
    if case == "create_on_schema":
        await sync_conn.execute(sql.SQL("GRANT CREATE ON SCHEMA public TO {}").format(role))
    else:
        await sync_conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(settings.db_name), role
            )
        )
    report = await service.test_target(db, settings, replace(draft, username=isolated_writer))
    assert not report.ok
    assert any(i.code == code and not i.ok for i in report.items)
    assert SYNC_PASSWORD not in str(asdict(report))
