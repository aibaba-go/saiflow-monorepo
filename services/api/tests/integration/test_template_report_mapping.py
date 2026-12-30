# ruff: noqa: F811
"""What a customer's own template means for the dashboards (FR-REPORT-040)."""

import copy

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.models import OcrJob
from app.services import business_document_service as docs
from tests.integration.business_helpers import OWN, business_org
from tests.integration.report_helpers import TPL, formal, join, new_template
from tests.integration.tenancy_helpers import admin_client

pytestmark = pytest.mark.integration


def f(key, name, type="string", **kw) -> dict:
    return {"kind": "field", "key": key, "name": name, "type": type} | kw


GROUPS = [
    {
        "key": "head",
        "name": "Header",
        "items": [
            f("inv_number", "Invoice No."),
            f("inv_date", "Invoice Date", "date"),
            f("vendor", "Vendor name", primary=True),
            f("vendor_tax", "Vendor Tax ID"),
            f("client", "Customer name"),
            f("client_tax", "Customer Tax ID"),
            f("note", "Note"),
        ],
    },
    {
        "key": "sums",
        "name": "Totals",
        "items": [f("vat", "VAT", "amount"), f("pay", "Grand Total", "amount")],
    },
]
SUGGESTED = {
    "doc_no": "head.inv_number",
    "doc_date": "head.inv_date",
    "seller_name": "head.vendor",
    "seller_tax_id": "head.vendor_tax",
    "buyer_name": "head.client",
    "buyer_tax_id": "head.client_tax",
    "vat_amount": "sums.vat",
    "total_amount": "sums.pay",
}


def paper(no: str, pay: str = "pay") -> dict:
    return {
        "head": {
            "inv_number": no,
            "inv_date": "2026-07-01",
            "vendor": "V",
            "vendor_tax": "0105500000002",
            "client": "Us",
            "client_tax": OWN,
        },
        "sums": {"vat": "7.00", pay: "107.00"},
    }


@pytest.fixture
async def org(api, line, db):
    return await business_org(api, line, db)


async def template(org, groups=GROUPS, code="own_invoice") -> dict:
    return await new_template(org.owner.client, org.tenant_id, groups, code)


async def mapping(org, tpl, who=None) -> dict:
    who = who or org.owner
    r = await who.client.get(f"{TPL}/{tpl['id']}/report-mapping", headers=org.h)
    assert r.status_code == 200, r.text
    return r.json()


async def confirm(org, tpl, fields, doc_type="INVOICE", revision=0, who=None):
    body = {"revision": revision, "doc_type": doc_type, "fields": fields}
    who = who or org.owner
    return await who.client.put(f"{TPL}/{tpl['id']}/report-mapping", json=body, headers=org.h)


async def scanned(db, org, tpl, data) -> str:
    version = await db.scalar(
        text("select current_version_id from document_templates where id = :t"), {"t": tpl["id"]}
    )
    job = await formal(
        db, org.tenant_id, org.owner.user_id, data, template_id=tpl["id"], version_id=version
    )
    await docs.on_official(db, await db.get(OcrJob, job.id))
    await db.commit()
    return job.id


async def expense(org) -> tuple[str, int]:
    r = await org.owner.client.get(
        "/api/v1/business-dashboards/expense",
        params={"from": "2026-07-01", "to": "2026-07-31"},
        headers=org.h,
    )
    return r.json()["amount"]["value"], r.json()["documents"]


async def attention(org) -> dict:
    r = await org.owner.client.get("/api/v1/business-dashboards/attention", headers=org.h)
    return {g["reason"]: g["count"] for g in r.json()["groups"]}


async def activate(org, tpl, groups, confirm=None):
    """Save the groups as a draft and activate it; the first call may be refused."""
    c = org.owner.client
    now = (await c.get(f"{TPL}/{tpl['id']}", headers=org.h)).json()
    if confirm is None:
        content = {"code": now["code"], "name": now["name"], "groups": groups}
        r = await c.put(
            f"{TPL}/{tpl['id']}/draft",
            json={"revision": now["revision"], "content": content},
            headers=org.h,
        )
        assert r.status_code == 200, r.text
        now = r.json()
    body = {"revision": now["revision"]} | ({} if confirm is None else {"confirm": confirm})
    return await c.post(f"{TPL}/{tpl['id']}/activate", json=body, headers=org.h)


async def test_two_templates_in_one_dashboard(org, db):  # AC-FR-REPORT-040-01
    a = await template(org)
    other = copy.deepcopy(GROUPS)
    other[1]["items"][1] = f("total_due", "ยอดรวมสุทธิ", "amount")
    b = await template(org, other, "second_invoice")
    for tpl, pay in ((a, "pay"), (b, "total_due")):
        seen = await mapping(org, tpl)
        assert (seen["status"], seen["revision"], seen["can_edit"]) == ("SUGGESTED", 0, True)
        assert seen["fields"] == SUGGESTED | {"total_amount": f"sums.{pay}"}
        r = await confirm(org, tpl, seen["fields"])
        assert r.status_code == 200, r.text
        assert (r.json()["status"], r.json()["revision"]) == ("CONFIRMED", 1)
        await scanned(db, org, tpl, paper(tpl["code"], pay))
    assert await expense(org) == ("200.00", 2)


