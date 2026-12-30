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
    stripe_price_id: str | None = None
    interval: Literal["month", "year"] | None = None
    interval_count: int | None = None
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
    portal_ready: bool
    portal_reason: str | None
    portal_livemode: bool | None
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
    billing_mode: Literal["one_time", "subscription"]
    recurring_subscription_id: int | None
    invoice_id: int | None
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


class RecurringSubscriptionOut(BaseModel):
    id: int
    tenant_id: int
    initial_order_id: int
    plan_code: str
    period: Literal["month", "year"]
    amount: int
    currency: str
    livemode: bool
    stripe_status: str
    needs_attention: bool
    reason: str | None
    cancel_at_period_end: bool
    cancel_at: datetime | None
    paid_through: datetime | None
    next_charge_at: datetime | None
    blocking: bool
    last_synced_at: datetime | None


class AdminRecurringSubscriptionOut(RecurringSubscriptionOut):
    stripe_subscription_id: str | None
    stripe_subscription_item_id: str | None
    stripe_customer_id: str | None
    stripe_price_id: str


class StripeInvoiceOut(BaseModel):
    id: int
    recurring_subscription_id: int | None
    billing_reason: str | None
    status: str
    amount_paid: int
    total: int
    currency: str
    livemode: bool
    period_start: datetime | None
    period_end: datetime | None
    paid_at: datetime | None
    subscription_id: int | None
    needs_attention: bool
    reason: str | None


class AdminStripeInvoiceOut(StripeInvoiceOut):
    stripe_invoice_id: str


class RecurringBillingOut(BaseModel):
    subscription: RecurringSubscriptionOut | None
    final_ends_at: datetime | None
    portal_ready: bool
    portal_reason: str | None


class PortalSessionOut(BaseModel):
    url: str


class PaymentResolveIn(LooseRequest):
    note: str | None = None
