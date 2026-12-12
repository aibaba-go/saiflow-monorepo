from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.loose import LooseRequest

PaymentStatus = Literal[
    "pending",
    "confirming",
    "activated",
    "failed",
    "expired",
    "cancelled",
    "needs_attention",
    "resolved",
]


class PaymentOption(BaseModel):
    plan_code: str
    period: Literal["month", "year"]
    amount: int
    currency: str
    livemode: bool


class PaymentLinkOut(PaymentOption):
    url: str
    stripe_link_id: str
    return_url_ok: bool
    updated_at: datetime


class PaymentConfigOut(BaseModel):
    configured: bool
    secret_key_configured: bool
    webhook_secret_configured: bool
    links: list[PaymentLinkOut]


class PaymentLinkIn(LooseRequest):
    url: str | None = None


class PaymentLinkResult(BaseModel):
    link: PaymentLinkOut | None


class PaymentOrderIn(LooseRequest):
    plan_code: str | None = None
    period: str | None = None


class PaymentOrderOut(BaseModel):
    id: int
    tenant_id: int | None
    applicant_user_id: int | None
    plan_code: str | None
    period: str | None
    amount: int
    currency: str
    livemode: bool
    status: PaymentStatus
    stripe_session_id: str | None
    payment_intent_id: str | None
    subscription_id: int | None
    reason: str | None
    resolution_note: str | None
    created_at: datetime
    paid_at: datetime | None
    activated_at: datetime | None
    resolved_at: datetime | None
    cancelled_at: datetime | None = None
    payment_deadline: datetime
    can_resume: bool
    can_cancel: bool
    cancellation_source: Literal["customer", "admin"] | None
    subscription_starts_at: datetime | None
    subscription_ends_at: datetime | None


class AdminPaymentOrderOut(PaymentOrderOut):
    cancelled_by_admin_id: int | None = None
    cancelled_by_user_id: int | None = None


class PaymentCreatedOut(BaseModel):
    order: PaymentOrderOut
    payment_url: str


class PaymentResumedOut(BaseModel):
    order: PaymentOrderOut
    payment_url: str | None


class PaymentResolveIn(LooseRequest):
    note: str | None = None
