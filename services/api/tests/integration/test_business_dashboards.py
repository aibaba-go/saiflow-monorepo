# ruff: noqa: F811
"""The three dashboards, their lists, the attention list and the export
(FR-REPORT-024, 025, 027..029, 033..039). Today is moved to 2026-12-30."""

import io
from datetime import UTC, datetime

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from app.repositories import business_query
from app.services import business_dashboard_service as svc
from tests.integration.business_helpers import (
    CUSTOMER,
    OWN,
    business_org,
    invoice,
    official,
    pay,
    receipt,
    sale,
)
from tests.integration.db_fixtures import login
from tests.integration.report_helpers import formal, join
from tests.integration.tenancy_helpers import client_like

pytestmark = pytest.mark.integration
URL = "/api/v1/business-dashboards"
JUL, AUG = ("2026-07-01", "2026-07-31"), ("2026-08-01", "2026-08-31")
NOV, DEC = ("2026-11-01", "2026-11-30"), ("2026-12-01", "2026-12-31")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(svc, "utcnow", lambda: datetime(2026, 12, 30, 5, tzinfo=UTC))


@pytest.fixture
async def org(api, line, db):
    return await business_org(api, line, db)


async def ask(org, path, period=None, who=None, **params):
    if period:
        params |= {"from": period[0], "to": period[1]}
    who = who or org.owner
    return await who.client.get(f"{URL}/{path}", params=params, headers=org.h)


async def get(org, path, period=None, who=None, **params) -> dict:
    r = await ask(org, path, period, who, **params)
    assert r.status_code == 200, r.text
    return r.json()


def plain(no, day, base, *, sold=False, **kw) -> dict:
    """An invoice without VAT."""
    kw = {"base": base, "vat": "0.00", "total": base, "due": None} | kw
    return (sale if sold else invoice)(no, day, **kw)


async def attention(org, who=None) -> dict[str, int]:
    body = await get(org, "attention", who=who)
    assert body["count"] == sum(g["count"] for g in body["groups"])
    return {g["reason"]: g["count"] for g in body["groups"]}


# ---------------------------------------------------------------- amounts


async def test_balance(org, db):  # AC-FR-REPORT-029-01
    await official(db, org, plain("S-1", "2026-07-05", "2500000.00", sold=True))
    await official(db, org, invoice())
    await official(db, org, receipt(), "receipt")
    body = await get(org, "overview", JUL)
    assert body["expense"]["value"] == "1902125.22"
    assert body["balance"]["value"] == "597874.78"
    assert (body["invoices"], body["receipts"]) == (2, 1)
    assert [x["doc_no"] for x in body["latest"]] == ["RC-1", "IV-1", "S-1"]


async def test_discount_and_vat(org, db):  # AC-FR-REPORT-029-02, AC-FR-REPORT-034-02
    await official(
        db, org, invoice("D", base="85678.85", vat="5997.52", total="91676.37", discount="1748.55")
    )
    await official(db, org, sale(base="200000.00", vat="14000.00", total="214000.00"))
    body = await get(org, "expense", JUL)
    assert (body["amount"]["value"], body["discount"], body["vat"]) == (
        "85678.85",
        "1748.55",
        "5997.52",
    )
    assert [(r["name"], r["amount"]) for r in body["discount_ranking"]] == [
        ("Supplier S", "1748.55")
    ]
    body = await get(org, "overview", JUL)
    assert (body["vat_output"], body["vat_input"], body["vat_net"]) == (
        "14000.00",
        "5997.52",
        "8002.48",
    )


async def test_receipts_that_prove_a_payment_are_not_counted(org, db):  # AC-FR-REPORT-028-02
    await official(db, org, invoice())
    before = await get(org, "expense", JUL)
    await official(db, org, receipt(refs="IV-1"), "receipt")
    after = await get(org, "expense", JUL)
    assert before == after and after["amount"]["value"] == "202507.10"