async def test_required_fields_and_old_documents(org, db):  # AC-FR-REPORT-040-02
    tpl = await template(org)
    for i in range(5):
        await scanned(db, org, tpl, paper(f"N-{i}"))
    assert await attention(org) == {"template_unmapped": 5}
    without = {k: v for k, v in SUGGESTED.items() if k != "total_amount"}
    r = await confirm(org, tpl, without)
    assert (r.status_code, r.json()["fields"]) == (422, ["total_amount"])
    assert await expense(org) == ("0.00", 0)
    r = await confirm(org, tpl, SUGGESTED)
    assert r.json()["documents"] == {"OK": 5}
    assert await expense(org) == ("500.00", 5)
    assert await attention(org) == {}


async def test_what_is_refused(api, line, org, db):
    tpl = await template(org)
    for change, code in (
        ({"total_amount": "head.note"}, "type"),
        ({"total_amount": "sums.nothing"}, "unknown"),
        ({"profit": "sums.pay"}, "unknown"),
        ({"doc_date": "sums.pay"}, "type"),
    ):
        r = await confirm(org, tpl, SUGGESTED | change)
        assert r.status_code == 422, change
        assert [p["code"] for p in r.json()["details"]["problems"]] == [code]
    assert (await confirm(org, tpl, SUGGESTED)).status_code == 200
    r = await confirm(org, tpl, SUGGESTED)  # somebody else confirmed meanwhile
    assert (r.status_code, r.json()["details"]) == (409, {"revision": 1})

    member = await join(api, line, db, org, "M", ["report_view", "upload_ocr"])
    assert (await mapping(org, tpl, member))["can_edit"] is False
    assert (await confirm(org, tpl, SUGGESTED, revision=1, who=member)).status_code == 403
    system = await db.scalar(
        text("select id from document_templates where code = 'tax_invoice' and tenant_id is null")
    )
    assert (await mapping(org, {"id": system}))["can_edit"] is False
    assert (await confirm(org, {"id": system}, {}, "NONE", 1)).status_code == 404
    other = await business_org(api, line, db, "OTHER", None)
    r = await other.owner.client.get(f"{TPL}/{tpl['id']}/report-mapping", headers=other.h)
    assert r.status_code == 404


async def test_new_version_without_a_mapped_field(org, db, db_engine):  # AC-FR-REPORT-040-03
    tpl = await template(org)
    await confirm(org, tpl, SUGGESTED)
    await scanned(db, org, tpl, paper("OLD"))
    renamed = copy.deepcopy(GROUPS)
    renamed[1]["items"][1]["key"] = "grand"
    r = await activate(org, tpl, renamed)
    assert (r.status_code, r.json()["code"]) == (409, "report_mapping_broken")
    assert r.json()["details"] == {"fields": ["total_amount"]}
    assert (await mapping(org, tpl))["status"] == "CONFIRMED"  # nothing changed
    r = await activate(org, tpl, renamed, confirm=True)
    assert (r.status_code, r.json()["result"]) == (200, "activated")

    seen = await mapping(org, tpl)
    assert (seen["status"], seen["revision"]) == ("SUGGESTED", 2)
    assert seen["fields"]["total_amount"] == "sums.grand"
    await scanned(db, org, tpl, paper("NEW", "grand"))
    assert (await expense(org), await attention(org)) == (("100.00", 1), {"template_unmapped": 1})
    await docs.rebuild(create_sessionmaker(db_engine))  # what was counted stays counted
    assert await expense(org) == ("100.00", 1)
    # both the old and the new documents count after the new confirmation
    r = await confirm(org, tpl, seen["fields"], revision=2)
    assert r.json()["documents"] == {"OK": 2}
    assert (await expense(org), await attention(org)) == (("200.00", 2), {})


async def test_harmless_new_version(org):
    tpl = await template(org)
    await confirm(org, tpl, SUGGESTED)
    more = copy.deepcopy(GROUPS)
    more[0]["items"].append(f("extra", "Extra"))
    assert (await activate(org, tpl, more)).status_code == 200
    assert (await mapping(org, tpl))["status"] == "CONFIRMED"


async def test_not_counted(org, db):
    tpl = await template(org)
    await confirm(org, tpl, SUGGESTED)
    await scanned(db, org, tpl, paper("1"))
    r = await confirm(org, tpl, {"total_amount": "sums.pay"}, "NONE", 1)
    assert (r.json()["fields"], r.json()["documents"]) == ({}, {"EXCLUDED": 1})
    assert await expense(org) == ("0.00", 0)
    r = await confirm(org, tpl, SUGGESTED, revision=2)
    assert await expense(org) == ("100.00", 1)


async def test_platform_admin(api, org, db):
    admin = await admin_client(api, db)
    base = "/api/v1/admin/templates"
    system = await db.scalar(
        text("select id from document_templates where code = 'tax_invoice' and tenant_id is null")
    )
    url = f"{base}/{system}/report-mapping"
    seen = (await admin.get(url)).json()
    assert (seen["status"], seen["can_edit"], seen["doc_type"]) == ("CONFIRMED", True, "INVOICE")
    fields = {k: v for k, v in seen["fields"].items() if k != "salesman"}
    body = {"revision": seen["revision"], "doc_type": "INVOICE", "fields": fields}
    r = await admin.put(url, json=body)
    assert r.status_code == 200 and "salesman" not in r.json()["fields"], r.text
    own = await template(org)
    assert (await admin.get(f"{base}/{own['id']}/report-mapping")).json()["can_edit"] is False
    body = {"revision": 0, "doc_type": "NONE", "fields": {}}
    assert (await admin.put(f"{base}/{own['id']}/report-mapping", json=body)).status_code == 403
