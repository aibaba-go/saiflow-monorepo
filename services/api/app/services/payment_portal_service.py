from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.errors import AppError
from app.models import StripeCustomer
from app.repositories import payment_repo
from app.services import payment_link_service, payment_order_service
from app.services.audit_service import record
from app.services.organization_service import Actor
from app.services.tenant_access import TenantContext


async def create(db: AsyncSession, ctx: TenantContext, gateway, settings: Settings) -> str:
    payment_order_service.require_payment(ctx)
    relation = await payment_repo.current_recurring(db, ctx.tenant_id)
    customer = await db.get(StripeCustomer, relation.customer_id) if relation else None
    if customer is None or customer.stripe_customer_id is None:
        raise AppError(409, "payment_portal_unavailable", "payments.portal_unavailable")
    customer_id, mode = customer.stripe_customer_id, customer.livemode
    await db.commit()
    readiness = await payment_link_service.portal_readiness(gateway)
    if readiness["reason"] == "payments_unavailable":
        raise AppError(503, "payments_unavailable", "payments.unavailable")
    if not readiness["ready"] or readiness["livemode"] != mode:
        raise AppError(409, "payment_portal_unavailable", "payments.portal_unavailable")
    portal = await gateway.create_portal(
        customer_id=customer_id,
        configuration_id=readiness["configuration_id"],
        return_url=settings.web_pc_origin.rstrip("/") + "/plans?portal_return=1",
    )
    await record(
        db, Actor("user", ctx.user_id).event("payment_portal.create", "tenant", ctx.tenant_id)
    )
    await db.commit()
    return portal["url"]
