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
    func,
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


class StripeEvent(Base):
    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(_TS)
    error_code: Mapped[str | None] = mapped_column(Text)