async def test_only_official_invoices_and_receipts(org, db):  # AC-FR-REPORT-025-01, 025-02
    await official(db, org, invoice())
    waiting = {"official": False, "review": "PENDING_L1"}
    await formal(db, org.tenant_id, org.owner.user_id, invoice("W"), **waiting)
    await official(db, org, {"summary": {"total_amount": "5"}}, "billing_note")
    for _ in range(2):
        page = receipt("RC-9", base=None, vat=None, total=None)
        await official(db, org, page, "receipt")
    await official(db, org, receipt("RC-9"), "receipt")
    assert (await get(org, "expense", JUL))["amount"]["value"] == "1902125.22"
    assert (await attention(org))["incomplete"] == 2


# ---------------------------------------------------------------- payable and receivable


async def test_payable_and_aging(org, db):  # AC-FR-REPORT-033-01, AC-FR-REPORT-033-02, 028-01
    bought = await official(db, org, invoice())
    await official(db, org, receipt(), "receipt")
    owed = (await get(org, "expense", AUG))["owed"]
    amounts = {a["bucket"]: a["amount"] for a in owed["aging"]}
    assert owed["amount"] == "1916300.72"
    assert (amounts["not_due"], amounts["d1_30"]) == ("1699618.12", "216682.60")
    await db.execute(
        text(
            "insert into document_payments (tenant_id, document_job_id, paid_on, amount, "
            "created_by_user_id) values (:t, :j, '2026-09-05', 216682.60, :u)"
        ),
        {"t": org.tenant_id, "j": bought.id, "u": org.owner.user_id},
    )
    await db.commit()
    assert (await get(org, "expense", AUG))["owed"] == owed
    later = await get(org, "overview", ("2026-09-01", "2026-09-10"))
    assert later["payable"]["amount"] == "1699618.12"
    # the list shows today's state, the amount behind the aging figure stays as of the cut-off
    body = await get(org, "expense/documents", AUG, aging="d1_30")
    assert body["totals"]["owed_at_cutoff"] == "216682.60"
    assert (body["items"][0]["status"], body["items"][0]["payment_date"]) == ("PAID", "2026-09-05")


async def test_aging_edges(org, db):
    for no, due in (
        ("A", "2026-08-31"), ("B", "2026-08-30"), ("C", "2026-08-01"), ("D", "2026-07-31"),
        ("E", "2026-07-02"), ("F", "2026-07-01"), ("G", "2026-06-02"), ("H", "2026-06-01"),
        ("I", None),
    ):  # fmt: skip
        await official(db, org, plain(no, "2026-05-01", "1.00", due=due))
    owed = (await get(org, "expense", AUG))["owed"]
    assert [a["documents"] for a in owed["aging"]] == [1, 2, 2, 2, 1, 1]
    assert sum(float(a["amount"]) for a in owed["aging"]) == float(owed["amount"]) == 9
    for a in owed["aging"]:  # AC-FR-REPORT-038-01
        body = await get(org, "expense/documents", AUG, aging=a["bucket"])
        assert body["totals"]["owed_at_cutoff"] == a["amount"]


async def test_cash_is_not_payable(org, db):  # AC-FR-REPORT-044-01
    await official(db, org, plain("C", "2026-11-25", "100.00", term="เงินสด"))
    body = await get(org, "expense", NOV)
    assert (body["amount"]["value"], body["owed"]["amount"]) == ("100.00", "0.00")
    row = (await get(org, "expense/documents", NOV))["items"][0]
    assert (row["due_date"], row["payment_date"], row["status"]) == (None, "2026-11-25", "PAID")


async def test_due_soon(org, db):  # AC-FR-REPORT-035-02
    for no, due in (("A", "2026-09-29"), ("B", "2026-10-15"), ("C", "2026-09-10")):
        job = await official(db, org, plain(no, "2026-08-10", "100.00", due=due))
    await pay(db, org, job.id, "100.00")
    assert [d["doc_no"] for d in (await get(org, "expense", AUG))["due_soon"]] == ["A"]


async def test_overdue_customers(org, db):  # AC-FR-REPORT-036-02
    await official(db, org, plain("A", "2026-07-10", "40000.00", sold=True, due="2026-08-21"))
    await official(db, org, plain("B", "2026-08-10", "7.00", sold=True, due="2026-09-21"))
    late = (await get(org, "sales", AUG))["overdue"]
    assert [(x["name"], x["amount"], x["documents"]) for x in late] == [
        ("Customer K", "40000.00", 1)
    ]
    body = await get(
        org, "sales/documents", AUG, overdue=True, counterparty=late[0]["counterparty"]
    )
    assert body["totals"]["owed_at_cutoff"] == "40000.00"


