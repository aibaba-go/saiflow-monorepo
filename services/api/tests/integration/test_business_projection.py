# ruff: noqa: F811
"""Official invoices and receipts become report rows (FR-REPORT-025..028, 041, 043)."""

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.models import OcrJob
from app.services import business_document_service as svc
from tests.integration.business_helpers import (
    CUSTOMER,
    OWN,
    SUPPLIER,
    business_org,
    invoice,
    official,
    pay,
    payments,
    receipt,
    sale,
    stored,
)
from tests.integration.report_helpers import formal
from tests.integration.review_helpers import JOBS, confirm, org_job, review_org, set_level
from tests.integration.test_results import ai_settings, llm, sm  # noqa: F401
from tests.integration.test_reviews import decide

pytestmark = pytest.mark.integration
D = Decimal


async def directory(db) -> list[tuple]:
    rows = await db.execute(
        text(
            "select c.name, c.tax_id, c.is_supplier, c.is_customer, "
            "array_agg(n.name order by n.name) from counterparties c "
            "join counterparty_names n on n.counterparty_id = c.id group by c.id order by c.id"
        )
    )
    return [tuple(r) for r in rows]


# ---------------------------------------------------------------- values and direction


async def test_received_and_issued_invoices(api, line, db):  # AC-FR-REPORT-026-01
    org = await business_org(api, line, db)
    bought = await stored(db, (await official(db, org, invoice())).id)
    sold = await stored(db, (await official(db, org, sale(salesman="A"))).id)
    other = await stored(
        db, (await official(db, org, invoice("X-1", buyer=("Someone", CUSTOMER)))).id
    )
    assert (bought.direction, bought.state, bought.doc_type) == ("EXPENSE", "OK", "INVOICE")
    assert (bought.base_amount, bought.total_amount) == (D("202507.10"), D("216682.60"))
    assert (bought.due_date, bought.due_source) == (date(2026, 8, 24), "PRINTED")
    assert (sold.direction, sold.salesman) == ("SALES", "A")
    assert (other.direction, other.counterparty_id) == ("UNKNOWN", None)


async def test_receipt_on_credit(api, line, db):  # AC-FR-REPORT-028-01
    org = await business_org(api, line, db)
    doc = await stored(db, (await official(db, org, receipt(), "receipt")).id)
    assert (doc.doc_type, doc.direction, doc.state) == ("RECEIPT", "EXPENSE", "OK")
    assert (doc.doc_date, doc.due_date) == (date(2026, 7, 31), date(2026, 9, 29))
    assert (doc.base_amount, doc.vat_amount) == (D("1699618.12"), D("0.00"))


async def test_receipt_that_names_invoices(api, line, db):  # AC-FR-REPORT-028-02
    org = await business_org(api, line, db)
    job = await official(db, org, receipt(refs="IV-1, IV-2"), "receipt")
    rows = await db.execute(
        text("select invoice_no_key, status from receipt_invoice_links order by 1")
    )
    assert [tuple(r) for r in rows] == [("IV-1", "SUGGESTED"), ("IV-2", "SUGGESTED")]
    assert (await stored(db, job.id)).receipt_standalone is False


async def test_only_confirmed_invoice_and_receipt_templates(api, line, db):
    # AC-FR-REPORT-025-01
    org = await business_org(api, line, db)
    note = await official(db, org, {"summary": {"total_amount": "5"}}, "billing_note")
    generic = await formal(db, org.tenant_id, org.owner.user_id, {"a": {"b": "1"}})
    await svc.on_official(db, await db.get(OcrJob, generic.id))
    await db.commit()
    assert await stored(db, note.id) is None and await stored(db, generic.id) is None


async def test_receipt_page_without_total(api, line, db):  # AC-FR-REPORT-025-02
    org = await business_org(api, line, db)
    page = await official(db, org, receipt(base=None, vat=None, total=None), "receipt")
    doc = await stored(db, page.id)
    assert (doc.state, doc.issues) == ("INCOMPLETE", ["missing_total_amount"])
    assert await directory(db) == []  # an incomplete page teaches nothing


async def test_personal_tenant_has_no_rows(api, line, db):
    org = await business_org(api, line, db)
    personal = await db.scalar(
        text("select id from tenants where kind = 'personal' and owner_user_id = :u"),
        {"u": org.owner.user_id},
    )
    org.tenant_id = personal
    assert await stored(db, (await official(db, org, invoice())).id) is None


