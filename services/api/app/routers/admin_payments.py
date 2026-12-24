from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import (
    AdminContext,
    PathId,
    get_admin,
    get_db,
    get_optional_stripe_gateway,
    get_settings,
    get_stripe_gateway,
    require_csrf_header,
)
from app.errors import AppError
from app.repositories import payment_repo
from app.schemas.loose import ensure_text
from app.schemas.payment import (
    AdminPaymentOrderOut,
    AdminRecurringSubscriptionOut,
    AdminStripeInvoiceOut,
    PaymentConfigOut,
    PaymentLinkIn,
    PaymentLinkOut,
    PaymentLinkResult,
    PaymentResolveIn,
    PaymentStatus,
)
from app.services import (
    payment_link_service,
    payment_order_service,
    payment_webhook_service,
    recurring_payment_service,
)
from app.services.audit_service import record
from app.services.organization_service import Actor

router = APIRouter(
    prefix="/api/v1/admin", tags=["admin-payments"], dependencies=[Depends(require_csrf_header)]
)
Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[AdminContext, Depends(get_admin)]
Config = Annotated[Settings, Depends(get_settings)]
Gateway = Annotated[object, Depends(get_stripe_gateway)]


@router.get("/payment-links", operation_id="adminPaymentLinks", response_model=PaymentConfigOut)
async def list_links(
    db: Db,
    admin: Admin,
    settings: Config,
    gateway: Annotated[object, Depends(get_optional_stripe_gateway)],
) -> PaymentConfigOut:
    return PaymentConfigOut(**await payment_link_service.list_config(db, settings, gateway))


@router.put(
    "/plans/{code}/payment-links/{period}",
    operation_id="adminConfigurePaymentLink",
    response_model=PaymentLinkResult,
)
async def configure_link(
    code: str,
    period: str,
    req: PaymentLinkIn,
    db: Db,
    admin: Admin,
    settings: Config,
    gateway: Gateway,
) -> PaymentLinkResult:
    ensure_text(req)
    link = await payment_link_service.configure(
        db, gateway, admin.account.id, code, period, req.url, settings.web_pc_origin
    )
    return PaymentLinkResult(
        link=PaymentLinkOut.model_validate(link, from_attributes=True) if link else None
    )


@router.get(
    "/payment-orders", operation_id="adminPaymentOrders", response_model=list[AdminPaymentOrderOut]
)
async def list_orders(db: Db, admin: Admin, status: PaymentStatus | None = None) -> list[dict]:
    return [
        await payment_order_service.serialize(db, order, admin=True)
        for order in await payment_repo.orders(db, status=status)
    ]


@router.get(
    "/payment-subscriptions",
    operation_id="adminPaymentSubscriptions",
    response_model=list[AdminRecurringSubscriptionOut],
)
async def list_subscriptions(db: Db, admin: Admin, tenant_id: int | None = None) -> list:
    return [
        await recurring_payment_service.serialize_subscription(db, row, admin=True)
        for row in await payment_repo.recurring_records(db, tenant_id)
    ]


@router.get(
    "/payment-invoices",
    operation_id="adminPaymentInvoices",
    response_model=list[AdminStripeInvoiceOut],
)
async def list_invoices(db: Db, admin: Admin, tenant_id: int | None = None) -> list:
    return [
        AdminStripeInvoiceOut.model_validate(row, from_attributes=True)
        for row in await payment_repo.invoices(db, tenant_id)
    ]


@router.post(
    "/payment-subscriptions/{subscription_id}/recheck",
    operation_id="adminRecheckSubscription",
    response_model=AdminRecurringSubscriptionOut,
)
async def recheck_subscription(
    subscription_id: PathId, db: Db, admin: Admin, gateway: Gateway
) -> dict:
    relation = await payment_repo.recurring(db, subscription_id)
    if relation is None:
        raise AppError(404, "not_found", "error.not_found")
    await recurring_payment_service.recheck_order(db, gateway, relation.initial_order_id)
    await record(
        db,
        Actor("admin", admin.account.id).event(
            "recurring_subscription.recheck", "recurring_subscription", relation.id
        ),
    )
    await db.commit()
    relation = await payment_repo.recurring(db, subscription_id)
    return await recurring_payment_service.serialize_subscription(db, relation, admin=True)


@router.post(
    "/payment-orders/{order_id}/recheck",
    operation_id="adminRecheckPayment",
    response_model=AdminPaymentOrderOut,
)
async def recheck_order(order_id: PathId, db: Db, admin: Admin, gateway: Gateway) -> dict:
    order = await payment_webhook_service.recheck(db, gateway, admin.account.id, order_id)
    return await payment_order_service.serialize(db, order, admin=True)


@router.post(
    "/payment-orders/{order_id}/cancel",
    operation_id="adminCancelPayment",
    response_model=AdminPaymentOrderOut,
)
async def cancel_order(order_id: PathId, db: Db, admin: Admin, gateway: Gateway) -> dict:
    order = await payment_webhook_service.cancel(db, gateway, admin.account.id, order_id)
    return await payment_order_service.serialize(db, order, admin=True)


@router.post(
    "/payment-orders/{order_id}/resolve",
    operation_id="adminResolvePayment",
    response_model=AdminPaymentOrderOut,
)
async def resolve_order(order_id: PathId, req: PaymentResolveIn, db: Db, admin: Admin) -> dict:
    ensure_text(req)
    order = await payment_webhook_service.resolve(db, admin.account.id, order_id, req.note)
    return await payment_order_service.serialize(db, order, admin=True)
