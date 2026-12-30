"""Keeping the report summary of invoices and receipts in step with the official results
(FR-REPORT-025..028, 041; ADR-016).

`on_official` runs in the confirming transaction but inside a savepoint: whatever goes wrong
is recorded as state FAILED and never stops the confirmation. `rebuild` computes the same
rows again and keeps what people entered (direction, counterparty, receipt choice, payments,
link states)."""

import logging
from collections import Counter

from sqlalchemy import and_, case, delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.business import direction as directions
from app.business.fields import NONE
from app.business.project import extract, number_key, tax_id
from app.clock import utcnow
from app.models import (
    BusinessDocument,
    DocumentPayment,
    OcrJob,
    Organization,
    ReceiptInvoiceLink,
    ResultVersion,
    TemplateMapping,
    TemplateReportMapping,
    Tenant,
)
from app.ocr import states
from app.services import counterparty_service

log = logging.getLogger("app.business")

COPIED = (
    "doc_no",
    "doc_date",
    "payment_term",
    "due_date",
    "due_source",
    "salesman",
    "seller_name",
    "seller_tax_id",
    "seller_branch",
    "buyer_name",
    "buyer_tax_id",
    "buyer_branch",
    "discount_amount",
    "base_amount",
    "vat_amount",
    "total_amount",
    "currency",
    "extras",
)


def issuer_key(doc=BusinessDocument):
    """Who issued a document: we did, a known supplier, or an unmatched seller name."""
    seller = func.lower(func.regexp_replace(func.coalesce(doc.seller_name, ""), r"\s+", "", "g"))
    return case(
        (doc.direction == directions.SALES, literal("own")),
        (doc.counterparty_id.is_not(None), literal("c:").concat(doc.counterparty_id)),
        else_=literal("n:").concat(seller),
    )


async def _upsert(db: AsyncSession, values: dict) -> None:
    stmt = insert(BusinessDocument).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[BusinessDocument.job_id],
            set_={k: stmt.excluded[k] for k in values if k != "job_id"},
        )
    )


async def _links(db: AsyncSession, job_id: str, refs: list[str]) -> None:
    """The invoice numbers the receipt names now; a decision already made is kept."""
    keys = {number_key(r): r for r in refs}
    await db.execute(
        delete(ReceiptInvoiceLink).where(
            ReceiptInvoiceLink.receipt_job_id == job_id,
            ReceiptInvoiceLink.invoice_no_key.not_in(keys),
            ReceiptInvoiceLink.status == "SUGGESTED",
        )
    )
    if keys:
        await db.execute(
            insert(ReceiptInvoiceLink)
            .values(
                [
                    {"receipt_job_id": job_id, "invoice_no_key": k, "invoice_no": r}
                    for k, r in keys.items()
                ]
            )
            .on_conflict_do_nothing()
        )