# ---------------------------------------------------------------- rankings, trend, comparison


async def test_suppliers_are_merged(org, db):  # AC-FR-REPORT-035-01, 038-01
    s = "0105500000002"
    await official(db, org, plain("1", "2026-07-01", "100000.00", seller=("Supplier S", s)))
    await official(db, org, plain("2", "2026-07-02", "100000.00", seller=("Suplier S.", s)))
    await official(db, org, plain("3", "2026-07-03", "300000.00", seller=("T", "0105500000009")))
    body = await get(org, "expense", JUL)
    assert [(r["name"], r["amount"], r["share_pct"]) for r in body["ranking"]] == [
        ("T", "300000.00", "60.0"),
        ("Supplier S", "200000.00", "40.0"),
    ]
    assert (body["top1_share_pct"], body["top3_share_pct"]) == ("60.0", "100.0")
    for r in body["ranking"]:
        found = await get(org, "expense/documents", JUL, counterparty=r["counterparty"])
        assert (found["totals"]["base"], found["totals"]["documents"]) == (
            r["amount"],
            r["documents"],
        )


async def test_salesmen(org, db):  # AC-FR-REPORT-036-01
    await official(db, org, plain("1", "2026-07-01", "80000.00", sold=True, salesman="ก "))
    await official(db, org, plain("2", "2026-07-02", "20000.00", sold=True))
    body = await get(org, "sales", JUL)
    assert [(x["salesman"], x["amount"]) for x in body["salesmen"]] == [
        ("ก", "80000.00"),
        (None, "20000.00"),
    ]
    assert body["amount"]["value"] == "100000.00"
    found = await get(org, "sales/documents", JUL, salesman="")
    assert found["totals"]["base"] == "20000.00"


async def test_balance_trend(org, db):  # AC-FR-REPORT-034-01
    await official(db, org, plain("1", "2026-11-02", "100000.00", sold=True))
    await official(db, org, plain("2", "2026-11-30", "130000.00"))
    trend = (await get(org, "overview", DEC))["trend"]
    assert trend == {"year": 2026, "values": [None] * 10 + ["-30000.00", None], "previous": None}
    await official(db, org, plain("3", "2025-03-01", "5.00"))
    assert (await get(org, "overview", DEC))["trend"]["previous"][2] == "-5.00"
    found = await get(org, "expense/documents", DEC, month="2026-11")
    assert found["totals"]["base"] == "130000.00"


async def test_comparison(org, db):  # AC-FR-REPORT-037-01
    await official(db, org, plain("1", "2026-11-02", "110000.00", sold=True))
    await official(db, org, plain("2", "2026-10-31", "100000.00", sold=True))
    amount = (await get(org, "sales", NOV, compare="month"))["amount"]
    assert (amount["previous"]["value"], amount["previous"]["change_pct"]) == ("100000.00", "10.0")
    assert (amount["year_before"]["value"], amount["year_before"]["change_pct"]) == (None, None)
    # this month so far against the same days of the month before
    amount = (await get(org, "sales", ("2026-12-01", "2026-12-30"), compare="mtd"))["amount"]
    assert (amount["value"], amount["previous"]["change_pct"]) == ("0.00", "-100.0")
    assert (amount["previous"]["to"], amount["year_before"]) == ("2026-11-30", None)


# ---------------------------------------------------------------- scans of the same paper


async def test_duplicates(org, store, db):  # AC-FR-REPORT-027-01, AC-FR-REPORT-027-02
    data = plain("D", "2026-07-01", "85678.85")
    first, second = await official(db, org, data), await official(db, org, data)
    body = await get(org, "expense", JUL)
    assert (body["amount"]["value"], body["documents"]) == ("85678.85", 1)
    assert (body["duplicate_groups"], body["duplicate_scans"]) == (1, 2)
    row = (await get(org, "expense/documents", JUL, duplicates=True))["items"][0]
    assert (row["job_id"], row["scan_job_ids"]) == (second.id, [second.id, first.id])
    r = await org.owner.client.delete(f"/api/v1/ocr/jobs/{second.id}/results", headers=org.h)
    assert r.status_code in (200, 204), r.text
    body = await get(org, "expense", JUL)
    assert (body["amount"]["value"], body["duplicate_groups"]) == ("85678.85", 0)


