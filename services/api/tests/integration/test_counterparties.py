# ruff: noqa: F811
"""The organization's own tax ID and the counterparty directory (FR-SYS-211, FR-REPORT-026,
042, 043)."""

import asyncio

import pytest
from sqlalchemy import text

from app.db import create_sessionmaker
from app.services import business_document_service as docs
from tests.integration.business_helpers import (
    CUSTOMER,
    OWN,
    SUPPLIER,
    business_org,
    invoice,
    official,
    pay,
    payments,
    sale,
    stored,
)
from tests.integration.report_helpers import join
from tests.integration.tenancy_helpers import approved_org

pytestmark = pytest.mark.integration
URL = "/api/v1/counterparties"
NEW = "0105500000077"


@pytest.fixture
async def org(api, line, db):
    return await business_org(api, line, db)


async def call(org, method, path="", body=None, who=None, **params):
    who = who or org.owner
    return await who.client.request(method, f"{URL}{path}", json=body, params=params, headers=org.h)


async def listed(org, **params) -> list[dict]:
    r = await call(org, "GET", **params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def one(org, name: str) -> dict:
    return next(p for p in await listed(org) if p["name"] == name)


async def put(org, party: dict, who=None, **changes):
    body = {k: v for k, v in party.items() if k not in ("id", "documents")} | changes
    return await call(org, "PUT", f"/{party['id']}", body, who)


def bought(no, name, tax=None, base="100.00", day="2026-07-10") -> dict:
    return invoice(no, day, seller=(name, tax), base=base, vat="0.00", total=base)


async def ranking(org) -> list[tuple]:
    r = await org.owner.client.get(
        "/api/v1/business-dashboards/expense",
        params={"from": "2026-07-01", "to": "2026-07-31"},
        headers=org.h,
    )
    return [(x["name"], x["amount"]) for x in r.json()["ranking"]]


async def log(db, prefix: str) -> list[tuple]:
    rows = await db.execute(
        text("select action, target_id from audit_log where action like :p order by id"),
        {"p": f"{prefix}%"},
    )
    return [tuple(r) for r in rows]


# ---------------------------------------------------------------- the own tax ID


async def set_tax(org, value, who=None):
    who = who or org.owner
    return await who.client.put(
        f"/api/v1/organizations/{org.tenant_id}/tax-id", json={"tax_id": value}
    )


async def test_own_tax_id_decides_the_direction(api, line, db):
    # AC-FR-SYS-211-01, AC-FR-REPORT-026-02
    org = await business_org(api, line, db, tax_id=None)
    c = await official(db, org, invoice("C"))
    d = await official(db, org, sale("D"))
    assert (await stored(db, d.id)).direction == "UNKNOWN"
    await db.commit()
    r = await org.owner.client.patch(
        f"/api/v1/business-documents/{c.id}", json={"direction": "EXPENSE"}, headers=org.h
    )
    assert r.status_code == 200, r.text
    r = await set_tax(org, f" {OWN} ")
    assert r.status_code == 200, r.text
    assert (r.json()["tax_id"], r.json()["tax_id_verified"]) == (OWN, False)
    assert r.json()["verification_status"] == "none"
    doc = await stored(db, d.id)
    assert (doc.direction, doc.counterparty_id is not None) == ("SALES", True)
    assert (await stored(db, c.id)).direction == "EXPENSE"
    await db.commit()
    assert [(p["name"], p["is_customer"]) for p in await listed(org, role="customer")] == [
        ("Customer K", True)
    ]
    # the other way round when the number is somebody else's
    await set_tax(org, CUSTOMER)
    doc = await stored(db, d.id)
    assert (doc.direction, doc.counterparty_id is not None) == ("EXPENSE", True)
    assert (await stored(db, c.id)).direction == "EXPENSE"
    await db.commit()
    assert (await set_tax(org, None)).json()["tax_id"] is None
    assert (await stored(db, d.id)).counterparty_id is None
    await db.commit()
    assert await log(db, "org.tax") == [("org.tax_id", str(org.tenant_id))] * 3


async def test_own_tax_id_refused(api, line, org, db):  # AC-FR-SYS-211-02
    member = await join(api, line, db, org, "M", ["member_manage", "report_view"])
    for bad in ("010550000000", "01055000000011", "01055OOOOOOO1", "๐๑๐๕๕๐๐๐๐๐๐๐๑"):
        r = await set_tax(org, bad)
        assert (r.status_code, r.json()["fields"]) == (400, ["tax_id"])
    assert (await set_tax(org, NEW, member)).status_code == 403
    await set_tax(org, OWN)  # unchanged: nothing to log
    assert await log(db, "org.tax") == []


async def test_verified_tax_id(api, db, line, mail):  # AC-FR-SYS-211-03
    owner, _, tid, admin = await approved_org(api, db, line, mail)
    url = f"/api/v1/organizations/{tid}"
    assert (await owner.put(f"{url}/tax-id", json={"tax_id": NEW})).status_code == 200
    data = {"legal_name": "L", "tax_id": OWN, "registered_address": "A"}
    await owner.post(f"{url}/verification", json=data)
    base = "/api/v1/admin/verification-applications"
    waiting = (await admin.get(base, params={"status": "pending"})).json()[0]["id"]
    assert (await admin.post(f"{base}/{waiting}/approve")).status_code == 200
    body = (await owner.get(url)).json()
    assert (body["tax_id"], body["tax_id_verified"]) == (OWN, True)
    r = await owner.put(f"{url}/tax-id", json={"tax_id": NEW})
    assert (r.status_code, r.json()["code"]) == (409, "tax_id_verified")


async def test_tax_id_changes_while_a_document_is_confirmed(org, db, db_engine):
    job = await official(db, org, sale("S"))
    maker = create_sessionmaker(db_engine)
    from app.models import OcrJob

    async with maker() as session:  # summarized with the old number, not committed yet
        await docs.on_official(session, await session.get(OcrJob, job.id))
        change = asyncio.create_task(set_tax(org, CUSTOMER))
        await asyncio.sleep(0.3)
        assert not change.done()
        await session.commit()
    assert (await asyncio.wait_for(change, 10)).status_code == 200
    assert (await stored(db, job.id)).direction == "EXPENSE"


# ---------------------------------------------------------------- the directory


async def test_add_a_tax_id(org, db):  # AC-FR-REPORT-042-01
    await official(db, org, bought("1", "N"))
    await official(db, org, bought("2", "Other"))
    n, other = await one(org, "N"), await one(org, "Other")
    r = await put(org, n, tax_id=NEW)
    assert (r.status_code, r.json()["tax_id"]) == (200, NEW)
    assert await log(db, "counterparty") == [("counterparty.update", str(n["id"]))]
    r = await put(org, other, tax_id=NEW)
    assert (r.status_code, r.json()["code"]) == (409, "counterparty_tax_id_taken")
    assert r.json()["details"] == {"counterparty_id": n["id"], "name": "N"}
    r = await put(org, other, tax_id=NEW[:12])
    assert (r.status_code, r.json()["fields"]) == (422, ["tax_id"])
    for bad in ({"name": "  "}, {"is_supplier": False}, {"other_tax_ids": ["1"]}):
        assert (await put(org, other, **bad)).status_code == 422, bad
    assert [p["name"] for p in await listed(org, without_tax_id=True)] == ["Other"]
    # the list of documents now shows the number and says where it is from
    r = await org.owner.client.get(
        "/api/v1/business-dashboards/expense/documents",
        params={"from": "2026-07-01", "to": "2026-07-31", "counterparty": n["id"]},
        headers=org.h,
    )
    row = r.json()["items"][0]
    assert (row["tax_id"], row["tax_id_from_directory"]) == (NEW, True)


async def test_merge(org, db, db_engine):  # AC-FR-REPORT-042-02
    await official(db, org, bought("1", "S Co., Ltd.", SUPPLIER, "100000.00"))
    second = await official(db, org, bought("2", "S Company", NEW, "50000.00"))
    await official(db, org, sale("3", buyer=("S Company", NEW)))
    await pay(db, org, second.id, "10.00")
    into, gone = await one(org, "S Co., Ltd."), await one(org, "S Company")
    r = await call(org, "POST", f"/{into['id']}/merge", {"source_id": gone["id"]})
    assert r.status_code == 200, r.text
    merged = r.json()
    assert merged["other_names"] == ["S Company"] and merged["other_tax_ids"] == [NEW]
    assert (merged["tax_id"], merged["documents"], merged["is_customer"]) == (SUPPLIER, 3, True)
    assert await ranking(org) == [("S Co., Ltd.", "150000.00")]
    # neither the next scan nor a rebuild brings the merged one back
    await official(db, org, bought("4", "S Company", NEW, "1.00"))
    await docs.rebuild(create_sessionmaker(db_engine), org.tenant_id)
    assert await ranking(org) == [("S Co., Ltd.", "150001.00")]
    assert await payments(db) == [(second.id, "10.00")]
    assert await log(db, "counterparty") == [("counterparty.merge", f"{into['id']}<-{gone['id']}")]
    r = await call(org, "POST", f"/{into['id']}/merge", {"source_id": into["id"]})
    assert r.status_code == 422


async def test_corrected_tax_id_keeps_its_documents(org, db, db_engine):
    await official(db, org, bought("1", "N", SUPPLIER))  # the scan misread the number
    r = await put(org, await one(org, "N"), tax_id=NEW)
    assert (r.json()["other_tax_ids"], r.json()["documents"]) == ([SUPPLIER], 1)
    await docs.rebuild(create_sessionmaker(db_engine), org.tenant_id)
    await official(db, org, bought("2", "N", NEW))
    assert [(p["name"], p["documents"]) for p in await listed(org)] == [("N", 2)]
    # the old number turns out to be another company's: it takes its documents along
    body = {"name": "M", "tax_id": SUPPLIER, "is_supplier": True}
    r = await call(org, "POST", "", body)
    assert (r.status_code, r.json()["documents"]) == (201, 1)
    assert (await one(org, "N"))["other_tax_ids"] == []


async def test_other_names(org, db):
    await official(db, org, bought("1", "Long Name Ltd."))
    await official(db, org, bought("2", "LN"))
    long, short = await one(org, "Long Name Ltd."), await one(org, "LN")
    r = await call(org, "DELETE", f"/{short['id']}")
    assert (r.status_code, r.json()["code"]) == (409, "counterparty_in_use")
    # the same name on two entries: a person has to say which one is meant
    await put(org, long, other_names=["LN"])
    unclear = await official(db, org, bought("3", "l n"))
    doc = await stored(db, unclear.id)
    assert (doc.counterparty_id, doc.issues) == (None, ["counterparty_ambiguous"])
    await db.commit()
    await call(org, "POST", f"/{long['id']}/merge", {"source_id": short["id"]})
    doc = await stored(db, unclear.id)
    assert (doc.counterparty_id, doc.issues) == (long["id"], [])
    await db.commit()
    # a removed name is a company of its own again
    r = await put(org, await one(org, "Long Name Ltd."), other_names=[])
    assert (r.json()["documents"], r.json()["other_names"]) == (1, [])
    assert sorted(p["documents"] for p in await listed(org)) == [1, 2]


async def test_a_persons_choice_stays(org, db):
    job = await official(db, org, bought("1", "A", SUPPLIER))
    await official(db, org, bought("2", "B", NEW))
    a, b = await one(org, "A"), await one(org, "B")
    r = await org.owner.client.patch(
        f"/api/v1/business-documents/{job.id}", json={"counterparty_id": b["id"]}, headers=org.h
    )
    assert r.status_code == 200, r.text
    await put(org, a, name="A2")
    assert (await stored(db, job.id)).counterparty_id == b["id"]
    await db.commit()
    assert (await call(org, "DELETE", f"/{a['id']}")).status_code == 204
    assert [p["name"] for p in await listed(org)] == ["B"]


async def test_create_and_search(org, db):
    for i in range(3):
        body = {"name": f"Shop {i}", "is_customer": True, "other_names": [f"ร้าน {i}", f"SHOP{i}"]}
        r = await call(org, "POST", "", body)
        assert r.status_code == 201, r.text
    assert r.json()["other_names"] == ["ร้าน 2"]
    assert [p["name"] for p in await listed(org, q="ร้าน2")] == ["Shop 2"]
    assert await listed(org, q="%") == [] == await listed(org, role="supplier")
    r = await call(org, "GET", page=2, page_size=2)
    assert (r.json()["total"], len(r.json()["items"]), r.json()["can_edit"]) == (3, 1, True)


async def test_who_may_use_the_directory(api, line, org, db):  # AC-FR-REPORT-042-03
    await official(db, org, bought("1", "Secret Supplier", SUPPLIER))
    party = await one(org, "Secret Supplier")
    viewer = await join(api, line, db, org, "V", ["report_view", "verify_others"])
    r = await call(org, "GET", who=viewer)
    assert r.status_code == 403 and "Secret" not in r.text
    reader = await join(api, line, db, org, "R", ["report_view", "data_browse"])
    r = await call(org, "GET", who=reader)
    assert (r.status_code, r.json()["can_edit"]) == (200, False)
    assert (await put(org, party, reader, name="X")).status_code == 403
    other = await business_org(api, line, db, "OTHER", CUSTOMER)
    mine = (await call(other, "POST", "", {"name": "Mine", "is_supplier": True})).json()
    assert (await put(other, party, name="X")).status_code == 404
    assert (await call(other, "DELETE", f"/{party['id']}")).status_code == 404
    for a, b in ((mine, party), (party, mine)):
        r = await call(other, "POST", f"/{a['id']}/merge", {"source_id": b["id"]})
        assert r.status_code == 404
    assert (await one(org, "Secret Supplier"))["documents"] == 1
