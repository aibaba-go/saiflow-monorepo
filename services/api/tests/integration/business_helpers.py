"""Invoices and receipts for the dashboard tests: an organization with its own tax ID and
official documents on the seeded system templates. All names are invented."""

from sqlalchemy import select, text

from app.models import BusinessDocument, OcrJob
from app.services import business_document_service
from tests.integration.db_fixtures import login
from tests.integration.report_helpers import Job, Org, Who, formal, subscribe
from tests.integration.tenancy_helpers import client_like, make_org

OWN = "0105500000001"
SUPPLIER = "0105500000002"
CUSTOMER = "0105500000003"


async def business_org(api, line, db, sub: str = "OWNER", tax_id: str | None = OWN) -> Org:
    c = client_like(api)
    me = await login(c, line, sub)
    tid, _ = await make_org(db, me["user_id"], name=f"Org {sub}")
    await subscribe(db, tid)
    await db.execute(
        text("update organizations set tax_id = :x where tenant_id = :t"), {"x": tax_id, "t": tid}
    )
    await db.commit()
    return Org(tid, Who(c, me["user_id"]), 0, 0)


def invoice(
    no="IV-1",
    day="2026-07-10",
    *,
    seller=("Supplier S", SUPPLIER),
    buyer=("Our Company", OWN),
    base="202507.10",
    vat="14175.50",
    total="216682.60",
    discount=None,
    term=None,
    due="2026-08-24",
    salesman=None,
) -> dict:
    return {
        "document": {
            "invoice_no": no,
            "invoice_date": day,
            "payment_term": term,
            "due_date": due,
            "salesman": salesman,
        },
        "seller": {"name": seller[0], "tax_id": seller[1]},
        "buyer": {"name": buyer[0], "tax_id": buyer[1]},
        "summary": {
            "discount_amount": discount,
            "total_before_vat": base,
            "vat_amount": vat,
            "net_total": total,
        },
    }


def sale(no="S-1", day="2026-07-10", **kw) -> dict:
    kw.setdefault("seller", ("Our Company", OWN))
    kw.setdefault("buyer", ("Customer K", CUSTOMER))
    return invoice(no, day, **kw)


def receipt(
    no="RC-1",
    day="2026-07-31",
    *,
    seller=("Supplier N", "0105500000004"),
    buyer=("Our Company", OWN),
    base="1699618.12",
    vat="0.00",
    total="1699618.12",
    term="60",
    due="2026-09-29",
    refs=None,
) -> dict:
    data = invoice(
        no, day, seller=seller, buyer=buyer, base=base, vat=vat, total=total, term=term, due=due
    )
    head = data["document"]
    head["receipt_no"], head["delivery_date"] = head.pop("invoice_no"), head.pop("invoice_date")
    head["invoice_refs"] = refs
    return data


async def official(
    db, org: Org, structured: dict, code: str = "tax_invoice", *, user_id: int | None = None
) -> Job:
    """An official document, summarized as the confirmation does it."""
    template, version = (
        await db.execute(
            text(
                "select id, current_version_id from document_templates "
                "where code = :c and tenant_id is null"
            ),
            {"c": code},
        )
    ).one()
    job = await formal(
        db,
        org.tenant_id,
        user_id or org.owner.user_id,
        structured,
        template_id=template,
        version_id=version,
    )
    await business_document_service.on_official(db, await db.get(OcrJob, job.id))
    await db.commit()
    return job


async def stored(db, job_id: str) -> BusinessDocument | None:
    return await db.scalar(
        select(BusinessDocument)
        .where(BusinessDocument.job_id == job_id)
        .execution_options(populate_existing=True)
    )


async def pay(db, org: Org, job_id: str, amount, receipt: str | None = None) -> None:
    await db.execute(
        text(
            "insert into document_payments (tenant_id, document_job_id, paid_on, amount, source, "
            "receipt_job_id, created_by_user_id) values (:t, :j, '2026-08-20', :a, :s, :r, :u)"
        ),
        {
            "t": org.tenant_id,
            "j": job_id,
            "a": amount,
            "s": "RECEIPT" if receipt else "MANUAL",
            "r": receipt,
            "u": org.owner.user_id,
        },
    )
    await db.commit()


async def payments(db) -> list[tuple]:
    rows = await db.execute(
        text("select document_job_id, amount from document_payments order by id")
    )
    return [(j, str(a)) for j, a in rows]
