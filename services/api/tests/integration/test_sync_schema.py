import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration
TABLES = {"sync_targets", "sync_rules", "sync_rule_versions", "sync_events", "sync_states"}


@pytest.fixture
async def graph(db):
    admin_id = await db.scalar(
        text(
            "INSERT INTO admin_accounts (username, password_hash) "
            "VALUES ('sync', 'unused') RETURNING id"
        )
    )
    tenant_id = await db.scalar(text("INSERT INTO tenants (kind) VALUES ('guest') RETURNING id"))
    template_id = await db.scalar(text("SELECT id FROM document_templates ORDER BY id LIMIT 1"))
    await db.execute(
        text("INSERT INTO files (id, tenant_id, original_name) VALUES ('sync-file', :t, 'PO.pdf')"),
        {"t": tenant_id},
    )
    await db.execute(
        text("INSERT INTO ocr_jobs (id, tenant_id, file_id) VALUES ('sync-job', :t, 'sync-file')"),
        {"t": tenant_id},
    )
    target_id = await db.scalar(
        text("""INSERT INTO sync_targets
        (name, host, port, database, username, password_cipher, ssl_mode,
         created_by_admin_id, updated_by_admin_id)
        VALUES ('sync', '127.0.0.1', 5432, 'saiflow_sync', 'writer', 'cipher', 'disable', :a, :a)
        RETURNING id"""),
        {"a": admin_id},
    )
    rule_id = await db.scalar(
        text("""INSERT INTO sync_rules
        (name, target_id, template_id, config, created_by_admin_id, updated_by_admin_id)
        VALUES ('po', :s, :t, '{}', :a, :a) RETURNING id"""),
        {"s": target_id, "t": template_id, "a": admin_id},
    )
    await db.execute(
        text(
            "INSERT INTO sync_rule_versions (rule_id, version, config, created_by_admin_id) "
            "VALUES (:r, 1, '{}', :a)"
        ),
        {"r": rule_id, "a": admin_id},
    )
    await db.commit()
    return {"r": rule_id, "s": target_id, "t": tenant_id}


async def test_sync_tables_exist_with_checks(db):
    names = set(
        (
            await db.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'saiflow_v3'")
            )
        ).scalars()
    )
    assert TABLES <= names
    checks = set(
        (
            await db.execute(
                text("""SELECT conname FROM pg_constraint c
    JOIN pg_namespace n ON n.oid = c.connamespace
    WHERE n.nspname = 'saiflow_v3' AND c.contype = 'c' AND conname LIKE 'sync_%'""")
            )
        ).scalars()
    )
    assert {
        "sync_targets_port",
        "sync_targets_ssl_mode",
        "sync_targets_status",
        "sync_rules_status",
        "sync_events_status",
        "sync_events_action",
        "sync_events_trigger",
    } <= checks


async def test_invalid_event_status_rejected(db, graph):
    with pytest.raises(IntegrityError) as error:
        await db.execute(
            text("""INSERT INTO sync_events (job_id, tenant_id, target_id, rule_id, trigger, status)
            VALUES ('sync-job', :t, :s, :r, 'CONFIRM', 'BOGUS')"""),
            graph,
        )
    assert "sync_events_status" in str(error.value)
    await db.rollback()


async def test_app_role_can_write_sync_tables(app_role_db, graph):
    event_id = await app_role_db.scalar(
        text("""INSERT INTO sync_events (job_id, tenant_id, target_id, rule_id, trigger)
        VALUES ('sync-job', :t, :s, :r, 'CONFIRM') RETURNING id"""),
        graph,
    )
    row = (
        await app_role_db.execute(
            text("SELECT status, attempts, action FROM sync_events WHERE id = :e"), {"e": event_id}
        )
    ).one()
    assert row == ("PENDING", 0, None)
    await app_role_db.execute(
        text(
            "UPDATE sync_events SET status = 'SUCCEEDED', action = 'WRITE', "
            "rule_version = 1 WHERE id = :e"
        ),
        {"e": event_id},
    )
    await app_role_db.execute(
        text("""INSERT INTO sync_states
    (job_id, rule_id, target_id, rule_version, tenant_id, tenant_name,
         file_name, template_code, template_version, synced_at)
    VALUES ('sync-job', :r, :s, 1, :t, 'Guest', 'PO.pdf', 'po', 1, now())"""),
        graph,
    )
    await app_role_db.execute(text("DELETE FROM sync_states WHERE job_id = 'sync-job'"))
    await app_role_db.execute(text("DELETE FROM sync_events WHERE id = :e"), {"e": event_id})
    await app_role_db.commit()
    assert await app_role_db.scalar(text("SELECT count(*) FROM sync_events")) == 0
    for name in TABLES:
        assert await app_role_db.scalar(
            text("SELECT has_table_privilege(current_user, :name, 'SELECT,INSERT,UPDATE,DELETE')"),
            {"name": f"saiflow_v3.{name}"},
        )


async def test_due_index_is_partial(db):
    definitions = dict(
        (
            await db.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'saiflow_v3' AND tablename = 'sync_events'"
                )
            )
        ).all()
    )
    assert "WHERE" in definitions.get("ix_sync_events_due", "")
    assert "next_attempt_at" in definitions["ix_sync_events_due"]
    assert (
        "PENDING" in definitions["ix_sync_events_due"]
        and "RETRYING" in definitions["ix_sync_events_due"]
    )
    assert {
        "ix_sync_events_rule_created",
        "ix_sync_events_target_created",
        "ix_sync_events_job_rule",
    } <= definitions.keys()


async def test_sync_state_references_existing_rule_version(db, graph):
    with pytest.raises(IntegrityError):
        await db.execute(
            text("""INSERT INTO sync_states
        (job_id, rule_id, target_id, rule_version, tenant_id, tenant_name,
         file_name, template_code, template_version, synced_at)
        VALUES ('sync-job', :r, :s, 99, :t, 'Guest', 'PO.pdf', 'po', 1, now())"""),
            graph,
        )
    await db.rollback()


async def test_sync_metadata_matches_migration(db_engine):
    from app.db import SCHEMA, Base

    def compare(conn):
        from sqlalchemy import inspect

        inspector = inspect(conn)
        for name in TABLES:
            model = Base.metadata.tables[f"{SCHEMA}.{name}"]
            columns = {c["name"]: c for c in inspector.get_columns(name, schema=SCHEMA)}
            assert set(columns) == set(model.columns.keys())
            for column in model.columns:
                actual = columns[column.name]
                assert actual["nullable"] == column.nullable, (name, column.name)
                assert actual["type"].compile(dialect=conn.dialect) == column.type.compile(
                    dialect=conn.dialect
                ), (name, column.name)
                if hasattr(column.type, "timezone"):
                    assert actual["type"].timezone == column.type.timezone
            assert set(inspector.get_pk_constraint(name, schema=SCHEMA)["constrained_columns"]) == {
                c.name for c in model.primary_key
            }

    async with db_engine.connect() as conn:
        await conn.run_sync(compare)
