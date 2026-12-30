import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest

pytestmark = pytest.mark.integration
API_DIR = Path(__file__).resolve().parents[2]


async def test_remove_unconfirmed_migration_keeps_view_grants_and_refuses_resurrection(
    api, line, store, db, db_engine
):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    from tests.integration.db_fixtures import _migration, login
    from tests.integration.test_ocr_jobs import new_job

    await login(api, line)
    job = (await new_job(api)).json()
    await db.rollback()
    migration = _migration("0027_remove_unconfirmed_ocr_job.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        columns = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='reporting' AND table_name='jobs' ORDER BY ordinal_position"
            )
        ).all()
        grant = conn.scalar(
            text("SELECT has_table_privilege('saiflow_v3_reporter','reporting.jobs','SELECT')")
        )
        migration.downgrade()
        migration.upgrade()
        assert (
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema='reporting' AND table_name='jobs' ORDER BY ordinal_position"
                )
            ).all()
            == columns
        )
        assert (
            conn.scalar(
                text("SELECT has_table_privilege('saiflow_v3_reporter','reporting.jobs','SELECT')")
            )
            == grant
        )
        assert (
            conn.scalar(text("SELECT count(*) FROM reporting.jobs WHERE id=:j"), {"j": job["id"]})
            == 1
        )
        conn.execute(
            text("UPDATE ocr_jobs SET library_removed_at=now() WHERE id=:j"), {"j": job["id"]}
        )
        assert (
            conn.scalar(text("SELECT count(*) FROM reporting.jobs WHERE id=:j"), {"j": job["id"]})
            == 0
        )
        assert conn.scalar(text("SELECT count(*) FROM ocr_jobs WHERE id=:j"), {"j": job["id"]}) == 1
        with pytest.raises(RuntimeError, match="removed"):
            migration.downgrade()
        assert (
            conn.scalar(text("SELECT count(*) FROM reporting.jobs WHERE id=:j"), {"j": job["id"]})
            == 0
        )

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_expiry_migration_roundtrip_and_evidence_protection(
    renewed_expiry_evidence, db_engine
):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from tests.integration.db_fixtures import _migration

    def exercise(conn):
        migration = _migration("0033_subscription_expiry_changes.py")
        migration.op = Operations(MigrationContext.configure(conn))
        with pytest.raises(DBAPIError, match="expiry evidence prevents downgrade"):
            with conn.begin_nested():
                migration.downgrade()
        assert conn.scalar(text("select count(*) from subscription_expiry_changes")) == 1

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


@pytest.fixture
async def renewed_expiry_evidence(api, db, line):
    from tests.integration.db_fixtures import login
    from tests.integration.tenancy_helpers import admin_client

    tid = (await login(api, line))["tenant_id"]
    admin = await admin_client(api, db)
    path = f"/api/v1/admin/tenants/{tid}/subscription/expiry"
    current = await admin.get(path)
    assert current.status_code == 200, current.text
    from datetime import datetime, timedelta

    data = current.json()
    end = datetime.fromisoformat(data["final_ends_at"]) + timedelta(days=1)
    result = await admin.put(
        path,
        json={
            "expected_ends_at": data["final_ends_at"],
            "expected_subscription_id": data["subscription_id"],
            "ends_at": end.isoformat(),
        },
    )
    assert result.status_code == 200, result.text


