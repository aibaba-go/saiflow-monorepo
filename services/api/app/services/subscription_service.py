"""Subscriptions (FR-SYS-012): one current subscription per tenant, every change kept as
a period row (A1). Personal and guest tenants start with a Kinder month; organizations
start with none and are set by the admin or by an approved plan application."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_time import PERIOD_MONTHS, add_months
from app.clock import utcnow
from app.errors import AppError
from app.locks import xact_lock
from app.models import Plan, Subscription, SubscriptionExpiryChange, Tenant
from app.services import plan_service
from app.services.audit_service import AuditEvent, record
from app.services.organization_service import Actor, fields_error

TENANT_LOCK = 4207004
KINDER = "kinder"


def tenant_plan_kind(tenant_kind: str) -> str:
    """Which plans a tenant may hold: guests count as personal."""
    return "organization" if tenant_kind == "organization" else "personal"


def is_active(sub: Subscription | None, now: datetime) -> bool:
    return sub is not None and sub.starts_at <= now < sub.ends_at


def active_period(periods: Sequence[Subscription], now: datetime) -> Subscription | None:
    return max(
        (sub for sub in periods if is_active(sub, now)),
        key=lambda sub: (sub.starts_at, sub.id),
        default=None,
    )


@dataclass(frozen=True)
class SubscriptionCoverage:
    last: Subscription
    other_ends_at: datetime | None


def final_coverage(periods: Sequence[Subscription], now: datetime) -> SubscriptionCoverage | None:
    end = now
    covered = []
    for sub in sorted(periods, key=lambda sub: sub.starts_at):
        if sub.starts_at > end:
            break
        if sub.ends_at > now:
            covered.append(sub)
            end = max(end, sub.ends_at)
    if not covered:
        return None
    last = max(covered, key=lambda sub: (sub.ends_at, sub.starts_at, sub.id))
    other_end = max((sub.ends_at for sub in covered if sub is not last), default=None)
    return SubscriptionCoverage(last, other_end)


async def current(db: AsyncSession, tenant_id: int, now: datetime) -> Subscription | None:
    """The active subscription, or else the most recent one."""
    rows = await history(db, tenant_id)
    return active_period(rows, now) or (rows[-1] if rows else None)


async def history(db: AsyncSession, tenant_id: int) -> list[Subscription]:
    return list(
        (
            await db.execute(
                select(Subscription)
                .where(Subscription.tenant_id == tenant_id)
                .order_by(Subscription.starts_at, Subscription.id)
            )
        ).scalars()
    )


async def start_default(db: AsyncSession, tenant_id: int, now: datetime) -> Subscription:
    """A Kinder month for a new personal or guest tenant; rides the caller's transaction."""
    sub = Subscription(
        tenant_id=tenant_id,
        plan_code=KINDER,
        period="month",
        starts_at=now,
        ends_at=add_months(now, 1),
        source="auto",
    )
    db.add(sub)
    await db.flush()
    await record(
        db, AuditEvent("system", None, "subscription.auto", "tenant", str(tenant_id), "success")
    )
    return sub


