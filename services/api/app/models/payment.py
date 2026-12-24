from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

_TS = DateTime(timezone=True)


class PaymentLink(Base):
    __tablename__ = "payment_links"
    __table_args__ = (CheckConstraint("period in ('month', 'year')", name="payment_links_period"),)

    plan_code: Mapped[str] = mapped_column(Text, ForeignKey("plans.code"), primary_key=True)
    period: Mapped[str] = mapped_column(Text, primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    stripe_link_id: Mapped[str] = mapped_column(Text)
    stripe_price_id: Mapped[str | None] = mapped_column(Text)
    interval: Mapped[str | None] = mapped_column(Text)
    interval_count: Mapped[int | None] = mapped_column(BigInteger)
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    livemode: Mapped[bool] = mapped_column(Boolean)
    return_url_ok: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class PaymentOrder(Base):
    __tablename__ = "payment_orders"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending','confirming','activated','failed','expired',"
            "'cancelled','needs_attention','resolved')",
            name="payment_orders_status",
        ),
        CheckConstraint("amount >= 0", name="payment_orders_amount"),
        CheckConstraint("billing_mode in ('one_time','subscription')", name="payment_orders_mode"),
        CheckConstraint(
            "checkout_state in ('reserved','creating','ready','unknown','failed','closed')",
            name="payment_orders_checkout_state",
        ),
        Index("ix_payment_orders_tenant_created", "tenant_id", "created_at"),
        Index("ix_payment_orders_intent", "payment_intent_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    reference: Mapped[str | None] = mapped_column(Text, unique=True)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    applicant_user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    plan_code: Mapped[str | None] = mapped_column(Text, ForeignKey("plans.code"))
    period: Mapped[str | None] = mapped_column(Text)
    link_id: Mapped[str | None] = mapped_column(Text)
    link_url: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    livemode: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    billing_mode: Mapped[str] = mapped_column(Text, server_default="one_time")
    stripe_price_id: Mapped[str | None] = mapped_column(Text)
    checkout_state: Mapped[str | None] = mapped_column(Text)
    checkout_idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)
    checkout_started_at: Mapped[datetime | None] = mapped_column(_TS)
    checkout_request: Mapped[dict | None] = mapped_column(JSONB)
    checkout_expires_at: Mapped[datetime | None] = mapped_column(_TS)
    stripe_session_id: Mapped[str | None] = mapped_column(Text, unique=True)
    payment_intent_id: Mapped[str | None] = mapped_column(Text)
    subscription_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("subscriptions.id"), unique=True
    )
    reason: Mapped[str | None] = mapped_column(Text)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by_admin_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admin_accounts.id")
    )
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    paid_at: Mapped[datetime | None] = mapped_column(_TS)
    activated_at: Mapped[datetime | None] = mapped_column(_TS)
    resolved_at: Mapped[datetime | None] = mapped_column(_TS)
    cancelled_at: Mapped[datetime | None] = mapped_column(_TS)
    cancelled_by_admin_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admin_accounts.id")
    )
    cancelled_by_user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    closed_session_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")


class StripeCustomer(Base):
    __tablename__ = "stripe_customers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "livemode", name="stripe_customers_tenant_mode"),
        UniqueConstraint("livemode", "stripe_customer_id", name="stripe_customers_external"),
        CheckConstraint(
            "creation_state in ('reserved','creating','ready','unknown','failed')",
            name="stripe_customers_creation_state",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    livemode: Mapped[bool] = mapped_column(Boolean)
    stripe_customer_id: Mapped[str | None] = mapped_column(Text)
    creation_state: Mapped[str] = mapped_column(Text, server_default="reserved")
    creation_idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    creation_started_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class RecurringSubscription(Base):
    __tablename__ = "recurring_subscriptions"
    __table_args__ = (
        UniqueConstraint("livemode", "stripe_subscription_id", name="recurring_external"),
        Index(
            "ix_recurring_blocking_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text("blocking"),
        ),
        CheckConstraint("period in ('month','year')", name="recurring_period"),
        CheckConstraint("amount >= 0", name="recurring_amount"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    livemode: Mapped[bool] = mapped_column(Boolean)
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("stripe_customers.id"))
    initial_order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("payment_orders.id"), unique=True
    )
    stripe_subscription_id: Mapped[str | None] = mapped_column(Text)
    stripe_subscription_item_id: Mapped[str | None] = mapped_column(Text)
    plan_code: Mapped[str] = mapped_column(Text, ForeignKey("plans.code"))
    period: Mapped[str] = mapped_column(Text)
    stripe_price_id: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    stripe_status: Mapped[str] = mapped_column(Text, server_default="pending")
    blocking: Mapped[bool] = mapped_column(Boolean, server_default="true")
    needs_attention: Mapped[bool] = mapped_column(Boolean, server_default="false")
    reason: Mapped[str | None] = mapped_column(Text)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, server_default="false")
    cancel_at: Mapped[datetime | None] = mapped_column(_TS)
    current_period_start: Mapped[datetime | None] = mapped_column(_TS)
    current_period_end: Mapped[datetime | None] = mapped_column(_TS)
    paid_through: Mapped[datetime | None] = mapped_column(_TS)
    last_synced_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class StripeInvoice(Base):
    __tablename__ = "stripe_invoices"
    __table_args__ = (
        UniqueConstraint("livemode", "stripe_invoice_id", name="stripe_invoices_external"),
        CheckConstraint("amount_paid >= 0", name="stripe_invoices_paid_amount"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    livemode: Mapped[bool] = mapped_column(Boolean)
    stripe_invoice_id: Mapped[str] = mapped_column(Text)
    recurring_subscription_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("recurring_subscriptions.id")
    )
    billing_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    amount_paid: Mapped[int] = mapped_column(BigInteger)
    total: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    period_start: Mapped[datetime | None] = mapped_column(_TS)
    period_end: Mapped[datetime | None] = mapped_column(_TS)
    paid_at: Mapped[datetime | None] = mapped_column(_TS)
    subscription_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("subscriptions.id"), unique=True
    )
    payment_intent_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    needs_attention: Mapped[bool] = mapped_column(Boolean, server_default="false")
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class StripeEvent(Base):
    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(_TS)
    error_code: Mapped[str | None] = mapped_column(Text)