async def test_expiry_migration_empty_roundtrip(db_engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    from tests.integration.db_fixtures import _migration

    def exercise(conn):
        migration = _migration("0033_subscription_expiry_changes.py")
        migration.op = Operations(MigrationContext.configure(conn))
        migration.downgrade()
        assert conn.scalar(text("select to_regclass('subscription_expiry_changes')")) is None
        migration.upgrade()
        assert conn.scalar(text("select count(*) from subscription_expiry_changes")) == 0

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_upgrade_creates_version_table_in_schema(db_settings):
    env = {
        **os.environ,
        "DB_HOST": db_settings.db_host,
        "DB_PORT": str(db_settings.db_port),
        "DB_NAME": db_settings.db_name,
        "DB_USER": db_settings.db_user,
        "DB_PASSWORD": db_settings.db_password.get_secret_value(),
    }
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    conn = await asyncpg.connect(
        host=db_settings.db_host,
        port=db_settings.db_port,
        database=db_settings.db_name,
        user=db_settings.db_user,
        password=db_settings.db_password.get_secret_value(),
    )
    try:
        rows = await conn.fetch(
            "select table_schema from information_schema.tables where table_name='alembic_version'"
        )
    finally:
        await conn.close()
    assert {r["table_schema"] for r in rows} == {"saiflow_v3"}


async def test_cancellation_migration_head_and_roundtrip(api, db, line, mail, db_engine):
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from tests.integration.db_fixtures import _migration
    from tests.integration.fake_stripe import create_legacy_payment
    from tests.integration.test_payment_orders import setup_payment
    from tests.integration.test_payment_webhooks import notify, session

    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("path_separator", "os")
    assert ScriptDirectory.from_config(config).get_current_head() == "0035"
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    activated, reference = await create_legacy_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    pending, _ = await create_legacy_payment(owner, org)
    await db.rollback()
    migration = _migration("0031_payment_cancellation.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        subscriptions = conn.execute(
            text("SELECT to_jsonb(subscriptions) FROM subscriptions")
        ).all()
        migration.downgrade()
        assert conn.execute(text("SELECT id,status FROM payment_orders ORDER BY id")).all() == [
            (activated["id"], "activated"),
            (pending["id"], "pending"),
        ]
        migration.upgrade()
        assert (
            conn.execute(text("SELECT to_jsonb(subscriptions) FROM subscriptions")).all()
            == subscriptions
        )
        assert conn.execute(
            text("SELECT cancelled_at,closed_session_ids FROM payment_orders ORDER BY id")
        ).all() == [(None, []), (None, [])]
        conn.execute(
            text("UPDATE payment_orders SET status='cancelled',cancelled_at=now() WHERE id=:id"),
            {"id": pending["id"]},
        )
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(
                text("UPDATE payment_orders SET status='invalid' WHERE id=:id"),
                {"id": pending["id"]},
            )

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


@pytest.mark.parametrize(
    "status,closed",
    [("cancelled", False), ("needs_attention", False), ("resolved", False), ("pending", True)],
)
async def test_cancellation_migration_refuses_evidence_loss(db_engine, status, closed):
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from tests.integration.db_fixtures import _migration

    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("path_separator", "os")
    assert ScriptDirectory.from_config(config).get_current_head() == "0035"
    migration = _migration("0031_payment_cancellation.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        conn.execute(
            text(
                "INSERT INTO payment_orders "
                "(amount,currency,livemode,status,cancelled_at,closed_session_ids) "
                "VALUES (2000,'usd',false,:status,CASE WHEN :closed THEN NULL ELSE now() END,"
                "CAST(:ids AS jsonb))"
            ),
            {"status": status, "closed": closed, "ids": '["cs_closed"]' if closed else "[]"},
        )
        with pytest.raises(DBAPIError, match="cancellation evidence"), conn.begin_nested():
            migration.downgrade()
        assert conn.scalar(text("SELECT count(*) FROM payment_orders")) == 1

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_stripe_migration_constraints_and_roundtrip(db_engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from tests.integration.db_fixtures import _migration

    migration = _migration("0030_stripe_payments.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        for values in ("-1, 'pending'", "1, 'invalid'"):
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO payment_orders (amount,status,currency,livemode) "
                        f"VALUES ({values}, 'thb', false)"
                    )
                )
        conn.execute(
            text(
                "INSERT INTO payment_orders (reference,amount,currency,livemode) "
                "VALUES ('unique-order',1,'thb',false)"
            )
        )
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(
                text(
                    "INSERT INTO payment_orders (reference,amount,currency,livemode) "
                    "VALUES ('unique-order',1,'thb',false)"
                )
            )
        recurring = _migration("0035_stripe_recurring_subscriptions.py")
        recurring.op = migration.op
        recurring.downgrade()
        customer_cancellation = _migration("0034_customer_payment_orders.py")
        customer_cancellation.op = migration.op
        customer_cancellation.downgrade()
        cancellation = _migration("0031_payment_cancellation.py")
        cancellation.op = migration.op
        cancellation.downgrade()
        migration.downgrade()
        assert conn.scalar(text("SELECT to_regclass('saiflow_v3.payment_orders')")) is None
        migration.upgrade()
        cancellation.upgrade()
        customer_cancellation.upgrade()
        recurring.upgrade()
        for table in ("payment_links", "payment_orders", "stripe_events"):
            assert conn.scalar(text(f"SELECT to_regclass('saiflow_v3.{table}')")) is not None

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_stripe_migration_refuses_downgrade_after_activation(api, db, line, mail, db_engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from tests.integration.db_fixtures import _migration
    from tests.integration.fake_stripe import create_legacy_payment
    from tests.integration.test_payment_orders import setup_payment
    from tests.integration.test_payment_webhooks import notify, session

    fake, owner, uid, org, admin = await setup_payment(api, db, line, mail)
    order, reference = await create_legacy_payment(owner, org)
    fake.sessions["cs_paid"] = session(reference)
    assert (await notify(api)).status_code == 200
    await db.rollback()
    migration = _migration("0030_stripe_payments.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        with pytest.raises(DBAPIError, match="online payment subscriptions"), conn.begin_nested():
            migration.downgrade()
        assert conn.scalar(text("SELECT count(*) FROM payment_orders")) == 1
        assert (
            conn.scalar(text("SELECT count(*) FROM subscriptions WHERE source='online_payment'"))
            == 1
        )

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_sync_migration_roundtrip(db_settings, db_engine):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from tests.db_target_guard import check_settings

    check_settings(db_settings)
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("path_separator", "os")
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_current_head() == "0035"
    env = {
        **os.environ,
        "DB_HOST": db_settings.db_host,
        "DB_PORT": str(db_settings.db_port),
        "DB_NAME": db_settings.db_name,
        "DB_USER": db_settings.db_user,
        "DB_PASSWORD": db_settings.db_password.get_secret_value(),
    }
    async with db_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO system_settings (key, value) VALUES ('sync.runtime', '{}')")
        )
    for command in (("downgrade", "0025"), ("upgrade", "head")):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *command],
            cwd=API_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        async with db_engine.connect() as conn:
            assert await conn.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0025" if command[0] == "downgrade" else "0035"
            )
            assert await conn.scalar(text("SELECT to_regclass('saiflow_v3.sync_events')")) == (
                None if command[0] == "downgrade" else "sync_events"
            )
            assert (
                await conn.scalar(
                    text("SELECT count(*) FROM system_settings WHERE key = 'sync.runtime'")
                )
                == 0
            )


