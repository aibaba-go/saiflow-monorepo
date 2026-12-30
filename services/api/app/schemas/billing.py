"""Request and response models for plans, subscriptions, usage and applications
(rebuild-plans-metering)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    ValidationError,
    field_validator,
    model_validator,
)

from app.errors import AppError
from app.schemas.loose import LooseRequest
from app.schemas.payment import PaymentOption

PlanCode = Literal["kinder", "starter", "intermediate", "advance"]
Period = Literal["month", "year"]


class PlanOut(BaseModel):
    code: PlanCode
    monthly_quota: int
    member_limit: int | None  # None = unlimited
    tenant_kind: Literal["personal", "organization"]
    monthly_price: str | None  # THB as a decimal string ("599.00"); None = contact sales
    yearly_price: str | None
    payments: list[PaymentOption] = []

    @field_validator("monthly_price", "yearly_price", mode="before")
    @classmethod
    def _decimal_text(cls, v: object) -> str | None:
        return None if v is None else f"{Decimal(str(v)):.2f}"


class PlanUpdateIn(LooseRequest):
    monthly_quota: int | None = None
    member_limit: int | None = None  # JSON null = unlimited; absent = unchanged
    monthly_price: str | int | float | None = None  # null = contact sales
    yearly_price: str | int | float | None = None


class SubscriptionOut(BaseModel):
    id: int
    plan_code: PlanCode
    period: Period
    starts_at: datetime
    ends_at: datetime
    source: Literal["auto", "admin", "application", "online_payment"]
    application_id: int | None


class SubscriptionIn(LooseRequest):
    plan_code: str | None = None
    period: str | None = None
    starts_at: str | None = None  # ISO 8601; omitted = default (FR-SYS-012)
    ends_at: str | None = None


class SubscriptionExpiryIn(BaseModel):
    model_config = ConfigDict(strict=True)

    expected_ends_at: str
    expected_subscription_id: int = Field(gt=0, le=2**63 - 1)
    ends_at: str

    @model_validator(mode="wrap")
    @classmethod
    def _validate_fields(cls, value: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(value)
        except ValidationError as exc:
            fields = [str(error["loc"][0]) for error in exc.errors() if error["loc"]]
            raise AppError(400, "validation_error", "error.validation", fields) from None


class SubscriptionExpiryOut(BaseModel):
    editable: bool = True
    reason: str | None = None
    final_ends_at: datetime | None
    subscription_id: int | None


class SubscriptionExpiryChangeOut(BaseModel):
    audit_log_id: int
    old_ends_at: datetime
    new_ends_at: datetime


class AdminSubscriptionOut(SubscriptionOut):
    expiry_changes: list[SubscriptionExpiryChangeOut]


class UsagePlan(BaseModel):
    code: PlanCode
    period: Period
    starts_at: datetime
    ends_at: datetime


class UsageMonth(BaseModel):
    month: date
    quota: int
    used: int
    remaining: int


class UsageFree(BaseModel):
    remaining: int
    expires_at: datetime | None
    paused: bool


class UsageOut(BaseModel):
    plan: UsagePlan | None
    active: bool
    final_ends_at: datetime | None
    month: UsageMonth
    free: UsageFree
    payments: list[PaymentOption] = []


class ReservationOut(BaseModel):
    id: int
    reference: str
    pages: int
    from_free: int
    from_monthly: int
    month: date
    reserved_at: datetime
    released_at: datetime | None


class PlanApplicationIn(LooseRequest):
    plan_code: str | None = None
    period: str | None = None
    note: str | None = None


class PlanApplicationOut(BaseModel):
    id: int
    tenant_id: int
    applicant_user_id: int
    plan_code: PlanCode
    period: Period
    note: str | None
    status: Literal["pending", "approved", "rejected"]
    reject_reason: str | None
    subscription_id: int | None
    created_at: datetime
    decided_at: datetime | None


class ApproveIn(LooseRequest):
    starts_at: str | None = None
    ends_at: str | None = None
