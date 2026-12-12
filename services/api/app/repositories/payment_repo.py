from datetime import datetime, timedelta

from sqlalchemy import and_, case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.models import PaymentLink, PaymentOrder, PlanApplication, StripeEvent


async def links(db: AsyncSession) -> list[PaymentLink]:
    return list(
        (
            await db.scalars(
                select(PaymentLink).order_by(PaymentLink.plan_code, PaymentLink.period)
            )
        ).all()
    )


async def link(db: AsyncSession, code: str, period: str) -> PaymentLink | None:
    return await db.get(PaymentLink, (code, period))


async def save_link(db: AsyncSession, values: dict) -> PaymentLink:
    statement = insert(PaymentLink).values(**values)
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[PaymentLink.plan_code, PaymentLink.period], set_=values
        )
    )
    return await db.get(
        PaymentLink, (values["plan_code"], values["period"]), populate_existing=True
    )


async def pending_application(db: AsyncSession, tenant_id: int) -> bool:
    return (
        await db.scalar(
            select(PlanApplication.id)
            .where(PlanApplication.tenant_id == tenant_id, PlanApplication.status == "pending")
            .limit(1)
        )
        is not None
    )


async def pending_order(
    db: AsyncSession, tenant_id: int, code: str, period: str, now: datetime
) -> PaymentOrder | None:
    return await db.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.tenant_id == tenant_id,
            PaymentOrder.plan_code == code,
            PaymentOrder.period == period,
            PaymentOrder.status == "pending",
            PaymentOrder.created_at > now - timedelta(hours=24),
            PaymentOrder.cancelled_at.is_(None),
            PaymentOrder.paid_at.is_(None),
            PaymentOrder.subscription_id.is_(None),
            PaymentOrder.activated_at.is_(None),
        )
        .order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc())
        .limit(1)
    )


async def orders(
    db: AsyncSession, tenant_id: int | None = None, status: str | None = None
) -> list[PaymentOrder]:
    query = select(PaymentOrder).order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc())
    if tenant_id is not None:
        query = query.where(PaymentOrder.tenant_id == tenant_id)
    if status is not None:
        displayed_status = case(
            (
                and_(
                    PaymentOrder.status == "pending",
                    PaymentOrder.created_at <= utcnow() - timedelta(hours=24),
                ),
                "expired",
            ),
            else_=PaymentOrder.status,
        )
        query = query.where(displayed_status == status)
    return list((await db.scalars(query)).all())


async def order_by_reference(
    db: AsyncSession, reference: str | None, *, lock: bool = False
) -> PaymentOrder | None:
    if not reference:
        return None
    query = select(PaymentOrder).where(PaymentOrder.reference == reference)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.scalars(query)).one_or_none()


async def order_by_session(
    db: AsyncSession, session_id: str, *, lock: bool = False
) -> PaymentOrder | None:
    query = select(PaymentOrder).where(PaymentOrder.stripe_session_id == session_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.scalars(query)).one_or_none()


async def order(db: AsyncSession, order_id: int, *, lock: bool = False) -> PaymentOrder | None:
    return await db.get(PaymentOrder, order_id, with_for_update=lock, populate_existing=lock)


async def by_intent(db: AsyncSession, intent_id: str) -> list[PaymentOrder]:
    return list(
        (
            await db.scalars(
                select(PaymentOrder)
                .where(PaymentOrder.payment_intent_id == intent_id)
                .order_by(PaymentOrder.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
    )


async def receive_event(db: AsyncSession, values: dict) -> None:
    await db.execute(
        insert(StripeEvent).values(**values).on_conflict_do_nothing(index_elements=[StripeEvent.id])
    )


async def event(db: AsyncSession, event_id: str) -> StripeEvent:
    return await db.get(StripeEvent, event_id, with_for_update=True, populate_existing=True)
