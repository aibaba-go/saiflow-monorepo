# ruff: noqa: F811
"""Payments, documents paid at issue and payment suggestions (FR-REPORT-027, 031, 032, 044)."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.billing_time import bangkok_date
from app.clock import utcnow
from app.db import create_sessionmaker
from app.models import OcrJob
from app.services import business_document_service as docs
from tests.integration.business_helpers import (
    CUSTOMER,
    business_org,
    invoice,
    official,
    payments,
    receipt,
    sale,
    stored,
)
from tests.integration.report_helpers import join

pytestmark = pytest.mark.integration
URL = "/api/v1/business-documents"
AMOUNTS = {"base": "85678.85", "vat": "5997.52", "total": "91676.37"}


def cash(no="IV-9", **kw) -> dict:
    return invoice(no, "2026-11-25", term="เงินสด", due=None, **(AMOUNTS | kw))


def credit(no="IV-5", **kw) -> dict:
    return invoice(no, "2026-11-25", due="2026-12-25", **(AMOUNTS | kw))


def proof(no="RC-7", refs="IV-5", total="91676.37") -> dict:
    seller = ("Supplier S", "0105500000002")
    return receipt(
        no, "2026-12-20", seller=seller, refs=refs, total=total, base=total, term=None, due=None
    )


@pytest.fixture
async def org(api, line, db):
    return await business_org(api, line, db)


async def call(org, method, path, body=None, who=None):
    who = who or org.owner
    return await who.client.request(method, f"{URL}/{path}", json=body, headers=org.h)


async def look(org, job, who=None) -> dict:
    r = await call(org, "GET", job.id, who=who)
    assert r.status_code == 200, r.text
    return r.json()


async def pay(org, job, amount, day="2026-12-01", who=None):
    body = {"paid_on": day, "amount": amount}
    return await call(org, "POST", f"{job.id}/payments", body, who)


async def confirm(org, job, key="IV-5", body=None, who=None):
    return await call(org, "POST", f"{job.id}/links/{key}/confirm", body or {}, who)


async def remove(db, job) -> None:
    await docs.on_results_deleted(db, await db.get(OcrJob, job.id))
    await db.commit()


def owed(body: dict) -> tuple:
    return tuple(body[k] for k in ("status", "due_date", "payment_date", "unpaid_amount"))


async def actions(db) -> list[tuple]:
    rows = await db.execute(
        text(
            "select action, target_id from audit_log "
            "where target_type = 'business_document' order by id"
        )
    )
    return [tuple(r) for r in rows]


# ---------------------------------------------------------------- recording payments


async def test_partial_payments(org, db):  # AC-FR-REPORT-031-01, 044-03
    job = await official(db, org, sale("S-1", "2026-11-25", total="91676.37", due="2026-12-25"))
    assert owed(await look(org, job)) == ("UNPAID", "2026-12-25", None, "91676.37")
    r = await pay(org, job, "50000.00", "2026-12-01")
    assert r.status_code == 201, r.text
    assert owed(r.json()) == ("PARTIAL", "2026-12-25", "2026-12-01", "41676.37")
    r = await pay(org, job, "41676.37", "2026-12-15")
    assert owed(r.json()) == ("PAID", "2026-12-25", "2026-12-15", "0.00")
    assert [p["amount"] for p in r.json()["payments"]] == ["50000.00", "41676.37"]
    assert await actions(db) == [("document.payment_add", job.id)] * 2


async def test_invalid_payments(org, db):  # AC-FR-REPORT-031-02
    job = await official(db, org, credit())
    assert (await pay(org, job, "50000.00")).status_code == 201
    r = await pay(org, job, "50000.00")
    assert (r.status_code, r.json()["code"]) == (422, "payment_exceeds_unpaid")
    assert r.json()["fields"] == ["amount"]
    assert r.json()["details"] == {"unpaid_amount": "41676.37"}
    tomorrow = bangkok_date(utcnow()) + timedelta(days=1)
    r = await pay(org, job, "1.00", tomorrow.isoformat())
    assert (r.status_code, r.json()["fields"]) == (422, ["paid_on"])
    for amount in ("0", "0.00", "-1", "1.001", "1e3", "NaN", ""):
        r = await pay(org, job, amount)
        assert (r.status_code, r.json()["fields"]) == (422, ["amount"]), amount
    assert (await look(org, job))["unpaid_amount"] == "41676.37"


async def test_delete_payment(org, db):
    job, other = await official(db, org, credit("A")), await official(db, org, credit("B"))
    pid = (await pay(org, job, "91676.37")).json()["payments"][0]["id"]
    assert (await call(org, "DELETE", f"{other.id}/payments/{pid}")).status_code == 404
    r = await call(org, "DELETE", f"{job.id}/payments/{pid}")
    assert r.status_code == 200 and owed(r.json())[0] == "UNPAID"
    assert await payments(db) == []
    assert (await actions(db))[-1] == ("document.payment_delete", job.id)


async def test_who_may_record(api, line, org, db):  # AC-FR-REPORT-031-03
    job = await official(db, org, credit())
    viewer = await join(api, line, db, org, "VIEW", ["report_view", "data_browse", "verify_own"])
    assert (await look(org, job, viewer))["can_edit"] is False
    assert (await pay(org, job, "1.00", who=viewer)).status_code == 403
    assert (await call(org, "PATCH", job.id, {"unpaid": True}, viewer)).status_code == 403
    blind = await join(api, line, db, org, "BLIND", ["report_view", "verify_own"])
    assert (await call(org, "GET", job.id, who=blind)).status_code == 404
    assert (await pay(org, job, "1.00", who=blind)).status_code == 404
    clerk = await join(api, line, db, org, "CLERK", ["verify_own"])  # no report access
    own = await official(db, org, credit("OWN"), user_id=clerk.user_id)
    assert (await pay(org, own, "1.00", who=clerk)).status_code == 403
    stranger = await business_org(api, line, db, "OTHER", CUSTOMER)
    assert (await call(stranger, "GET", job.id)).status_code == 404
    assert await payments(db) == []


async def test_documents_that_are_not_counted(org, db):
    unknown = await official(db, org, credit("U", buyer=("Someone", CUSTOMER)))
    part = await official(db, org, receipt("P", total=None, base=None, vat=None), "receipt")
    named = await official(db, org, receipt("R", refs="IV-404"), "receipt")
    for job in (unknown, part, named):
        r = await pay(org, job, "1.00")
        assert (r.status_code, r.json()["code"]) == (409, "document_not_counted")
        assert (await look(org, job))["status"] is None


async def test_two_payments_at_the_same_time(org, db):
    first, second = await official(db, org, credit()), await official(db, org, credit())
    answers = await asyncio.gather(
        *(pay(org, job, "60000.00") for job in (first, second, first, second))
    )
    assert sorted(a.status_code for a in answers) == [201, 422, 422, 422]
    assert len(await payments(db)) == 1


async def test_paid_invoice_scanned_again(org, db):  # AC-FR-REPORT-027-03
    first = await official(db, org, credit())
    await pay(org, first, "91676.37")
    second = await official(db, org, credit())
    assert owed(await look(org, second))[0] == "PAID"
    assert (await pay(org, second, "1.00")).status_code == 422
    await remove(db, first)
    body = await look(org, second)
    assert owed(body)[0] == "PAID" and len(body["payments"]) == 1


# ---------------------------------------------------------------- paid at issue


async def test_cash_documents(org, db):  # AC-FR-REPORT-044-01
    job = await official(db, org, cash())
    assert owed(await look(org, job)) == ("PAID", None, "2026-11-25", "0.00")
    r = await pay(org, job, "1.00")
    assert (r.status_code, r.json()["code"]) == (422, "payment_exceeds_unpaid")
    cash_receipt = receipt("RC-2", "2026-08-05", term=None, due=None, total="1070.00")
    job = await official(db, org, cash_receipt, "receipt")  # AC-FR-REPORT-028-03
    assert owed(await look(org, job)) == ("PAID", None, "2026-08-05", "0.00")
    job = await official(db, org, receipt("RC-3"), "receipt")  # AC-FR-REPORT-028-01
    assert owed(await look(org, job)) == ("UNPAID", "2026-09-29", None, "1699618.12")


async def test_cash_changed_to_unpaid(org, db, db_engine):  # AC-FR-REPORT-044-02
    job = await official(db, org, cash())
    unpaid = ("UNPAID", "2026-11-25", None, "91676.37")
    for _ in range(2):  # doing it twice changes and records nothing more
        r = await call(org, "PATCH", job.id, {"unpaid": True})
        assert r.status_code == 200 and owed(r.json()) == unpaid
    assert await actions(db) == [("document.set_unpaid", job.id)]
    await db.commit()
    await docs.rebuild(create_sessionmaker(db_engine), org.tenant_id)
    assert owed(await look(org, job)) == unpaid

    pid = (await pay(org, job, "1000.00")).json()["payments"][0]["id"]
    r = await call(org, "PATCH", job.id, {"unpaid": False})
    assert (r.status_code, r.json()["code"]) == (409, "document_has_payments")
    await call(org, "DELETE", f"{job.id}/payments/{pid}")
    r = await call(org, "PATCH", job.id, {"unpaid": False})
    assert owed(r.json())[:3] == ("PAID", None, "2026-11-25")


async def test_unpaid_choice_belongs_to_the_paper(org, db):
    first = await official(db, org, cash())
    await call(org, "PATCH", first.id, {"unpaid": True})
    second = await official(db, org, cash())
    assert owed(await look(org, second))[0] == "UNPAID"
    await remove(db, first)
    assert owed(await look(org, second))[0] == "UNPAID"
    r = await call(org, "PATCH", second.id, {"unpaid": False})
    assert owed(r.json())[0] == "PAID"


async def test_credit_invoice_cannot_be_switched(org, db):
    job = await official(db, org, credit())
    r = await call(org, "PATCH", job.id, {"unpaid": True})
    assert (r.status_code, r.json()["code"]) == (409, "not_paid_at_issue")


# ---------------------------------------------------------------- suggestions from receipts


async def test_confirm_suggestion(org, db):  # AC-FR-REPORT-032-01
    bought = await official(db, org, credit())
    job = await official(db, org, proof(), "receipt")
    assert (await look(org, job))["links"] == [
        {
            "invoice_no_key": "IV-5",
            "invoice_no": "IV-5",
            "status": "SUGGESTED",
            "invoice_found": True,
            "invoice_job_id": bought.id,
            "can_confirm": True,
            "suggested_paid_on": "2026-12-20",
            "suggested_amount": "91676.37",
            "excess": None,
        }
    ]
    assert owed(await look(org, bought))[0] == "UNPAID"
    r = await confirm(org, job)
    assert r.status_code == 200, r.text
    assert r.json()["links"][0]["status"] == "CONFIRMED"
    body = await look(org, bought)
    assert owed(body) == ("PAID", "2026-12-25", "2026-12-20", "0.00")
    paid = body["payments"][0]
    assert (paid["source"], paid["receipt_job_id"]) == ("RECEIPT", job.id)
    assert (await confirm(org, job)).json()["code"] == "link_decided"
    # removing the payment brings the suggestion back
    await call(org, "DELETE", f"{bought.id}/payments/{paid['id']}")
    assert (await look(org, job))["links"][0]["status"] == "SUGGESTED"
    assert [a for a, _ in await actions(db)] == ["document.link_confirm", "document.payment_delete"]


async def test_invoice_arrives_later(org, db):  # AC-FR-REPORT-032-02
    job = await official(db, org, proof(), "receipt")
    link = (await look(org, job))["links"][0]
    assert (link["invoice_found"], link["suggested_amount"]) == (False, None)
    r = await confirm(org, job)
    assert (r.status_code, r.json()["code"]) == (409, "invoice_not_found")
    await official(db, org, credit(seller=("Another", "0105500000008")))  # same number
    assert (await look(org, job))["links"][0]["invoice_found"] is False
    await official(db, org, credit())
    assert (await look(org, job))["links"][0]["suggested_amount"] == "91676.37"


async def test_receipt_larger_than_unpaid(org, db):  # AC-FR-REPORT-032-03
    bought = await official(db, org, credit())
    await pay(org, bought, "50000.00")
    job = await official(db, org, proof(total="50000.00"), "receipt")
    link = (await look(org, job))["links"][0]
    assert (link["suggested_amount"], link["excess"]) == ("41676.37", "8323.63")
    r = await confirm(org, job, body={"amount": "50000.00"})
    assert r.json()["code"] == "payment_exceeds_unpaid"
    assert (await confirm(org, job)).status_code == 200
    assert owed(await look(org, bought))[0] == "PAID"


async def test_receipt_for_two_invoices(org, db):
    a, b = [await official(db, org, credit(no, total="100.00")) for no in ("A/1", "B-1")]
    job = await official(db, org, proof(refs="A/1, B-1", total="150.00"), "receipt")
    links = (await look(org, job))["links"]
    assert [(x["suggested_amount"], x["excess"]) for x in links] == [("100.00", None)] * 2
    r = await confirm(org, job, "A%2F1", {"paid_on": "2026-12-21", "amount": "90.00"})
    assert r.status_code == 200, r.text
    r = await confirm(org, job, "B-1", {"amount": "70.00"})  # 60.00 of the receipt is left
    assert (r.status_code, r.json()["code"]) == (422, "payment_exceeds_receipt")
    assert r.json()["details"] == {"receipt_amount": "60.00"}
    assert (await confirm(org, job, "B-1")).status_code == 200
    assert [owed(await look(org, x))[3] for x in (a, b)] == ["10.00", "40.00"]


async def test_receipt_scanned_twice_pays_once(org, db):
    bought = await official(db, org, credit(total="100.00"))
    first = await official(db, org, proof(total="60.00"), "receipt")
    assert (await confirm(org, first)).status_code == 200
    second = await official(db, org, proof(total="60.00"), "receipt")
    assert (await look(org, second))["links"][0]["status"] == "CONFIRMED"
    assert (await confirm(org, second)).json()["code"] == "link_decided"
    await remove(db, first)  # the other scan still proves the payment
    assert owed(await look(org, bought))[3] == "40.00"
    assert (await look(org, second))["links"][0]["status"] == "CONFIRMED"


async def test_ignore_suggestion(org, db):
    bought = await official(db, org, credit())
    job = await official(db, org, proof(), "receipt")
    r = await call(org, "POST", f"{job.id}/links/IV-5/ignore")
    assert r.json()["links"][0]["status"] == "IGNORED"
    assert (await call(org, "POST", f"{job.id}/links/NONE/ignore")).status_code == 404
    assert owed(await look(org, bought))[0] == "UNPAID"
    assert (await confirm(org, job)).status_code == 200  # changing one's mind


async def test_deleting_the_invoice_reopens_the_suggestion(org, db):
    bought = await official(db, org, credit())
    job = await official(db, org, proof(), "receipt")
    await confirm(org, job)
    await remove(db, bought)
    link = (await look(org, job))["links"][0]
    assert (link["status"], link["invoice_found"]) == ("SUGGESTED", False)
    await official(db, org, credit())
    assert (await confirm(org, job)).status_code == 200


async def test_receipt_of_a_cash_invoice_suggests_nothing(org, db):
    bought = await official(db, org, cash("IV-5"))
    job = await official(db, org, proof(), "receipt")
    link = (await look(org, job))["links"][0]
    assert (link["invoice_found"], link["can_confirm"], link["excess"]) == (True, False, None)
    assert (await confirm(org, job)).json()["code"] == "payment_exceeds_unpaid"
    await call(org, "PATCH", bought.id, {"unpaid": True})
    assert (await look(org, job))["links"][0]["suggested_amount"] == "91676.37"


async def test_colleagues_invoice(api, line, org, db):
    await official(db, org, credit())
    clerk = await join(api, line, db, org, "CLERK", ["report_view", "verify_own"])
    job = await official(db, org, proof(), "receipt", user_id=clerk.user_id)
    link = (await look(org, job, clerk))["links"][0]
    assert (link["invoice_found"], link["can_confirm"]) == (True, False)
    assert link["invoice_job_id"] is link["suggested_amount"] is link["excess"] is None
    assert (await confirm(org, job, who=clerk)).status_code == 403
    assert await payments(db) == []


async def test_receipt_made_standalone(org, db):  # FR-REPORT-028
    job = await official(db, org, proof(), "receipt")
    r = await call(org, "PATCH", job.id, {"standalone": True})
    assert r.status_code == 200 and owed(r.json())[0] == "PAID"
    await call(org, "PATCH", job.id, {"standalone": False})
    assert (await look(org, job))["status"] is None
    await official(db, org, credit())
    r = await call(org, "PATCH", job.id, {"standalone": True})
    assert (r.status_code, r.json()["code"]) == (409, "invoice_found")


# ---------------------------------------------------------------- direction, counterparty, retry


async def test_direction_set_by_a_person(org, db):  # AC-FR-REPORT-038-02
    job = await official(db, org, credit(buyer=("Someone", CUSTOMER)))
    r = await call(org, "PATCH", job.id, {"direction": "EXPENSE"})
    assert r.status_code == 200, r.text
    assert (r.json()["direction"], owed(r.json())[0]) == ("EXPENSE", "UNPAID")
    doc = await stored(db, job.id)
    assert doc.direction_manual is True and doc.counterparty_id is not None
    await db.commit()
    await pay(org, job, "1.00")
    r = await call(org, "PATCH", job.id, {"direction": "SALES"})
    assert r.json()["code"] == "document_has_payments"
    assert (await call(org, "PATCH", job.id, {"direction": "UNKNOWN"})).status_code == 422
    assert (await call(org, "PATCH", job.id, {})).status_code == 422


async def test_counterparty_chosen_by_a_person(api, line, org, db):
    await official(db, org, credit("1", seller=("Twin", "0105500000008")))
    known = await official(db, org, credit("2", seller=("Twin", "0105500000009")))
    unclear = await official(db, org, credit("3", seller=("Twin", None)))
    party = (await stored(db, known.id)).counterparty_id
    await db.commit()
    r = await call(org, "PATCH", unclear.id, {"counterparty_id": party})
    assert (r.status_code, r.json()["issues"]) == (200, [])
    doc = await stored(db, unclear.id)
    assert (doc.counterparty_id, doc.counterparty_manual) == (party, True)
    await db.commit()
    other = await business_org(api, line, db, "OTHER", CUSTOMER)
    theirs = await official(db, other, invoice("X", buyer=("Them", CUSTOMER)))
    foreign = (await stored(db, theirs.id)).counterparty_id
    await db.commit()
    r = await call(org, "PATCH", unclear.id, {"counterparty_id": foreign})
    assert (r.status_code, r.json()["fields"]) == (422, ["counterparty_id"])


async def test_retry_after_a_failure(org, db, monkeypatch):  # AC-FR-REPORT-041-01
    def broken(*_):
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(docs, "extract", broken)
        job = await official(db, org, credit())
    assert (await look(org, job))["state"] == "FAILED"
    r = await call(org, "POST", f"{job.id}/retry")
    assert (r.status_code, r.json()["state"]) == (200, "OK")


async def test_no_values_in_the_operation_log(org, db):
    job = await official(db, org, credit())
    await pay(org, job, "1234.56")
    rows = await db.execute(text("select * from audit_log where action like 'document.%'"))
    logged = " ".join(str(r) for r in rows)
    assert job.id in logged
    for value in ("1234.56", "IV-5", "Supplier"):
        assert value not in logged


async def test_expired_plan(org, db):
    job = await official(db, org, credit())
    await db.execute(text("delete from subscriptions where source = 'admin'"))
    await db.commit()
    assert (await call(org, "GET", job.id)).json()["code"] == "report_unavailable"