async def test_card_refs_backfill_uses_each_current_config_and_safe_downgrade(
    api, line, db, db_engine
):
    """FR-REPORT-006/014: migrate actual legacy aggregate refs, including malformed drafts.
    Published snapshots remain byte-for-byte immutable; downgrade keeps delete protection."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    from tests.integration.db_fixtures import _migration
    from tests.integration.report_helpers import YEAR, published, report_org
    from tests.report_samples import page

    org = await report_org(api, line, db)
    report = await published(org.owner, org, page(org.card("a"), org.card("b"), period=YEAR))
    await db.rollback()
    migration = _migration("0017_report_card_refs.py")

    def exercise(conn):
        migration.op = Operations(MigrationContext.configure(conn))
        before = conn.execute(text("select config::text from report_snapshots order by id")).all()
        migration.downgrade()
        assert conn.scalar(text("select count(*) from report_template_refs")) == 2
        # The saved draft and current published config must be expanded separately.
        conn.execute(
            text("""update reports set draft = jsonb_set(draft, '{cards,0,id}',
            '"draft_a"'::jsonb) where id = :r"""),
            {"r": report["id"]},
        )
        legacy = conn.scalar(
            text("""insert into reports (tenant_id, name, draft)
            values (:t, 'Malformed', '{"cards": {"data": "bad"}}') returning id"""),
            {"t": org.tenant_id},
        )
        conn.execute(
            text("""insert into report_template_refs
            (report_id, kind, template_id, template_version_id) values (:r, 'DRAFT', :t, :v)"""),
            {"r": legacy, "t": org.template_id, "v": org.version_id},
        )
        migration.upgrade()
        refs = conn.execute(
            text("""select kind, card_id from report_template_refs
            where report_id = :r order by kind, card_id"""),
            {"r": report["id"]},
        ).all()
        assert refs == [
            ("DRAFT", "b"),
            ("DRAFT", "draft_a"),
            ("PUBLISHED", "a"),
            ("PUBLISHED", "b"),
        ]
        assert (
            conn.scalar(
                text("select card_id from report_template_refs where report_id = :r"), {"r": legacy}
            )
            is None
        )
        assert (
            conn.execute(text("select config::text from report_snapshots order by id")).all()
            == before
        )
        migration.downgrade()
        assert conn.scalar(text("select count(*) from report_template_refs")) == 3
        migration.upgrade()
        assert conn.scalar(text("select count(*) from report_template_refs")) == 5

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)