# ---------------------------------------------------------------- who sees what


async def test_member_without_data_browse(api, line, org, db):  # AC-FR-REPORT-024-01
    clerk = await join(api, line, db, org, "CLERK", ["report_view", "verify_own", "export"])
    await official(db, org, plain("BOSS-1", "2026-07-01", "1000.00", seller=("Secret", None)))
    await official(db, org, invoice("U", "2026-07-01", buyer=("Someone", CUSTOMER)))
    mine = plain("MINE", "2026-07-02", "10.00", seller=("Known", None))
    await official(db, org, mine, user_id=clerk.user_id)
    proof = receipt("P", seller=("Secret", None), refs="BOSS-1")
    await official(db, org, proof, "receipt", user_id=clerk.user_id)

    assert (await get(org, "expense", JUL))["amount"]["value"] == "1010.00"
    for view in ("overview", "expense"):
        r = await ask(org, view, JUL, clerk)
        assert "1000.00" not in r.text and "BOSS-1" not in r.text
    assert (await get(org, "expense", JUL, clerk))["amount"]["value"] == "10.00"
    rows = await get(org, "expense/documents", JUL, clerk)
    assert [(x["doc_no"], x["can_edit"]) for x in rows["items"]] == [("MINE", True)]
    reader = await join(api, line, db, org, "READER", ["report_view", "data_browse", "verify_own"])
    rows = await get(org, "expense/documents", JUL, reader)
    assert {x["can_edit"] for x in rows["items"]} == {False}
    # the colleague's invoice is known to exist, so the receipt is a suggestion
    assert await attention(org, clerk) == {"payment_suggestion": 1, "counterparty_no_tax_id": 1}
    assert (await attention(org))["direction_unknown"] == 1
    sheet = await exported(org, "expense", JUL, clerk)
    assert [r[0] for r in sheet[1:]] == ["MINE"]


async def test_who_is_refused(
    api, line, org, db
):  # AC-FR-REPORT-024-02, 024-03, AC-FR-REPORT-039-02
    await official(db, org, invoice())
    plain_member = await join(api, line, db, org, "M", ["verify_own", "data_browse", "export"])
    viewer = await join(api, line, db, org, "V", ["report_view", "data_browse"])
    paths = ["overview", "expense", "sales", "expense/documents", "expense/export"]
    for path in paths:
        assert (await ask(org, path, JUL, plain_member)).status_code == 403
    assert (await ask(org, "attention", who=plain_member)).status_code == 403
    assert (await ask(org, "expense/export", JUL, viewer)).status_code == 403
    assert (await ask(org, "expense", JUL, viewer)).status_code == 200

    c = client_like(api)
    await login(c, line, "SOLO")
    r = await c.get(f"{URL}/expense", params={"from": JUL[0], "to": JUL[1]})  # personal tenant
    assert r.status_code == 403
    other = await business_org(api, line, db, "OTHER", CUSTOMER)
    assert (await get(other, "expense", JUL))["documents"] == 0
    await db.execute(text("delete from subscriptions where source = 'admin'"))
    await db.commit()
    assert (await ask(org, "expense", JUL)).json()["code"] == "report_unavailable"


async def test_invalid_requests(org):
    for path, params in (
        ("expense", {"from": "2026-07-31", "to": "2026-07-01"}),
        ("expense", {"from": "2010-07-31", "to": "2026-07-01"}),
        ("expense", {}),
        ("expense/documents", {"from": JUL[0], "to": JUL[1], "month": "2026-13"}),
        ("expense/documents", {"from": JUL[0], "to": JUL[1], "aging": "x"}),
    ):
        assert (await ask(org, path, **params)).status_code == 422, params


async def test_slow_query(org, monkeypatch):
    async def slow(db, *_):
        await business_query.rows(db, "select pg_sleep(5)", {})

    monkeypatch.setattr(business_query, "TIMEOUT_MS", 50)
    monkeypatch.setattr(business_query, "counted", slow)
    r = await ask(org, "expense", JUL)
    assert (r.status_code, r.json()["code"]) == (503, "query_timeout")