# ---------------------------------------------------------------- counterparties


async def test_supplier_learned_and_names_collected(api, line, db):  # AC-FR-REPORT-043-01
    org = await business_org(api, line, db)
    a = await official(db, org, invoice("IV-1"))
    b = await official(db, org, invoice("IV-2", seller=("Supplier S Co.", SUPPLIER)))
    assert await directory(db) == [
        ("Supplier S", SUPPLIER, True, False, ["Supplier S", "Supplier S Co."])
    ]
    assert (await stored(db, a.id)).counterparty_id == (await stored(db, b.id)).counterparty_id


async def test_covered_tax_id_is_found_by_name(api, line, db):  # AC-FR-REPORT-043-02
    org = await business_org(api, line, db)
    first = await official(db, org, invoice("IV-1"))
    covered = await official(db, org, receipt(seller=("supplier  s", "0105 5")), "receipt")
    doc = await stored(db, covered.id)
    assert doc.counterparty_id == (await stored(db, first.id)).counterparty_id
    assert doc.seller_tax_id is None  # what was read stays as it was


async def test_new_supplier_without_tax_id_learns_it_later(api, line, db):  # AC-FR-REPORT-043-03
    org = await business_org(api, line, db)
    job = await official(db, org, receipt(seller=("Supplier N", None)), "receipt")
    assert (await stored(db, job.id)).state == "OK"
    assert await directory(db) == [("Supplier N", None, True, False, ["Supplier N"])]
    await official(db, org, invoice("IV-9", seller=("Supplier N", SUPPLIER)))
    assert await directory(db) == [("Supplier N", SUPPLIER, True, False, ["Supplier N"])]


async def test_same_name_different_companies(api, line, db):
    org = await business_org(api, line, db)
    await official(db, org, invoice("IV-1", seller=("Twin", SUPPLIER)))
    await official(db, org, invoice("IV-1", seller=("Twin", "0105500000009")))
    assert len(await directory(db)) == 2
    unclear = await stored(db, (await official(db, org, invoice("IV-3", seller=("Twin", None)))).id)
    assert unclear.counterparty_id is None
    assert (unclear.state, unclear.issues) == ("OK", ["counterparty_ambiguous"])


async def test_supplier_that_also_buys(api, line, db):
    org = await business_org(api, line, db)
    await official(db, org, invoice())
    await official(db, org, sale(buyer=("Supplier S", SUPPLIER)))
    assert await directory(db) == [("Supplier S", SUPPLIER, True, True, ["Supplier S"])]


async def test_two_first_documents_at_the_same_time(api, line, db, db_engine):
    org = await business_org(api, line, db)
    jobs = []
    for no in ("IV-1", "IV-2"):  # official, but not summarized yet
        data = invoice(no, seller=("New Supplier", None))
        jobs.append(await official(db, org, data))
    await db.execute(text("update business_documents set counterparty_id = null"))
    await db.execute(text("delete from counterparties"))
    await db.commit()
    maker = create_sessionmaker(db_engine)

    async def one(job_id: str) -> None:
        async with maker() as session:
            await svc.on_official(session, await session.get(OcrJob, job_id))
            await asyncio.sleep(0.2)  # both transactions are open at once
            await session.commit()

    await asyncio.wait_for(asyncio.gather(*(one(j.id) for j in jobs)), 20)
    assert len(await directory(db)) == 1


# ---------------------------------------------------------------- confirmation and deletion


@pytest.fixture
async def flow(api, line, mail, store, sm, ai_settings, llm, db):
    """A converted Tax Invoice of an organization that is its seller, not yet confirmed."""
    org = await review_org(api, line, mail, db)
    await db.execute(
        text("update organizations set tax_id = :x where tenant_id = :t"),
        {"x": OWN, "t": org.tenant_id},
    )
    await db.commit()
    return org, await org_job(org.clerk, org, store, sm, ai_settings, llm, db)


async def test_confirm_and_delete_through_the_api(flow, db):
    org, job = flow
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    doc = await stored(db, job["id"])
    assert (doc.state, doc.direction) == ("OK", "SALES")
    r = await org.clerk.client.delete(f"{JOBS}/{job['id']}/results", headers=org.h)
    assert r.status_code in (200, 204), r.text
    assert await stored(db, job["id"]) is None