async def check_plan_rules(
    db: AsyncSession, tenant_id: int, plan_code: str | None, now: datetime
) -> tuple[Tenant, Plan, Subscription | None]:
    """The tenant, the plan and the current subscription, if this plan is allowed now."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise AppError(404, "not_found", "error.not_found")
    plan = await db.get(Plan, plan_code) if plan_code else None
    if plan is None or plan.tenant_kind != tenant_plan_kind(tenant.kind):
        raise fields_error(["plan_code"])
    sub = await current(db, tenant_id, now)
    if is_active(sub, now):
        held = await plan_service.get_plan(db, sub.plan_code)  # type: ignore[union-attr]
        if plan.sort_order < held.sort_order:  # no downgrade while active
            raise fields_error(["plan_code"])
    return tenant, plan, sub


MAX_YEAR = 9998


def parse_time(raw: str | None, field: str) -> datetime | None:
    return parse_required_time(raw, field) if raw is not None else None


def parse_required_time(raw: str, field: str) -> datetime:
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise fields_error([field]) from None
    if value.tzinfo is None or value.year > MAX_YEAR:  # M3: no 500 near year 9999
        raise fields_error([field])
    return value


async def get_final_coverage(db: AsyncSession, tenant_id: int) -> SubscriptionCoverage | None:
    now = utcnow()
    return final_coverage(await history(db, tenant_id), now)


async def stripe_managed(db: AsyncSession, subscription_id: int) -> bool:
    from app.models import StripeInvoice

    return (
        await db.scalar(
            select(StripeInvoice.id).where(StripeInvoice.subscription_id == subscription_id)
        )
        is not None
    )


async def set_final_expiry(
    db: AsyncSession,
    *,
    tenant_id: int,
    expected_ends_at: datetime,
    expected_subscription_id: int,
    ends_at: datetime,
    admin_id: int,
) -> Subscription:
    await xact_lock(db, TENANT_LOCK, tenant_id)
    # Take the parent row lock before writing audit, so tenant deletion cannot invert this order.
    tenant = await db.scalar(
        select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(read=True, key_share=True)
    )
    if tenant is None:
        raise AppError(404, "not_found", "error.not_found")
    now = utcnow()
    periods = await history(db, tenant_id)
    coverage = final_coverage(periods, now)
    if coverage is None:
        raise AppError(409, "subscription_inactive", "billing.subscription_inactive")
    sub = coverage.last
    old_end = sub.ends_at
    if await stripe_managed(db, sub.id):
        raise AppError(409, "stripe_period_managed", "billing.stripe_period_managed")
    if sub.id != expected_subscription_id or old_end != expected_ends_at:
        raise AppError(409, "expiry_changed", "billing.expiry_changed")
    if ends_at == old_end:
        return sub
    if ends_at <= max(now, sub.starts_at) or (
        coverage.other_ends_at is not None and ends_at < coverage.other_ends_at
    ):
        raise fields_error(["ends_at"])

    candidate = Subscription(id=sub.id, starts_at=sub.starts_at, ends_at=ends_at)
    preview = final_coverage([candidate if row is sub else row for row in periods], now)
    if preview is None or preview.last.ends_at != ends_at:
        raise fields_error(["ends_at"])

    sub.ends_at = ends_at
    entry = await record(
        db, Actor("admin", admin_id).event("subscription.expiry_set", "subscription", sub.id)
    )
    db.add(
        SubscriptionExpiryChange(
            audit_log_id=entry.id,
            tenant_id=tenant_id,
            subscription_id=sub.id,
            old_ends_at=old_end,
            new_ends_at=ends_at,
        )
    )
    return sub if preview.last is candidate else preview.last


async def set_subscription(
    db: AsyncSession,
    *,
    tenant_id: int,
    plan_code: str | None,
    period: str | None,
    starts_at: datetime | None,
    ends_at: datetime | None,
    source: str,
    admin_id: int | None,
    application_id: int | None = None,
) -> Subscription:
    """Add a subscription period (FR-SYS-012, A5 defaults). Does not commit."""
    if period not in PERIOD_MONTHS:
        bad = ["period"] if plan_code else ["plan_code", "period"]
        raise fields_error(bad)
    await xact_lock(db, TENANT_LOCK, tenant_id)
    now = utcnow()
    _, plan, sub = await check_plan_rules(db, tenant_id, plan_code, now)
    if starts_at is None:
        same_and_active = is_active(sub, now) and sub.plan_code == plan.code  # type: ignore[union-attr]
        if same_and_active:  # chain after the last period of this plan, queued ones included
            starts_at = (
                await db.execute(
                    select(func.max(Subscription.ends_at)).where(
                        Subscription.tenant_id == tenant_id,
                        Subscription.plan_code == plan.code,
                        Subscription.ends_at > now,
                    )
                )
            ).scalar_one()
        else:
            starts_at = now
    if ends_at is None:
        try:
            ends_at = add_months(starts_at, PERIOD_MONTHS[period])
        except (ValueError, OverflowError):
            raise fields_error(["starts_at"]) from None
    if ends_at <= starts_at:
        raise fields_error(["ends_at"])
    new = Subscription(
        tenant_id=tenant_id,
        plan_code=plan.code,
        period=period,
        starts_at=starts_at,
        ends_at=ends_at,
        source=source,
        application_id=application_id,
        set_by_admin_id=admin_id,
    )
    db.add(new)
    await db.flush()
    event = (
        AuditEvent("system", None, "subscription.set", "tenant", str(tenant_id), "success")
        if source == "online_payment"
        else Actor("admin", admin_id).event("subscription.set", "tenant", tenant_id)
    )
    await record(db, event)
    return new
