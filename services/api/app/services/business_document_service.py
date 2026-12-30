"""Keeping the report summary of invoices and receipts in step with the official results
(FR-REPORT-025..028, 041; ADR-016).

`on_official` runs in the confirming transaction but inside a savepoint: whatever goes wrong
is recorded as state FAILED and never stops the confirmation. `rebuild` computes the same
rows again and keeps what people entered (direction, counterparty, receipt choice, unpaid
choice, payments, link states)."""

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Sequence

from sqlalchemy import Text, and_, any_, case, cast, delete, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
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
    "paid_at_issue",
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
    await counterparty_service.lock(db, tenant_id)  # before reading our own tax ID
    row = (
        await db.execute(
            select(
                ResultVersion.structured,
                TemplateMapping.template_id,
                TemplateReportMapping.doc_type,
                TemplateReportMapping.fields,
                TemplateReportMapping.fallbacks,
                TemplateReportMapping.revision,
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
                BusinessDocument.state,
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
    if row.status != "CONFIRMED":  # waiting for a person: what was counted stays
        return None if before is None else before.state
    if row.doc_type == NONE:
        if before is None:
            return None
        await db.execute(
            update(BusinessDocument)
            .where(BusinessDocument.job_id == job_id)
            .values(state="EXCLUDED", issues=[], mapping_revision=row.revision, updated_at=now)
        )
        return "EXCLUDED"

    found = extract(row.doc_type, row.structured, row.fields, row.fallbacks)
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
            "mapping_revision": row.revision,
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


async def lock_payments(db: AsyncSession, tenant_id: int) -> None:
    await counterparty_service.lock(db, tenant_id)


async def scans(db: AsyncSession, job_id: str) -> Sequence[BusinessDocument]:
    """All scans of the same document (FR-REPORT-027), the counted one first; a document
    without a number is alone. Empty when the job has no row."""
    me = (
        select(
            BusinessDocument.tenant_id,
            BusinessDocument.doc_type,
            BusinessDocument.direction,
            BusinessDocument.doc_no_key,
            issuer_key().label("issuer"),
        )
        .where(BusinessDocument.job_id == job_id)
        .subquery()
    )
    same = and_(
        BusinessDocument.doc_type == me.c.doc_type,
        BusinessDocument.direction == me.c.direction,
        BusinessDocument.doc_no_key == me.c.doc_no_key,
        issuer_key() == me.c.issuer,
    )
    rows = await db.scalars(
        select(BusinessDocument)
        .join(me, BusinessDocument.tenant_id == me.c.tenant_id)
        .where(or_(BusinessDocument.job_id == job_id, same))
        .order_by(
            (BusinessDocument.state == "OK").desc(),
            BusinessDocument.official_at.desc(),
            BusinessDocument.job_id.desc(),
        )
        .execution_options(populate_existing=True)
    )
    return rows.all()


async def rematch(
    db: AsyncSession, tenant_id: int, touched: Callable[[str, str | None], bool]
) -> None:
    """Find the counterparty again for documents without one and for those whose other party
    (name, tax ID) is `touched`; a person's choice stays. The caller holds the lock."""
    sold = BusinessDocument.direction == directions.SALES
    name = case((sold, BusinessDocument.buyer_name), else_=BusinessDocument.seller_name)
    number = case((sold, BusinessDocument.buyer_tax_id), else_=BusinessDocument.seller_tax_id)
    open_docs = (
        BusinessDocument.tenant_id == tenant_id,
        BusinessDocument.state == "OK",
        BusinessDocument.direction != directions.UNKNOWN,
        BusinessDocument.counterparty_manual.is_(False),
    )
    groups = await db.execute(
        select(
            BusinessDocument.direction,
            name.label("name"),
            number.label("number"),
            func.bool_or(BusinessDocument.counterparty_id.is_(None)).label("without"),
        )
        .where(*open_docs)
        .group_by(BusinessDocument.direction, name, number)
        .order_by(func.min(BusinessDocument.official_at))
    )
    for g in groups.all():
        if not (g.without or touched(g.name, g.number)):
            continue
        party = await counterparty_service.match(db, tenant_id, g.direction, g.name, g.number)
        clear = func.array_remove(BusinessDocument.issues, counterparty_service.AMBIGUOUS)
        await db.execute(
            update(BusinessDocument)
            .where(
                *open_docs,
                BusinessDocument.direction == g.direction,
                name == g.name,
                number.is_not_distinct_from(g.number),
            )
            .values(
                counterparty_id=party,
                issues=clear
                if party is not None
                else func.array_append(clear, counterparty_service.AMBIGUOUS),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )


async def own_tax_id_changed(db: AsyncSession, tenant_id: int, own: str | None) -> None:
    """Decide sales or expense again, except where a person did (FR-REPORT-026). A payment
    stays with its paper: whoever paid whom, that paper is settled."""
    await counterparty_service.lock(db, tenant_id)
    found = await db.execute(
        select(
            BusinessDocument.job_id,
            BusinessDocument.direction,
            BusinessDocument.seller_tax_id,
            BusinessDocument.buyer_tax_id,
        ).where(
            BusinessDocument.tenant_id == tenant_id,
            BusinessDocument.direction_manual.is_(False),
            BusinessDocument.doc_type.is_not(None),
        )
    )
    changed: dict[str, list[str]] = {}
    for d in found.all():
        side = directions.resolve(own, d.seller_tax_id, d.buyer_tax_id)
        if side != d.direction:
            changed.setdefault(side, []).append(d.job_id)
    for side, ids in changed.items():
        await db.execute(
            update(BusinessDocument)
            .where(BusinessDocument.job_id == any_(cast(ids, ARRAY(Text))))
            .values(
                direction=side,
                counterparty_id=None,
                counterparty_manual=False,
                issues=func.array_remove(BusinessDocument.issues, counterparty_service.AMBIGUOUS),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
    if changed:
        await rematch(db, tenant_id, lambda *_: False)


async def reopen_links(db: AsyncSession, receipt_ids: Iterable[str], invoice_no_key: str) -> None:
    """The payment these receipts proved is gone, so its suggestion is open again."""
    for receipt_id in set(receipt_ids):
        await db.execute(
            update(ReceiptInvoiceLink)
            .where(
                ReceiptInvoiceLink.receipt_job_id.in_(
                    [s.job_id for s in await scans(db, receipt_id)]
                ),
                ReceiptInvoiceLink.invoice_no_key == invoice_no_key,
            )
            .values(status="SUGGESTED", updated_at=utcnow())
        )


async def on_results_deleted(db: AsyncSession, job: OcrJob) -> None:
    """The document leaves the dashboards. What people entered moves to another scan of the
    same document if there is one; otherwise its payments, and those it proved, are removed."""
    job_id, tenant_id = job.id, job.tenant_id
    if not await db.scalar(
        select(BusinessDocument.job_id).where(BusinessDocument.job_id == job_id)
    ):
        return
    await lock_payments(db, tenant_id)
    papers = await scans(db, job_id)
    doc = next(s for s in papers if s.job_id == job_id)
    heir = next((s for s in papers if s.job_id != job_id and s.state == "OK"), None)
    paid = DocumentPayment.document_job_id == job_id
    proved = DocumentPayment.receipt_job_id == job_id
    if heir is not None:
        await db.execute(update(DocumentPayment).where(paid).values(document_job_id=heir.job_id))
        await db.execute(update(DocumentPayment).where(proved).values(receipt_job_id=heir.job_id))
        decided = await db.execute(
            select(
                ReceiptInvoiceLink.invoice_no_key,
                ReceiptInvoiceLink.invoice_no,
                ReceiptInvoiceLink.status,
            ).where(
                ReceiptInvoiceLink.receipt_job_id == job_id,
                ReceiptInvoiceLink.status != "SUGGESTED",
            )
        )
        for link in decided.all():  # the other scan may have missed the number
            await db.execute(
                insert(ReceiptInvoiceLink)
                .values(
                    receipt_job_id=heir.job_id,
                    invoice_no_key=link.invoice_no_key,
                    invoice_no=link.invoice_no,
                    status=link.status,
                )
                .on_conflict_do_update(
                    index_elements=["receipt_job_id", "invoice_no_key"],
                    set_={"status": link.status},
                    where=ReceiptInvoiceLink.status == "SUGGESTED",
                )
            )
        await db.execute(
            update(BusinessDocument)
            .where(BusinessDocument.job_id == heir.job_id)
            .values(
                unpaid_manual=heir.unpaid_manual or doc.unpaid_manual,
                receipt_standalone=heir.receipt_standalone or doc.receipt_standalone,
            )
        )
    else:
        receipts = await db.scalars(
            select(DocumentPayment.receipt_job_id).where(
                paid, DocumentPayment.receipt_job_id.is_not(None)
            )
        )
        if doc.doc_no_key is not None:
            await reopen_links(db, [r for r in receipts if r], doc.doc_no_key)
        await db.execute(delete(DocumentPayment).where(or_(paid, proved)))
    await db.execute(delete(BusinessDocument).where(BusinessDocument.job_id == job_id))


async def rebuild(
    sessionmaker: async_sessionmaker,
    tenant_id: int | None = None,
    *,
    failed_only: bool = False,
    template_id: int | None = None,
) -> Counter:
    """Compute the rows of official results again, each in its own transaction; safe to
    repeat. Returns how many ended in each state (SKIPPED = does not count). `failed_only`:
    only what is not up to date, i.e. failed, never computed or of an older mapping."""
    ids = (
        select(OcrJob.id)
        .join(Tenant, and_(Tenant.id == OcrJob.tenant_id, Tenant.kind == "organization"))
        .where(OcrJob.official_at.is_not(None), OcrJob.confirmed_version_id.is_not(None))
        .order_by(OcrJob.official_at, OcrJob.id)
    )
    if tenant_id is not None:
        ids = ids.where(OcrJob.tenant_id == tenant_id)
    if failed_only:
        mapped = (
            select(ResultVersion.id.label("version_id"), TemplateReportMapping)
            .join(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
            .join(
                TemplateReportMapping,
                and_(
                    TemplateReportMapping.template_id == TemplateMapping.template_id,
                    TemplateReportMapping.status == "CONFIRMED",
                ),
            )
            .subquery()
        )
        ids = (
            ids.outerjoin(BusinessDocument, BusinessDocument.job_id == OcrJob.id)
            .outerjoin(mapped, mapped.c.version_id == OcrJob.confirmed_version_id)
            .where(
                or_(
                    BusinessDocument.state == "FAILED",
                    and_(BusinessDocument.job_id.is_(None), mapped.c.doc_type != NONE),
                    and_(
                        BusinessDocument.job_id.is_not(None),
                        mapped.c.revision.is_distinct_from(BusinessDocument.mapping_revision),
                        mapped.c.revision.is_not(None),
                    ),
                )
            )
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