async def test_review_counts_only_after_the_last_approval(flow, db):  # AC-FR-REPORT-025-01
    org, job = flow
    await set_level(db, org.tenant_id, 1)
    assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    assert await stored(db, job["id"]) is None
    assert (await decide(org.r1, org, job["id"], 1)).status_code == 200
    assert (await stored(db, job["id"])).state == "OK"


async def test_failure_does_not_stop_the_confirmation(flow, db, db_engine, monkeypatch):
    # AC-FR-REPORT-041-01
    org, job = flow

    def broken(*_):
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(svc, "extract", broken)
        assert (await confirm(org.clerk, org, job["id"])).status_code == 200
    doc = await stored(db, job["id"])
    assert (doc.state, doc.issues) == ("FAILED", ["failed"])
    status = await db.scalar(
        text("select review_status from ocr_jobs where id = :j"), {"j": job["id"]}
    )
    assert status == "CONFIRMED"
    await db.commit()
    counts = await svc.rebuild(create_sessionmaker(db_engine), failed_only=True)
    assert counts == {"OK": 1}
    assert (await stored(db, job["id"])).state == "OK"


async def test_payments_move_to_the_other_scan(api, line, db):  # AC-FR-REPORT-027-03
    org = await business_org(api, line, db)
    first, second = await official(db, org, invoice()), await official(db, org, invoice())
    await pay(db, org, first.id, "216682.60")
    await svc.on_results_deleted(db, await db.get(OcrJob, first.id))
    await db.commit()
    assert await payments(db) == [(second.id, "216682.60")]
    await svc.on_results_deleted(db, await db.get(OcrJob, second.id))
    await db.commit()
    assert await payments(db) == []


async def test_deleting_a_receipt_removes_the_payment_it_proved(api, line, db):
    # AC-FR-REPORT-041-03
    org = await business_org(api, line, db)
    bought = await official(db, org, invoice())
    proof = await official(db, org, receipt(refs="IV-1"), "receipt")
    await pay(db, org, bought.id, "100.00")
    await pay(db, org, bought.id, "50.00", receipt=proof.id)
    await svc.on_results_deleted(db, await db.get(OcrJob, proof.id))
    await db.commit()
    assert await payments(db) == [(bought.id, "100.00")]
    assert await db.scalar(text("select count(*) from receipt_invoice_links")) == 0


# ---------------------------------------------------------------- rebuild


async def test_rebuild_twice_keeps_what_people_entered(api, line, db, db_engine):
    # AC-FR-REPORT-041-02
    org = await business_org(api, line, db)
    mine = await official(db, org, invoice("X-1", buyer=("Someone", CUSTOMER)))
    proof = await official(db, org, receipt(refs="IV-1"), "receipt")
    await db.execute(
        text(
            "update business_documents set direction = 'EXPENSE', direction_manual = true "
            "where job_id = :j"
        ),
        {"j": mine.id},
    )
    await db.execute(text("update receipt_invoice_links set status = 'IGNORED'"))
    await db.execute(
        text("update business_documents set receipt_standalone = true where job_id = :j"),
        {"j": proof.id},
    )
    await pay(db, org, mine.id, "10.00")
    # a document from before the dashboards existed
    old = await official(db, org, sale("OLD-1"))
    await db.execute(text("delete from business_documents where job_id = :j"), {"j": old.id})
    await db.commit()

    maker = create_sessionmaker(db_engine)
    for _ in range(2):
        assert await svc.rebuild(maker, org.tenant_id) == {"OK": 3}
        doc = await stored(db, mine.id)
        assert (doc.direction, doc.direction_manual) == ("EXPENSE", True)
        assert doc.counterparty_id is not None
        assert (await stored(db, proof.id)).receipt_standalone is True
        assert (await stored(db, old.id)).direction == "SALES"
        assert await db.scalar(text("select status from receipt_invoice_links")) == "IGNORED"
        assert await payments(db) == [(mine.id, "10.00")]
        await db.commit()


async def test_template_no_longer_counted(api, line, db, db_engine):
    org = await business_org(api, line, db)
    job = await official(db, org, invoice())
    await pay(db, org, job.id, "10.00")
    await db.execute(text("update template_report_mappings set doc_type = 'NONE'"))
    await db.commit()
    assert await svc.rebuild(create_sessionmaker(db_engine)) == {"EXCLUDED": 1}
    assert await payments(db) == [(job.id, "10.00")]  # kept in case it counts again
