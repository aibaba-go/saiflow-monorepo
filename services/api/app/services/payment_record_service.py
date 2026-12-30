"""Payments, documents paid at issue and payment suggestions (FR-REPORT-027, 028, 031, 032,
044), and what a person decides about a document (FR-REPORT-026, 043).

Everything is judged per paper, that is over all scans of the same document. Changes in one
organization run one after another (`lock_payments`), so two people can never record more
than the unpaid amount together. The operation log names the document and the action only."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_time import bangkok_date
from app.business import direction as directions
from app.business.fields import INVOICE, RECEIPT
from app.business.payment import ZERO, Standing, standing
from app.clock import utcnow
from app.errors import AppError
from app.models import (
    BusinessDocument,
    Counterparty,
    DocumentPayment,
    OcrJob,
    ReceiptInvoiceLink,
)
from app.permissions import Permission
from app.services import audit_service, job_service, report_service
from app.services import business_document_service as documents
from app.services.audit_service import AuditEvent
from app.services.tenant_access import TenantContext, not_found

SUGGESTED, CONFIRMED, IGNORED = "SUGGESTED", "CONFIRMED", "IGNORED"


@dataclass
class Paper:
    """One document with all its scans; `counted` is the scan the dashboards use."""

    doc: BusinessDocument
    scans: Sequence[BusinessDocument]
    counted: BusinessDocument | None
    payments: Sequence[DocumentPayment]
    links: dict[str, ReceiptInvoiceLink] = field(default_factory=dict)
    statuses: dict[str, str] = field(default_factory=dict)  # of the links, over all scans
    used: Decimal = ZERO  # of a receipt: already confirmed as payment of invoices
    standing: Standing | None = None  # None: not counted, so nothing can be paid

    @property
    def ids(self) -> list[str]:
        return [s.job_id for s in self.scans]

    @property
    def standalone(self) -> bool:
        return any(s.receipt_standalone for s in self.scans)

    @property
    def proof(self) -> bool:
        """A receipt that names invoices only proves their payment (FR-REPORT-028)."""
        return bool(self.links) and not self.standalone


def conflict(code: str) -> AppError:
    return AppError(409, code, f"error.{code}")


def invalid(field_name: str) -> AppError:
    return AppError(422, "validation_error", "error.validation", [field_name])


def exceeds(code: str, name: str, value: Decimal) -> AppError:
    return AppError(422, code, f"error.{code}", ["amount"], details={name: money(value)})


def money(value: Decimal) -> str:
    return f"{value:.2f}"


# ---------------------------------------------------------------- reading


async def load(db: AsyncSession, job_id: str) -> Paper | None:
    scans = await documents.scans(db, job_id)
    doc = next((s for s in scans if s.job_id == job_id), None)
    if doc is None:
        return None
    ids = [s.job_id for s in scans]
    payments = (
        await db.scalars(
            select(DocumentPayment)
            .where(DocumentPayment.document_job_id.in_(ids))
            .order_by(DocumentPayment.paid_on, DocumentPayment.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    paper = Paper(doc, scans, scans[0] if scans[0].state == "OK" else None, payments)
    main = paper.counted or doc
    if main.doc_type == RECEIPT:
        rows = (
            await db.scalars(
                select(ReceiptInvoiceLink)
                .where(ReceiptInvoiceLink.receipt_job_id.in_(ids))
                .order_by(ReceiptInvoiceLink.invoice_no_key)
                .execution_options(populate_existing=True)
            )
        ).all()
        # one scan may miss a number another one has; what the paper says counts
        paper.links = {r.invoice_no_key: r for r in rows}
        for r in rows:
            if paper.statuses.get(r.invoice_no_key, SUGGESTED) == SUGGESTED:
                paper.statuses[r.invoice_no_key] = r.status
        paper.used = await db.scalar(
            select(func.coalesce(func.sum(DocumentPayment.amount), ZERO)).where(
                DocumentPayment.receipt_job_id.in_(ids)
            )
        ) or Decimal(ZERO)
    counted = paper.counted
    if counted is not None and counted.direction != directions.UNKNOWN and not paper.proof:
        assert counted.total_amount is not None and counted.doc_date is not None  # state OK
        paper.standing = standing(
            total=counted.total_amount,
            doc_date=counted.doc_date,
            due_date=counted.due_date,
            due_source=counted.due_source,
            paid_at_issue=counted.paid_at_issue,
            unpaid_manual=any(s.unpaid_manual for s in scans),
            paid=sum((p.amount for p in payments), ZERO),
            last_paid_on=max((p.paid_on for p in payments), default=None),
        )
    return paper


async def referenced(db: AsyncSession, receipt: Paper, key: str) -> Paper | None:
    """The counted invoice a receipt names: same number, issuer and direction."""
    main = receipt.counted
    if main is None or main.direction == directions.UNKNOWN:
        return None
    issuer = (
        select(documents.issuer_key())
        .where(BusinessDocument.job_id == main.job_id)
        .scalar_subquery()
    )
    job_id = await db.scalar(
        select(BusinessDocument.job_id)
        .where(
            BusinessDocument.tenant_id == main.tenant_id,
            BusinessDocument.doc_type == INVOICE,
            BusinessDocument.state == "OK",
            BusinessDocument.direction == main.direction,
            BusinessDocument.doc_no_key == key,
            documents.issuer_key() == issuer,
        )
        .limit(1)
    )
    return None if job_id is None else await load(db, job_id)


async def reach(db: AsyncSession, ctx: TenantContext, paper: Paper) -> tuple[str | None, bool]:
    """(the scan of the paper the caller may open, whether they may change it)."""
    owners = dict(
        (
            await db.execute(
                select(OcrJob.id, OcrJob.created_by_user_id).where(
                    OcrJob.id.in_(paper.ids), OcrJob.library_removed_at.is_(None)
                )
            )
        ).all()
    )
    seen = None
    for job_id in paper.ids:
        if job_id not in owners:
            continue
        mine = owners[job_id] == ctx.user_id
        if not mine and not ctx.has(Permission.DATA_BROWSE):
            continue
        if ctx.has(Permission.VERIFY_OWN if mine else Permission.VERIFY_OTHERS):
            return job_id, True
        seen = seen or job_id
    return seen, False


async def _links_out(db: AsyncSession, ctx: TenantContext, paper: Paper) -> list[dict]:
    if not paper.links:
        return []
    out, open_links, owed, known = [], [], ZERO, paper.counted is not None
    left = ZERO
    if paper.counted is not None:
        left = (paper.counted.total_amount or ZERO) - paper.used
    for key, link in paper.links.items():
        status = paper.statuses[key]
        invoice = await referenced(db, paper, key)
        job_id, can_edit = (None, False) if invoice is None else await reach(db, ctx, invoice)
        entry = {
            "invoice_no_key": key,
            "invoice_no": link.invoice_no,
            "status": status,
            "invoice_found": invoice is not None,
            "invoice_job_id": job_id,
            "can_confirm": False,
            "suggested_paid_on": None,
            "suggested_amount": None,
            "excess": None,
        }
        out.append(entry)
        if status == CONFIRMED or not paper.proof:
            continue
        if invoice is None or invoice.standing is None or job_id is None:
            known = known and status == IGNORED
            continue
        if invoice.standing.settled:  # paid at issue: the receipt has nothing to add
            known = False
            continue
        assert paper.counted is not None
        unpaid = invoice.standing.unpaid
        entry["can_confirm"] = can_edit
        entry["suggested_paid_on"] = paper.counted.doc_date
        entry["suggested_amount"] = money(max(min(left, unpaid), ZERO))
        if status == SUGGESTED:
            open_links.append(entry)
            owed += unpaid
    if known and left > owed:  # only when every invoice the receipt names is known
        for entry in open_links:
            entry["excess"] = money(left - owed)
    return out


async def view(db: AsyncSession, ctx: TenantContext, job: OcrJob) -> dict:
    paper = await load(db, job.id)
    if paper is None:
        raise not_found()
    main, s = paper.counted or paper.doc, paper.standing
    mine = job.created_by_user_id == ctx.user_id
    return {
        "job_id": job.id,
        "counted_job_id": None if s is None or paper.counted is None else paper.counted.job_id,
        "state": paper.doc.state,
        "issues": paper.doc.issues,
        "doc_type": paper.doc.doc_type,
        "direction": paper.doc.direction,
        "counterparty_id": paper.doc.counterparty_id,
        "standalone": paper.standalone,
        "doc_no": main.doc_no,
        "doc_date": main.doc_date,
        "total_amount": None if main.total_amount is None else money(main.total_amount),
        "status": s and s.status,
        "due_date": s and s.due_date,
        "due_source": s and s.due_source,
        "payment_date": s and s.paid_on,
        "paid_amount": s and money(s.paid),
        "unpaid_amount": s and money(s.unpaid),
        "paid_at_issue": s is not None and main.paid_at_issue,
        "can_edit": ctx.has(Permission.VERIFY_OWN if mine else Permission.VERIFY_OTHERS),
        "payments": [
            {
                "id": p.id,
                "paid_on": p.paid_on,
                "amount": money(p.amount),
                "source": p.source,
                "receipt_job_id": p.receipt_job_id,
            }
            for p in paper.payments
        ],
        "links": await _links_out(db, ctx, paper),
    }


async def visible(db: AsyncSession, ctx: TenantContext, job_id: str) -> OcrJob:
    await report_service.require(db, ctx, "view")
    return await job_service.job_access(db, ctx, job_id)


# ---------------------------------------------------------------- changing


async def _editable(db: AsyncSession, ctx: TenantContext, job_id: str) -> OcrJob:
    """The caller may verify the document, and nobody else is changing payments of the
    organization until this transaction ends."""
    await report_service.require(db, ctx, "view")
    job = await job_service.job_access(db, ctx, job_id, for_update=True)
    job_service.require_edit(ctx, job)
    await documents.lock_payments(db, ctx.tenant_id)
    return job


async def _open(db: AsyncSession, ctx: TenantContext, job_id: str) -> tuple[OcrJob, Paper]:
    job = await _editable(db, ctx, job_id)
    paper = await load(db, job_id)
    if paper is None:
        raise not_found()
    return job, paper


async def _audit(db: AsyncSession, ctx: TenantContext, action: str, job_id: str) -> None:
    await audit_service.record(
        db,
        AuditEvent(
            "user",
            str(ctx.user_id),
            f"document.{action}",
            "business_document",
            job_id,
            "success",
        ),
    )


def _check(state: Standing | None, paid_on: date, amount: Decimal) -> None:
    if state is None:
        raise conflict("document_not_counted")
    if paid_on > bangkok_date(utcnow()):
        raise invalid("paid_on")
    if amount > state.unpaid:
        raise exceeds("payment_exceeds_unpaid", "unpaid_amount", state.unpaid)


async def add_payment(
    db: AsyncSession, ctx: TenantContext, job_id: str, paid_on: date, amount: Decimal
) -> OcrJob:
    job, paper = await _open(db, ctx, job_id)
    _check(paper.standing, paid_on, amount)
    db.add(
        DocumentPayment(
            tenant_id=ctx.tenant_id,
            document_job_id=job_id,
            paid_on=paid_on,
            amount=amount,
            source="MANUAL",
            created_by_user_id=ctx.user_id,
        )
    )
    await db.flush()
    await _audit(db, ctx, "payment_add", job_id)
    return job


async def delete_payment(
    db: AsyncSession, ctx: TenantContext, job_id: str, payment_id: int
) -> OcrJob:
    """Also takes back a confirmed suggestion: it is open again afterwards."""
    job, paper = await _open(db, ctx, job_id)
    payment = next((p for p in paper.payments if p.id == payment_id), None)
    if payment is None:
        raise not_found()
    if payment.receipt_job_id is not None and paper.doc.doc_no_key is not None:
        await documents.reopen_links(db, [payment.receipt_job_id], paper.doc.doc_no_key)
    await db.execute(delete(DocumentPayment).where(DocumentPayment.id == payment_id))
    await _audit(db, ctx, "payment_delete", job_id)
    return job


async def _set_link(db: AsyncSession, paper: Paper, key: str, status: str) -> None:
    await db.execute(
        update(ReceiptInvoiceLink)
        .where(
            ReceiptInvoiceLink.receipt_job_id.in_(paper.ids),
            ReceiptInvoiceLink.invoice_no_key == key,
        )
        .values(status=status, updated_at=utcnow())
    )


async def _open_link(
    db: AsyncSession, ctx: TenantContext, job_id: str, key: str
) -> tuple[OcrJob, Paper]:
    job, paper = await _open(db, ctx, job_id)
    if key not in paper.links:
        raise not_found()
    if paper.statuses[key] == CONFIRMED:
        raise conflict("link_decided")
    return job, paper


async def confirm_link(
    db: AsyncSession,
    ctx: TenantContext,
    job_id: str,
    key: str,
    paid_on: date | None,
    amount: Decimal | None,
) -> OcrJob:
    """Record the payment a receipt proves. The caller must be allowed to verify the
    invoice as well, since it is the invoice that becomes paid."""
    job, paper = await _open_link(db, ctx, job_id, key)
    if paper.counted is None or not paper.proof:
        raise conflict("document_not_counted")
    invoice = await referenced(db, paper, key)
    if invoice is None or invoice.standing is None:
        raise conflict("invoice_not_found")
    target, can_edit = await reach(db, ctx, invoice)
    if target is None or not can_edit:
        raise AppError(403, "permission_denied", "error.permission_denied")
    assert paper.counted.total_amount is not None and paper.counted.doc_date is not None
    left = max(paper.counted.total_amount - paper.used, ZERO)
    paid_on = paid_on or paper.counted.doc_date
    if amount is None:
        amount = min(left, invoice.standing.unpaid)
    _check(invoice.standing, paid_on, amount)
    if invoice.standing.unpaid == 0:
        raise exceeds("payment_exceeds_unpaid", "unpaid_amount", ZERO)
    if amount > left or left == 0:
        raise exceeds("payment_exceeds_receipt", "receipt_amount", left)
    db.add(
        DocumentPayment(
            tenant_id=ctx.tenant_id,
            document_job_id=target,
            paid_on=paid_on,
            amount=amount,
            source="RECEIPT",
            receipt_job_id=job_id,
            created_by_user_id=ctx.user_id,
        )
    )
    await db.flush()
    await _set_link(db, paper, key, CONFIRMED)
    await _audit(db, ctx, "link_confirm", job_id)
    return job


async def ignore_link(db: AsyncSession, ctx: TenantContext, job_id: str, key: str) -> OcrJob:
    job, paper = await _open_link(db, ctx, job_id, key)
    if paper.statuses[key] != IGNORED:
        await _set_link(db, paper, key, IGNORED)
        await _audit(db, ctx, "link_ignore", job_id)
    return job


async def _set(db: AsyncSession, job_ids: list[str], **values) -> None:
    await db.execute(
        update(BusinessDocument)
        .where(BusinessDocument.job_id.in_(job_ids))
        .values(**values, updated_at=utcnow())
    )


async def set_unpaid(db: AsyncSession, ctx: TenantContext, job_id: str, unpaid: bool) -> OcrJob:
    job, paper = await _open(db, ctx, job_id)
    if paper.standing is None or paper.counted is None:
        raise conflict("document_not_counted")
    if not paper.counted.paid_at_issue:
        raise conflict("not_paid_at_issue")
    if any(s.unpaid_manual for s in paper.scans) == unpaid:
        return job
    if paper.payments:
        raise conflict("document_has_payments")
    await _set(db, paper.ids, unpaid_manual=unpaid)
    await _audit(db, ctx, "set_unpaid" if unpaid else "set_paid_at_issue", job_id)
    return job


async def set_standalone(
    db: AsyncSession, ctx: TenantContext, job_id: str, standalone: bool
) -> OcrJob:
    """Count a receipt itself, because the invoice it names was never scanned."""
    job, paper = await _open(db, ctx, job_id)
    if paper.counted is None or not paper.links:
        raise conflict("document_not_counted")
    if paper.standalone == standalone:
        return job
    if paper.payments or paper.used:
        raise conflict("document_has_payments")
    if standalone:
        for key in paper.links:
            if await referenced(db, paper, key) is not None:
                raise conflict("invoice_found")
    await _set(db, paper.ids, receipt_standalone=standalone)
    await _audit(db, ctx, "set_standalone" if standalone else "set_payment_proof", job_id)
    return job


async def set_direction(
    db: AsyncSession, ctx: TenantContext, job_id: str, direction: str
) -> OcrJob:
    job, paper = await _open(db, ctx, job_id)
    changed = paper.doc.direction != direction
    if not changed and paper.doc.direction_manual:
        return job
    values: dict = {"direction": direction, "direction_manual": True}
    if changed:
        # money paid is not money received; an unknown direction must stay correctable
        if paper.doc.direction != directions.UNKNOWN and (paper.payments or paper.used):
            raise conflict("document_has_payments")
        values["counterparty_manual"] = False  # the other party is now the other side
    await _set(db, [job_id], **values)
    await documents.project(db, job_id, ctx.tenant_id, paper.doc.official_at)
    await _audit(db, ctx, "set_direction", job_id)
    return job


async def set_counterparty(
    db: AsyncSession, ctx: TenantContext, job_id: str, counterparty_id: int
) -> OcrJob:
    job, paper = await _open(db, ctx, job_id)
    if paper.doc.state != "OK" or paper.doc.direction == directions.UNKNOWN:
        raise conflict("document_not_counted")
    sold = paper.doc.direction == directions.SALES
    found = await db.scalar(
        update(Counterparty)
        .where(Counterparty.id == counterparty_id, Counterparty.tenant_id == ctx.tenant_id)
        .values({"is_customer" if sold else "is_supplier": True})
        .returning(Counterparty.id)
    )
    if found is None:
        raise invalid("counterparty_id")
    await _set(db, [job_id], counterparty_id=counterparty_id, counterparty_manual=True)
    await documents.project(db, job_id, ctx.tenant_id, paper.doc.official_at)
    await _audit(db, ctx, "set_counterparty", job_id)
    return job


async def retry(db: AsyncSession, ctx: TenantContext, job_id: str) -> OcrJob:
    """Also for an official document that was never summarized."""
    job = await _editable(db, ctx, job_id)
    if job.official_at is None:
        raise not_found()
    await documents.project(db, job_id, ctx.tenant_id, job.official_at)
    await _audit(db, ctx, "retry", job_id)
    return job
