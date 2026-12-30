"""Tables of the invoice and receipt dashboards (ADR-016), the Receipt template and the report
mappings of the system templates (FR-TEMPLATE-015, FR-REPORT-040)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.db_fixtures import _migration
from tests.integration.report_helpers import formal, report_org

pytestmark = pytest.mark.integration
TAX = "0105500000001"


async def _party(conn, tid: int, tax_id: str | None, name: str = "S") -> int:
    return await conn.scalar(
        text(
            "insert into counterparties (tenant_id, name, tax_id, is_supplier) "
            "values (:t, :n, :x, true) returning id"
        ),
        {"t": tid, "n": name, "x": tax_id},
    )


async def _refused(db, sql: str, params: dict, match: str) -> None:
    with pytest.raises(DBAPIError, match=match):
        await db.execute(text(sql), params)
    await db.rollback()


async def _document(db, org) -> str:
    job = await formal(db, org, org.owner.user_id, {})
    await db.execute(
        text(
            "insert into business_documents (job_id, tenant_id, doc_type, state, official_at) "
            "values (:j, :t, 'INVOICE', 'OK', now())"
        ),
        {"j": job.id, "t": org.tenant_id},
    )
    await db.commit()
    return job.id


async def test_counterparty_tax_id_rules(api, line, db):
    a = await report_org(api, line, db, "A")
    b = await report_org(api, line, db, "B")
    await _party(db, a.tenant_id, TAX)
    await _party(db, b.tenant_id, TAX)  # another organization may have the same supplier
    await _party(db, a.tenant_id, None)
    await _party(db, a.tenant_id, None)
    await db.commit()
    insert = (
        "insert into counterparties (tenant_id, name, tax_id, is_supplier) values (:t,'x',:x,true)"
    )
    await _refused(db, insert, {"t": a.tenant_id, "x": TAX}, "uq_counterparties_tax_id")
    await _refused(db, insert, {"t": a.tenant_id, "x": "012345678901"}, "counterparties_tax_id")


async def test_payment_rules_and_application_role(api, line, db, app_role_db):
    org = await report_org(api, line, db)
    job = await _document(db, org)
    insert = (
        "insert into document_payments (tenant_id, document_job_id, paid_on, amount, source, "
        "created_by_user_id) values (:t, :j, '2026-12-01', :a, :s, :u)"
    )
    base = {"t": org.tenant_id, "j": job, "u": org.owner.user_id}
    await _refused(db, insert, {**base, "a": 0, "s": "MANUAL"}, "document_payments_amount")
    await _refused(db, insert, {**base, "a": 1, "s": "RECEIPT"}, "document_payments_receipt")
    await app_role_db.execute(text(insert), {**base, "a": "50000.00", "s": "MANUAL"})
    await app_role_db.execute(text("update document_payments set amount = 1"))
    await app_role_db.execute(text("delete from document_payments"))
    await app_role_db.commit()


async def test_migration_roundtrip_keeps_payments(api, line, db, db_engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    org = await report_org(api, line, db)
    job = await _document(db, org)

    def exercise(conn):
        tables, templates = (
            _migration("0036_business_dashboards.py"),
            _migration("0037_receipt_template.py"),
        )
        tables.op = templates.op = Operations(MigrationContext.configure(conn))
        conn.execute(
            text(
                "insert into document_payments (tenant_id, document_job_id, paid_on, amount, "
                "created_by_user_id) values (:t, :j, '2026-12-01', 5, :u)"
            ),
            {"t": org.tenant_id, "j": job, "u": org.owner.user_id},
        )
        with pytest.raises(DBAPIError, match="recorded payments prevent downgrade"):
            with conn.begin_nested():
                tables.downgrade()
        conn.execute(text("delete from document_payments"))
        templates.downgrade()
        tables.downgrade()
        assert conn.scalar(text("select to_regclass('business_documents')")) is None
        tables.upgrade()
        templates.upgrade()
        assert conn.scalar(text("select count(*) from template_report_mappings")) == 3

    async with db_engine.begin() as conn:
        await conn.run_sync(exercise)


async def test_receipt_seeded_once_with_confirmed_mappings(db_engine):  # AC-FR-TEMPLATE-015-01
    counts = text(
        "select count(*) from document_template_versions v join document_templates t "
        "on t.id = v.template_id where t.code = 'receipt'"
    )
    async with db_engine.begin() as conn:
        await conn.run_sync(_migration("0037_receipt_template.py").seed)
        assert await conn.scalar(counts) == 1
        rows = (
            await conn.execute(
                text(
                    "select t.code, m.doc_type, m.status, t.grant_mode "
                    "from template_report_mappings m "
                    "join document_templates t on t.id = m.template_id order by t.code"
                )
            )
        ).all()
        assert [tuple(r) for r in rows] == [
            ("billing_note", "NONE", "CONFIRMED", "PLANS"),
            ("receipt", "RECEIPT", "CONFIRMED", "PLANS"),
            ("tax_invoice", "INVOICE", "CONFIRMED", "PLANS"),
        ]


async def test_mapping_is_only_suggested_when_the_template_was_changed(db_engine):
    async with db_engine.begin() as conn:
        await conn.execute(text("delete from template_report_mappings"))
        await conn.execute(
            text(
                "with v as (insert into document_template_versions "
                "(template_id, version, name, groups, content_hash) "
                "select id, 99, name, '[]', 'x' from document_templates "
                "where code = 'tax_invoice' returning id, template_id) "
                "update document_templates t set current_version_id = v.id from v "
                "where t.id = v.template_id"
            )
        )
        await conn.run_sync(_migration("0037_receipt_template.py").seed)
        status = await conn.scalar(
            text(
                "select m.status from template_report_mappings m join document_templates t "
                "on t.id = m.template_id where t.code = 'tax_invoice'"
            )
        )
        assert status == "SUGGESTED"
