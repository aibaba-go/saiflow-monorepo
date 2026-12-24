from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import (
    get_db,
    get_optional_stripe_gateway,
    get_settings,
    get_stripe_gateway,
    get_tenant_context,
    require_csrf_header,
)
from app.errors import AppError
from app.repositories import payment_repo
from app.schemas.loose import ensure_text
from app.schemas.payment import (
    PaymentCreatedOut,
    PaymentOrderIn,
    PaymentOrderOut,
    PaymentResumedOut,
    PortalSessionOut,
    RecurringBillingOut,
    StripeInvoiceOut,
)
from app.services import (
    customer_payment_service,
    payment_order_service,
    payment_portal_service,
    payment_webhook_service,
    recurring_payment_service,
)
from app.services.tenant_access import TenantContext

router = APIRouter(
    prefix="/api/v1/billing/payments",
    tags=["payments"],
    dependencies=[Depends(require_csrf_header)],
)
webhook_router = APIRouter(prefix="/api/v1/payments/stripe", tags=["payments"])
Db = Annotated[AsyncSession, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]
Gateway = Annotated[object, Depends(get_stripe_gateway)]


@router.post("", operation_id="createPayment", status_code=201, response_model=PaymentCreatedOut)
async def create_payment(
    req: PaymentOrderIn, ctx: Tenant, db: Db, gateway: Gateway
) -> PaymentCreatedOut:
    ensure_text(req)
    order, url = await payment_order_service.create(db, ctx, gateway, req.plan_code, req.period)
    return PaymentCreatedOut(
        order=await payment_order_service.serialize(db, order), payment_url=url
    )


@router.get("", operation_id="listPayments", response_model=list[PaymentOrderOut])
async def list_payments(ctx: Tenant, db: Db) -> list[dict]:
    return [
        await payment_order_service.serialize(db, order)
        for order in await payment_order_service.list_for_tenant(db, ctx)
    ]


@router.get("/result", operation_id="paymentResult", response_model=PaymentOrderOut)
async def payment_result(
    ctx: Tenant,
    db: Db,
    gateway: Gateway,
    session_id: Annotated[str, Query(min_length=1, max_length=255)],
) -> dict:
    order = await payment_order_service.by_session(db, ctx, gateway, session_id)
    return await payment_order_service.serialize(db, order)


@router.get("/subscription", operation_id="getRecurringBilling", response_model=RecurringBillingOut)
async def recurring_billing(
    ctx: Tenant, db: Db, gateway: Annotated[object, Depends(get_optional_stripe_gateway)]
) -> dict:
    return await recurring_payment_service.billing_snapshot(db, ctx, gateway)


@router.get("/invoices", operation_id="listPaymentInvoices", response_model=list[StripeInvoiceOut])
async def payment_invoices(ctx: Tenant, db: Db) -> list:
    payment_order_service.require_payment(ctx)
    return [
        StripeInvoiceOut.model_validate(invoice, from_attributes=True)
        for invoice in await payment_repo.invoices(db, ctx.tenant_id)
    ]


@router.post(
    "/subscription/sync", operation_id="syncRecurringBilling", response_model=RecurringBillingOut
)
async def sync_billing(ctx: Tenant, db: Db, request: Request) -> dict:
    payment_order_service.require_payment(ctx)
    gateway = get_stripe_gateway(request)
    await recurring_payment_service.sync_for_tenant(db, ctx, gateway)
    return await recurring_payment_service.billing_snapshot(db, ctx, gateway)


@router.post("/portal", operation_id="createPaymentPortal", response_model=PortalSessionOut)
async def payment_portal(
    ctx: Tenant,
    db: Db,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    payment_order_service.require_payment(ctx)
    if request.query_params or await request.body():
        raise AppError(400, "validation_error", "error.validation")
    url = await payment_portal_service.create(db, ctx, get_stripe_gateway(request), settings)
    response.headers["Cache-Control"] = "no-store"
    return {"url": url}


@router.post("/{order_id}/resume", operation_id="resumePayment", response_model=PaymentResumedOut)
async def resume_payment(order_id: int, ctx: Tenant, db: Db, request: Request) -> dict:
    await customer_payment_service.authorized_order(db, ctx, order_id)
    order, url = await customer_payment_service.resume(
        db, ctx, get_stripe_gateway(request), order_id
    )
    return {"order": await payment_order_service.serialize(db, order), "payment_url": url}


@router.post(
    "/{order_id}/cancel", operation_id="cancelCustomerPayment", response_model=PaymentOrderOut
)
async def cancel_payment(order_id: int, ctx: Tenant, db: Db, request: Request) -> dict:
    order = await customer_payment_service.authorized_order(db, ctx, order_id)
    if order.status != "cancelled" or order.cancelled_at is None:
        order = await customer_payment_service.cancel(
            db, ctx, get_stripe_gateway(request), order_id
        )
    return await payment_order_service.serialize(db, order)


@router.post(
    "/{order_id}/recheck", operation_id="recheckCustomerPayment", response_model=PaymentOrderOut
)
async def recheck_payment(order_id: int, ctx: Tenant, db: Db, request: Request) -> dict:
    await customer_payment_service.authorized_order(db, ctx, order_id)
    order = await customer_payment_service.recheck(db, ctx, get_stripe_gateway(request), order_id)
    return await payment_order_service.serialize(db, order)


@webhook_router.post("/webhook", operation_id="stripeWebhook")
async def stripe_webhook(
    request: Request,
    db: Db,
    gateway: Gateway,
    settings: Annotated[Settings, Depends(get_settings)],
    signature: Annotated[str, Header(alias="Stripe-Signature")] = "",
) -> dict:
    event = gateway.verify_event(
        await request.body(), signature, settings.stripe_webhook_secret.get_secret_value()
    )
    await payment_webhook_service.receive(db, gateway, event)
    return {"received": True}
