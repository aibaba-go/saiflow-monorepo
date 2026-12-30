"""Payments and decisions on a single invoice or receipt (FR-REPORT-026, 028, 031, 032, 041,
043, 044). Seeing one needs the dashboards and the document itself; changing one also needs
the right to verify it. Every change answers with the document's new state."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import PathId, get_db, get_tenant_context, require_csrf_header
from app.models import OcrJob
from app.schemas.business import BusinessDocumentOut, ConfirmLinkIn, DocumentPatchIn, PaymentIn
from app.services import payment_record_service as svc
from app.services.tenant_access import TenantContext

router = APIRouter(
    prefix="/api/v1/business-documents",
    tags=["business-documents"],
    dependencies=[Depends(require_csrf_header)],
)

Db = Annotated[AsyncSession, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]
# invoice numbers contain slashes, so the key spans path segments
LinkKey = Annotated[str, Path(max_length=400)]


async def _done(db: AsyncSession, ctx: TenantContext, job: OcrJob) -> BusinessDocumentOut:
    out = BusinessDocumentOut(**await svc.view(db, ctx, job))
    await db.commit()
    return out


@router.get("/{job_id}", operation_id="getBusinessDocument", response_model=BusinessDocumentOut)
async def get_document(job_id: str, ctx: Tenant, db: Db) -> BusinessDocumentOut:
    job = await svc.visible(db, ctx, job_id)
    return BusinessDocumentOut(**await svc.view(db, ctx, job))


@router.patch(
    "/{job_id}", operation_id="updateBusinessDocument", response_model=BusinessDocumentOut
)
async def patch_document(
    job_id: str, req: DocumentPatchIn, ctx: Tenant, db: Db
) -> BusinessDocumentOut:
    if req.direction is not None:
        job = await svc.set_direction(db, ctx, job_id, req.direction)
    elif req.counterparty_id is not None:
        job = await svc.set_counterparty(db, ctx, job_id, req.counterparty_id)
    elif req.standalone is not None:
        job = await svc.set_standalone(db, ctx, job_id, req.standalone)
    else:
        job = await svc.set_unpaid(db, ctx, job_id, bool(req.unpaid))
    return await _done(db, ctx, job)


@router.post(
    "/{job_id}/retry", operation_id="retryBusinessDocument", response_model=BusinessDocumentOut
)
async def retry(job_id: str, ctx: Tenant, db: Db) -> BusinessDocumentOut:
    return await _done(db, ctx, await svc.retry(db, ctx, job_id))


@router.post(
    "/{job_id}/payments",
    operation_id="addDocumentPayment",
    status_code=201,
    response_model=BusinessDocumentOut,
)
async def add_payment(job_id: str, req: PaymentIn, ctx: Tenant, db: Db) -> BusinessDocumentOut:
    job = await svc.add_payment(db, ctx, job_id, req.paid_on, Decimal(req.amount))
    return await _done(db, ctx, job)


@router.delete(
    "/{job_id}/payments/{payment_id}",
    operation_id="deleteDocumentPayment",
    response_model=BusinessDocumentOut,
)
async def delete_payment(
    job_id: str, payment_id: PathId, ctx: Tenant, db: Db
) -> BusinessDocumentOut:
    return await _done(db, ctx, await svc.delete_payment(db, ctx, job_id, payment_id))


@router.post(
    "/{job_id}/links/{invoice_no_key:path}/confirm",
    operation_id="confirmPaymentSuggestion",
    response_model=BusinessDocumentOut,
)
async def confirm_link(
    job_id: str, invoice_no_key: LinkKey, req: ConfirmLinkIn, ctx: Tenant, db: Db
) -> BusinessDocumentOut:
    amount = None if req.amount is None else Decimal(req.amount)
    job = await svc.confirm_link(db, ctx, job_id, invoice_no_key, req.paid_on, amount)
    return await _done(db, ctx, job)


@router.post(
    "/{job_id}/links/{invoice_no_key:path}/ignore",
    operation_id="ignorePaymentSuggestion",
    response_model=BusinessDocumentOut,
)
async def ignore_link(
    job_id: str, invoice_no_key: LinkKey, ctx: Tenant, db: Db
) -> BusinessDocumentOut:
    return await _done(db, ctx, await svc.ignore_link(db, ctx, job_id, invoice_no_key))