# ---------------------------------------------------------------- attention


async def test_attention_reasons(org, db):  # FR-REPORT-038
    await official(db, org, invoice("OK-1"))
    await official(db, org, invoice("U", buyer=("Someone", CUSTOMER)))
    usd = invoice("USD", total=None)
    job = await official(db, org, usd)
    await db.execute(
        text("update business_documents set issues = '{currency_not_thb}' where job_id = :j"),
        {"j": job.id},
    )
    failed = await official(db, org, invoice("F"))
    await db.execute(
        text("update business_documents set state = 'FAILED' where job_id = :j"), {"j": failed.id}
    )
    await official(db, org, receipt("R1", refs="NOWHERE-1"), "receipt")
    s = ("Supplier S", "0105500000002")
    await official(db, org, receipt("R2", seller=s, refs="OK-1"), "receipt")
    paid = await official(db, org, invoice("PAID-1"))
    await pay(db, org, paid.id, "216682.60")
    await official(db, org, receipt("R3", seller=s, refs="PAID-1"), "receipt")  # nothing to do
    alone = await official(db, org, receipt("R4", seller=s, refs="OK-1"), "receipt")
    await db.execute(
        text("update business_documents set receipt_standalone = true where job_id = :j"),
        {"j": alone.id},
    )
    await official(db, org, plain("N", "2026-07-01", "5.00", seller=("No Tax", None)))
    await db.commit()
    assert await attention(org) == {
        "currency_not_thb": 1,
        "direction_unknown": 1,
        "failed": 1,
        "invoice_not_found": 1,
        "payment_suggestion": 1,
        "standalone_invoice_found": 1,
        "counterparty_no_tax_id": 1,
    }


async def test_unmapped_template(org, db):
    await official(db, org, invoice())
    await db.execute(text("delete from template_report_mappings where doc_type = 'RECEIPT'"))
    await db.commit()
    await official(db, org, receipt(), "receipt")
    body = await get(org, "attention")
    assert [(g["reason"], g["items"][0]["template_name"]) for g in body["groups"]] == [
        ("template_unmapped", "Receipt / ใบเสร็จรับเงิน")
    ]


# ---------------------------------------------------------------- export


async def exported(org, view, period, who=None, **params) -> list[tuple]:
    r = await ask(org, f"{view}/export", period, who, **params)
    assert r.status_code == 200, r.text
    return list(load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))


async def test_export_has_every_row(org, db):  # AC-FR-REPORT-039-01
    for i in range(46):
        await official(db, org, plain(f"N-{i}", "2026-07-02", "10.25", seller=("=1+1", None)))
    listed = await get(org, "expense/documents", JUL, page_size=8)
    assert (len(listed["items"]), listed["totals"]["documents"]) == (8, 46)
    r = await ask(org, "expense/export", JUL)
    ws = load_workbook(io.BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert len(rows) == 47
    head = rows[0]
    assert head[6:8] == ("Payment Due Date", "Payment Date")
    column = head.index("Amount before VAT")
    assert f"{sum(x[column] for x in rows[1:]):.2f}" == listed["totals"]["base"] == "471.50"
    name = ws.cell(2, head.index("Counterparty") + 1)
    assert (name.value, name.data_type, name.quotePrefix) == ("=1+1", "s", True)
    log = await db.execute(
        text("select target_id from audit_log where action = 'dashboard.export'")
    )
    assert [x for (x,) in log] == [f"{org.tenant_id}/expense/2026-07-01..2026-07-31/scope=all"]


async def test_export_of_sales_with_filter(org, db):
    await official(db, org, plain("1", "2026-07-01", "80.00", sold=True, salesman="A"))
    await official(db, org, plain("2", "2026-07-02", "20.00", sold=True))
    rows = await exported(org, "sales", JUL, salesman="A", language="zh")
    assert rows[0][7] == "收款日期" and [r[0] for r in rows[1:]] == ["1"]
    assert (await exported(org, "sales", JUL))[0][7] == "Payment Received Date"
    assert OWN not in str(rows)  # the other party's tax ID is shown, not ours
