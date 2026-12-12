from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import (
    get_db,
    get_settings,
    get_stripe_gateway,
    get_tenant_context,
    require_csrf_header,
)
from app.schemas.loose import ensure_text
from app.schemas.payment import (
    PaymentCreatedOut,
    PaymentOrderIn,
    PaymentOrderOut,
    PaymentResumedOut,
)
from app.services import customer_payment_service, payment_order_service, payment_webhook_service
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
