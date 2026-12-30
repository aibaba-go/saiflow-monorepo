# ruff: noqa: F811
"""Rare cases that would have given wrong figures (final review of invoice-receipt-dashboards:
FR-REPORT-026, 027, 028, 030, 040, 041, 042)."""

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.models import OcrJob
from app.services import business_document_service as docs
from tests.integration.business_helpers import (
    SUPPLIER,
    business_org,
    invoice,
    official,
    payments,
    receipt,
    stored,
)
from tests.integration.test_template_report_mapping import (
    SUGGESTED,
    confirm,
    expense,
    paper,
    scanned,
    template,
)

pytestmark = pytest.mark.integration
DOC = "/api/v1/business-documents"


@pytest.fixture
async def org(api, line, db):
    return await business_org(api, line, db)


async def call(org, method, path, body=None):
    r = await org.owner.client.request(method, path, json=body, headers=org.h)
    assert r.status_code < 300, r.text
    return r.json()


async def reasons(org) -> dict[str, int]:
    body = await call(org, "GET", "/api/v1/business-dashboards/attention")
    return {g["reason"]: g["count"] for g in body["groups"]}


def bill(no="IV-1", **kw) -> dict:
    return invoice(no, "2026-07-01", base="100.00", vat="7.00", total="107.00", **kw)


def proof(refs) -> dict:
    s = ("Supplier S", SUPPLIER)
    total = {"base": "107.00", "total": "107.00"}
    return receipt("RC", "2026-07-05", seller=s, refs=refs, term=None, due=None, **total)


async def test_renamed_company_keeps_its_documents(org, db, db_engine):
    await official(db, org, bill(seller=("S Co", None)))
    party = (await call(org, "GET", "/api/v1/counterparties"))["items"][0]
    body = {"name": "S Company Ltd", "is_supplier": True, "other_names": party["other_names"]}
    out = await call(org, "PUT", f"/api/v1/counterparties/{party['id']}", body)
    assert (out["documents"], out["other_names"]) == (1, ["S Co"])
    await docs.rebuild(create_sessionmaker(db_engine), org.tenant_id)
    assert (await call(org, "GET", "/api/v1/counterparties"))["total"] == 1


async def test_payment_after_a_wrong_own_tax_id(org, db):
    job = await official(db, org, bill())
    await call(org, "POST", f"{DOC}/{job.id}/payments", {"paid_on": "2026-07-09", "amount": "7.00"})
    url = f"/api/v1/organizations/{org.tenant_id}/tax-id"
    await call(org, "PUT", url, {"tax_id": "0105500000099"})
    assert (await stored(db, job.id)).direction == "UNKNOWN"
    await db.commit()
    # the document can be put right on screen; the payment is not lost
    out = await call(org, "PATCH", f"{DOC}/{job.id}", {"direction": "EXPENSE"})
    assert (out["status"], out["unpaid_amount"]) == ("PARTIAL", "100.00")


async def test_second_scan_misses_the_invoice_number(org, db):
    await official(db, org, bill())
    first = await official(db, org, proof("IV-1"), "receipt")
    await call(org, "POST", f"{DOC}/{first.id}/links/IV-1/confirm", {})
    second = await official(db, org, proof(None), "receipt")
    assert await expense(org) == ("100.00", 1)
    assert (await call(org, "GET", f"{DOC}/{second.id}"))["links"][0]["status"] == "CONFIRMED"
    await docs.on_results_deleted(db, await db.get(OcrJob, first.id))
    await db.commit()
    assert await expense(org) == ("100.00", 1)
    assert [amount for _, amount in await payments(db)] == ["107.00"]


async def test_open_reference_on_the_older_scan_only(org, db):
    await official(db, org, bill())
    await official(db, org, proof("IV-1"), "receipt")
    await official(db, org, proof(None), "receipt")
    assert await reasons(org) == {"payment_suggestion": 1}


async def test_documents_nobody_summarized(org, db, db_engine):
    """Official before the dashboards existed, or left by an interrupted rebuild."""
    job = await official(db, org, bill())
    await db.execute(text("delete from business_documents"))
    await db.commit()
    assert await reasons(org) == {"failed": 1}
    await call(org, "POST", f"{DOC}/{job.id}/retry")
    assert (await expense(org), await reasons(org)) == (("100.00", 1), {})
    await db.execute(text("delete from business_documents"))
    await db.commit()
    counts = await docs.rebuild(create_sessionmaker(db_engine), failed_only=True)
    assert counts == {"OK": 1}
    # nothing is left to do
    assert await docs.rebuild(create_sessionmaker(db_engine), failed_only=True) == {}


async def test_rows_of_an_older_mapping(org, db, db_engine):
    await official(db, org, bill())
    await db.execute(text("update template_report_mappings set revision = revision + 1"))
    await db.commit()
    assert await reasons(org) == {"failed": 1}
    assert await docs.rebuild(create_sessionmaker(db_engine), failed_only=True) == {"OK": 1}
    assert await reasons(org) == {}


async def test_not_counted_and_back_keeps_old_versions(org, db):
    tpl = await template(org)
    await confirm(org, tpl, SUGGESTED)
    await scanned(db, org, tpl, paper("OLD", "old_total"))  # an earlier version's field name
    await db.execute(
        text(
            "update template_report_mappings set fallbacks = "
            """'{"total_amount": ["sums.old_total"]}' where template_id = :t"""
        ),
        {"t": tpl["id"]},
    )
    await db.commit()
    assert (await confirm(org, tpl, {}, "NONE", 1)).status_code == 200
    r = await confirm(org, tpl, SUGGESTED, revision=2)
    assert r.json()["documents"] == {"OK": 1}
    assert await expense(org) == ("100.00", 1)


async def test_receipt_without_a_real_reference(org, db):
    for refs in ("-", "N/A", "ไม่มี"):
        await official(db, org, proof(refs) | {"extra": {}}, "receipt")
    assert await expense(org) == ("107.00", 1)