async def _project(db: AsyncSession, job_id: str, tenant_id: int, official_at) -> str | None:
    """Write the row of one official job; returns its state, None when it does not count."""
    row = (
        await db.execute(
            select(
                ResultVersion.structured,
                TemplateMapping.template_id,
                TemplateReportMapping.doc_type,
                TemplateReportMapping.fields,
                TemplateReportMapping.status,
                Organization.tax_id,
            )
            .select_from(OcrJob)
            .join(ResultVersion, ResultVersion.id == OcrJob.confirmed_version_id)
            .join(Organization, Organization.tenant_id == OcrJob.tenant_id)
            .outerjoin(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
            .outerjoin(
                TemplateReportMapping,
                TemplateReportMapping.template_id == TemplateMapping.template_id,
            )
            .where(OcrJob.id == job_id)
        )
    ).one()
    before = (
        await db.execute(
            select(
                BusinessDocument.direction,
                BusinessDocument.direction_manual,
                BusinessDocument.counterparty_id,
                BusinessDocument.counterparty_manual,
            )
            .where(BusinessDocument.job_id == job_id)
            .with_for_update()
        )
    ).one_or_none()
    now = utcnow()
    if row.status != "CONFIRMED" or row.doc_type == NONE:
        if before is None:
            return None
        await db.execute(
            update(BusinessDocument)
            .where(BusinessDocument.job_id == job_id)
            .values(state="EXCLUDED", issues=[], updated_at=now)
        )
        return "EXCLUDED"

    found = extract(row.doc_type, row.structured, row.fields)
    side = directions.resolve(tax_id(row.tax_id), found.seller_tax_id, found.buyer_tax_id)
    if before is not None and before.direction_manual:
        side = before.direction
    state, issues = ("INCOMPLETE" if found.issues else "OK"), list(found.issues)

    party = None
    if before is not None and before.counterparty_manual:
        party = before.counterparty_id
    elif state == "OK" and side != directions.UNKNOWN:
        name, number = (
            (found.buyer_name, found.buyer_tax_id)
            if side == directions.SALES
            else (found.seller_name, found.seller_tax_id)
        )
        party = await counterparty_service.match(db, tenant_id, side, name, number)
        if party is None:
            issues.append(counterparty_service.AMBIGUOUS)

    await _upsert(
        db,
        {
            "job_id": job_id,
            "tenant_id": tenant_id,
            "template_id": row.template_id,
            "doc_type": row.doc_type,
            "state": state,
            "issues": issues,
            "doc_no_key": number_key(found.doc_no) or None,
            "direction": side,
            "counterparty_id": party,
            "official_at": official_at,
            "updated_at": now,
            **{k: getattr(found, k) for k in COPIED},
        },
    )
    await _links(db, job_id, found.invoice_refs)
    return state


async def project(db: AsyncSession, job_id: str, tenant_id: int, official_at) -> str | None:
    """`_project`, with any failure recorded instead of raised (FR-REPORT-041)."""
    try:
        async with db.begin_nested():
            return await _project(db, job_id, tenant_id, official_at)
    except Exception:
        log.exception("report summary failed for job %s", job_id)
    try:
        async with db.begin_nested():
            await _upsert(
                db,
                {
                    "job_id": job_id,
                    "tenant_id": tenant_id,
                    "state": "FAILED",
                    "issues": ["failed"],
                    "official_at": official_at,
                    "updated_at": utcnow(),
                },
            )
    except Exception:
        log.exception("report summary failure not recorded for job %s", job_id)
    return "FAILED"


async def on_official(db: AsyncSession, job: OcrJob) -> None:
    """The job just became official business data. Personal tenants have no dashboards."""
    job_id, tenant_id, official_at = job.id, job.tenant_id, job.official_at
    await db.flush()
    kind = await db.scalar(select(Tenant.kind).where(Tenant.id == tenant_id))
    if kind == "organization":
        await project(db, job_id, tenant_id, official_at)


async def on_results_deleted(db: AsyncSession, job: OcrJob) -> None:
    """The document leaves the dashboards. Its payments move to another scan of the same
    document if there is one; payments this receipt proved are removed."""
    job_id = job.id
    doc = (
        await db.execute(
            select(
                BusinessDocument.tenant_id,
                BusinessDocument.doc_type,
                BusinessDocument.direction,
                BusinessDocument.doc_no_key,
                issuer_key().label("issuer"),
            )
            .where(BusinessDocument.job_id == job_id)
            .with_for_update()
        )
    ).one_or_none()
    if doc is None:
        return
    await db.execute(delete(DocumentPayment).where(DocumentPayment.receipt_job_id == job_id))
    heir = await db.scalar(
        select(BusinessDocument.job_id)
        .where(
            BusinessDocument.tenant_id == doc.tenant_id,
            BusinessDocument.doc_type == doc.doc_type,
            BusinessDocument.direction == doc.direction,
            BusinessDocument.doc_no_key == doc.doc_no_key,
            BusinessDocument.state == "OK",
            BusinessDocument.job_id != job_id,
            issuer_key() == doc.issuer,
        )
        .order_by(BusinessDocument.official_at.desc(), BusinessDocument.job_id.desc())
        .limit(1)
        .with_for_update()
    )
    mine = DocumentPayment.document_job_id == job_id
    if heir is not None:
        await db.execute(update(DocumentPayment).where(mine).values(document_job_id=heir))
    else:
        await db.execute(delete(DocumentPayment).where(mine))
    await db.execute(delete(BusinessDocument).where(BusinessDocument.job_id == job_id))


async def rebuild(
    sessionmaker: async_sessionmaker,
    tenant_id: int | None = None,
    *,
    failed_only: bool = False,
    template_id: int | None = None,
) -> Counter:
    """Compute the rows of official results again, each in its own transaction; safe to
    repeat. Returns how many ended in each state (SKIPPED = does not count)."""
    ids = (
        select(OcrJob.id)
        .join(Tenant, and_(Tenant.id == OcrJob.tenant_id, Tenant.kind == "organization"))
        .where(OcrJob.official_at.is_not(None), OcrJob.confirmed_version_id.is_not(None))
        .order_by(OcrJob.official_at, OcrJob.id)
    )
    if tenant_id is not None:
        ids = ids.where(OcrJob.tenant_id == tenant_id)
    if failed_only:
        ids = ids.join(BusinessDocument, BusinessDocument.job_id == OcrJob.id).where(
            BusinessDocument.state == "FAILED"
        )
    if template_id is not None:
        ids = (
            ids.join(ResultVersion, ResultVersion.id == OcrJob.confirmed_version_id)
            .join(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
            .where(TemplateMapping.template_id == template_id)
        )
    counts: Counter = Counter()
    async with sessionmaker() as db:
        found = list(await db.scalars(ids))
    for job_id in found:
        async with sessionmaker() as db:
            job = await db.scalar(
                select(OcrJob)
                .where(
                    OcrJob.id == job_id,
                    OcrJob.review_status == states.CONFIRMED,
                    OcrJob.official_at.is_not(None),
                )
                .with_for_update()
            )
            if job is None:  # its results were deleted meanwhile
                continue
            state = await project(db, job.id, job.tenant_id, job.official_at)
            await db.commit()
            counts[state or "SKIPPED"] += 1
    return counts
