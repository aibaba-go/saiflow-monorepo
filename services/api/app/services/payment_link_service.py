from urllib.parse import parse_qs, urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_time import PERIOD_MONTHS
from app.clock import utcnow
from app.config import Settings
from app.errors import AppError
from app.models import PaymentLink, Plan
from app.permissions import Permission
from app.repositories import payment_repo
from app.services import plan_service, subscription_service
from app.services.audit_service import record
from app.services.organization_service import Actor, fields_error
from app.services.tenant_access import TenantContext


def configured(settings: Settings) -> bool:
    return bool(settings.stripe_secret_key and settings.stripe_webhook_secret)


def validate_link(found: dict, plan: Plan, period: str) -> dict:
    if not found.get("active"):
        raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])
    items = found.get("line_items", {})
    rows = items.get("data", [])
    if items.get("has_more") or len(rows) != 1:
        raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])
    item = rows[0]
    price = item["price"]
    if price.get("type") != "one_time":
        raise AppError(400, "payment_link_not_one_time", "payments.not_one_time", ["url"])
    amount = price.get("unit_amount")
    adjustable_quantity = item.get("adjustable_quantity")
    if (
        item.get("quantity") != 1
        or (adjustable_quantity is not None and adjustable_quantity.get("enabled"))
        or not isinstance(amount, int)
        or amount < 0
    ):
        raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])
    currency = price["currency"].lower()
    live = found["livemode"]
    listed_price = plan_service.price_for_period(plan, period)
    if live and (currency != "thb" or listed_price is None or amount != listed_price * 100):
        raise AppError(400, "payment_link_amount_mismatch", "payments.amount_mismatch", ["url"])
    return {
        "stripe_link_id": found["id"],
        "url": found["url"],
        "amount": amount,
        "currency": currency,
        "livemode": live,
    }


def return_url_ok(found: dict, origin: str | None) -> bool:
    completion = found.get("after_completion", {})
    if not origin or completion.get("type") != "redirect":
        return False
    url = urlsplit(completion.get("redirect", {}).get("url", ""))
    expected = urlsplit(origin)
    return (url.scheme, url.netloc, url.path) == (
        expected.scheme,
        expected.netloc,
        "/billing/return",
    ) and parse_qs(url.query).get("session_id") == ["{CHECKOUT_SESSION_ID}"]


async def configure(
    db: AsyncSession,
    gateway,
    admin_id: int,
    code: str,
    period: str,
    url: str | None,
    web_pc_origin: str | None,
) -> PaymentLink | None:
    if period not in PERIOD_MONTHS:
        raise fields_error(["period"])
    plan = await plan_service.get_plan(db, code, lock=True)
    clean = (url or "").strip()
    if clean:
        found = await gateway.find_link(clean)
        values = validate_link(found, plan, period)
        saved = await payment_repo.save_link(
            db,
            {
                **values,
                "plan_code": code,
                "period": period,
                "return_url_ok": return_url_ok(found, web_pc_origin),
                "updated_at": utcnow(),
            },
        )
    else:
        saved = await payment_repo.link(db, code, period)
        if saved:
            await db.delete(saved)
        saved = None
    await record(
        db, Actor("admin", admin_id).event("payment_link.configure", "plan", code + ":" + period)
    )
    await db.commit()
    return saved


def may_pay(ctx: TenantContext) -> bool:
    return ctx.kind != "guest" and (
        ctx.kind == "personal" or ctx.is_owner or ctx.has(Permission.PLAN_APPLY)
    )


async def availability(db: AsyncSession, ctx: TenantContext, configured: bool) -> list[dict]:
    if (
        not configured
        or not may_pay(ctx)
        or await payment_repo.pending_application(db, ctx.tenant_id)
    ):
        return []
    now = utcnow()
    sub = await subscription_service.current(db, ctx.tenant_id, now)
    options = []
    for link in await payment_repo.links(db):
        plan = await db.get(Plan, link.plan_code)
        if plan.tenant_kind != subscription_service.tenant_plan_kind(ctx.kind):
            continue
        if subscription_service.is_active(sub, now) and sub.plan_code != plan.code:
            continue
        price = plan_service.price_for_period(plan, link.period)
        if price is None or (
            link.livemode and (link.currency != "thb" or link.amount != price * 100)
        ):
            continue
        options.append(
            {
                "plan_code": link.plan_code,
                "period": link.period,
                "amount": link.amount,
                "currency": link.currency,
                "livemode": link.livemode,
            }
        )
    return options


async def list_config(db: AsyncSession, settings: Settings) -> dict:
    return {
        "configured": configured(settings),
        "secret_key_configured": bool(settings.stripe_secret_key),
        "webhook_secret_configured": bool(settings.stripe_webhook_secret),
        "links": [
            dict(
                (column.name, getattr(link, column.name))
                for column in PaymentLink.__table__.columns
            )
            for link in await payment_repo.links(db)
        ],
    }
