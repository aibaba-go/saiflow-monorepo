"""Platform admin endpoints for plans, subscriptions, reservations, plan applications and
free-quota settings (rebuild-plans-metering); admin session only."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import AdminContext, PathId, get_admin, get_db, require_csrf_header
from app.errors import AppError
from app.models import Subscription, SubscriptionExpiryChange, Tenant
from app.schemas.billing import (
    AdminSubscriptionOut,
    ApproveIn,
    PlanApplicationOut,
    PlanOut,
    PlanUpdateIn,
    ReservationOut,
    SubscriptionExpiryChangeOut,
    SubscriptionExpiryIn,
    SubscriptionExpiryOut,
    SubscriptionIn,
    SubscriptionOut,
)
from app.schemas.loose import ensure_text
from app.schemas.organization import IntSettingIn, IntSettingOut, RejectIn
from app.services import (
    free_quota_service,
    metering_service,
    plan_application_service,
    plan_service,
    settings_service,
    subscription_service,
)
from app.services.organization_service import fields_error

router = APIRouter(
    prefix="/api/v1/admin", tags=["admin"], dependencies=[Depends(require_csrf_header)]
)

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[AdminContext, Depends(get_admin)]


@router.get("/plans", operation_id="adminListPlans", response_model=list[PlanOut])
async def list_plans(db: Db, admin: Admin) -> list[PlanOut]:
    return [
        PlanOut.model_validate(p, from_attributes=True) for p in await plan_service.list_plans(db)
    ]


@router.patch("/plans/{code}", operation_id="adminUpdatePlan", response_model=PlanOut)
async def update_plan(code: str, req: PlanUpdateIn, db: Db, admin: Admin) -> PlanOut:
    ensure_text(req)
    changes = {k: getattr(req, k) for k in req.model_fields_set if k != "invalid_fields"}
    plan = await plan_service.update_plan(db, admin.account.id, code, changes)
    return PlanOut.model_validate(plan, from_attributes=True)


async def _existing_tenant(db: AsyncSession, tenant_id: int) -> None:
    if await db.get(Tenant, tenant_id) is None:  # M5: unknown tenant is 404, not []
        raise AppError(404, "not_found", "error.not_found")


@router.get(
    "/tenants/{tenant_id}/subscriptions",
    operation_id="adminListSubscriptions",
    response_model=list[AdminSubscriptionOut],
)
async def list_subscriptions(tenant_id: PathId, db: Db, admin: Admin) -> list[AdminSubscriptionOut]:
    await _existing_tenant(db, tenant_id)
    rows = await db.execute(
        select(Subscription, SubscriptionExpiryChange)
        .outerjoin(
            SubscriptionExpiryChange,
            and_(
                SubscriptionExpiryChange.subscription_id == Subscription.id,
                SubscriptionExpiryChange.tenant_id == Subscription.tenant_id,
            ),
        )
        .where(Subscription.tenant_id == tenant_id)
        .order_by(Subscription.starts_at, Subscription.id, SubscriptionExpiryChange.audit_log_id)
    )
    results: dict[int, AdminSubscriptionOut] = {}
    for sub, detail in rows:
        if sub.id not in results:
            base = SubscriptionOut.model_validate(sub, from_attributes=True)
            results[sub.id] = AdminSubscriptionOut(**base.model_dump(), expiry_changes=[])
        if detail is not None:
            results[sub.id].expiry_changes.append(
                SubscriptionExpiryChangeOut.model_validate(detail, from_attributes=True)
            )
    return list(results.values())


@router.get("/tenants/{tenant_id}/subscription/expiry", operation_id="adminGetSubscriptionExpiry")
async def get_subscription_expiry(tenant_id: PathId, db: Db, admin: Admin) -> SubscriptionExpiryOut:
    await _existing_tenant(db, tenant_id)
    coverage = await subscription_service.get_final_coverage(db, tenant_id)
    if coverage is None:
        return SubscriptionExpiryOut(final_ends_at=None, subscription_id=None)
    return SubscriptionExpiryOut(
        final_ends_at=coverage.last.ends_at,
        subscription_id=coverage.last.id,
        editable=not await subscription_service.stripe_managed(db, coverage.last.id),
        reason="stripe_period_managed"
        if await subscription_service.stripe_managed(db, coverage.last.id)
        else None,
    )


@router.put("/tenants/{tenant_id}/subscription/expiry", operation_id="adminSetSubscriptionExpiry")
async def set_subscription_expiry(
    tenant_id: PathId, req: SubscriptionExpiryIn, db: Db, admin: Admin
) -> SubscriptionExpiryOut:
    sub = await subscription_service.set_final_expiry(
        db,
        tenant_id=tenant_id,
        expected_ends_at=subscription_service.parse_required_time(
            req.expected_ends_at, "expected_ends_at"
        ),
        expected_subscription_id=req.expected_subscription_id,
        ends_at=subscription_service.parse_required_time(req.ends_at, "ends_at"),
        admin_id=admin.account.id,
    )
    await db.commit()
    return SubscriptionExpiryOut(final_ends_at=sub.ends_at, subscription_id=sub.id)


@router.put(
    "/tenants/{tenant_id}/subscription",
    operation_id="adminSetSubscription",
    response_model=SubscriptionOut,
)
async def set_subscription(
    tenant_id: PathId, req: SubscriptionIn, db: Db, admin: Admin
) -> SubscriptionOut:
    ensure_text(req)
    sub = await subscription_service.set_subscription(
        db,
        tenant_id=tenant_id,
        plan_code=req.plan_code,
        period=req.period,
        starts_at=subscription_service.parse_time(req.starts_at, "starts_at"),
        ends_at=subscription_service.parse_time(req.ends_at, "ends_at"),
        source="admin",
        admin_id=admin.account.id,
    )
    await db.commit()
    await db.refresh(sub)
    return SubscriptionOut.model_validate(sub, from_attributes=True)


@router.get(
    "/tenants/{tenant_id}/reservations",
    operation_id="adminListReservations",
    response_model=list[ReservationOut],
)
async def list_reservations(tenant_id: PathId, db: Db, admin: Admin) -> list[ReservationOut]:
    await _existing_tenant(db, tenant_id)
    found = await metering_service.reservations(db, tenant_id)
    return [ReservationOut.model_validate(r, from_attributes=True) for r in found]


def _free_quota_setting(path: str, key: str, name: str) -> None:
    @router.get(f"/settings/{path}", operation_id=f"adminGet{name}", response_model=IntSettingOut)
    async def get_setting(db: Db, admin: Admin) -> IntSettingOut:
        return IntSettingOut(value=await settings_service.get_int(db, key, 100))

    @router.put(f"/settings/{path}", operation_id=f"adminSet{name}", response_model=IntSettingOut)
    async def set_setting(req: IntSettingIn, db: Db, admin: Admin) -> IntSettingOut:
        ensure_text(req)
        if req.value is None:
            raise fields_error(["value"])
        await settings_service.set_int(db, key, req.value, admin.account.id)
        return IntSettingOut(value=req.value)


_free_quota_setting(
    "free-quota-personal", free_quota_service.FREE_QUOTA_PERSONAL, "FreeQuotaPersonal"
)
_free_quota_setting(
    "free-quota-organization", free_quota_service.FREE_QUOTA_ORGANIZATION, "FreeQuotaOrganization"
)


@router.get(
    "/plan-applications",
    operation_id="adminListPlanApplications",
    response_model=list[PlanApplicationOut],
)
async def list_plan_applications(
    db: Db, admin: Admin, status: Literal["pending", "approved", "rejected"] | None = None
) -> list[PlanApplicationOut]:
    found = await plan_application_service.list_all(db, status)
    return [PlanApplicationOut.model_validate(a, from_attributes=True) for a in found]


@router.post(
    "/plan-applications/{application_id}/approve",
    operation_id="adminApprovePlanApplication",
    response_model=SubscriptionOut,
)
async def approve_plan_application(
    application_id: PathId, db: Db, admin: Admin, req: ApproveIn | None = None
) -> SubscriptionOut:
    req = req or ApproveIn()
    ensure_text(req)
    sub = await plan_application_service.approve(
        db,
        admin.account.id,
        application_id,
        subscription_service.parse_time(req.starts_at, "starts_at"),
        subscription_service.parse_time(req.ends_at, "ends_at"),
    )
    return SubscriptionOut.model_validate(sub, from_attributes=True)


@router.post(
    "/plan-applications/{application_id}/reject",
    operation_id="adminRejectPlanApplication",
    response_model=PlanApplicationOut,
)
async def reject_plan_application(
    application_id: PathId, db: Db, admin: Admin, req: RejectIn | None = None
) -> PlanApplicationOut:
    req = req or RejectIn()
    ensure_text(req)
    await plan_application_service.reject(db, admin.account.id, application_id, req.reason)
    found = await plan_application_service.list_all(db, None)
    return PlanApplicationOut.model_validate(
        next(a for a in found if a.id == application_id), from_attributes=True
    )
