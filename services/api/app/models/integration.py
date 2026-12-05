from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class SyncRuleCode(Base):
    __tablename__ = "sync_rule_codes"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    rule_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sync_rules.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IntegrationApp(Base):
    __tablename__ = "integration_apps"
    __table_args__ = (
        CheckConstraint("rate_per_minute between 1 and 100000", name="integration_apps_rate"),
        CheckConstraint("max_concurrency between 1 and 100", name="integration_apps_concurrency"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    appid: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(1000), server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    rate_per_minute: Mapped[int] = mapped_column(Integer, server_default="60")
    max_concurrency: Mapped[int] = mapped_column(Integer, server_default="2")
    secret_cipher: Mapped[str] = mapped_column(Text)
    secret_version: Mapped[int] = mapped_column(Integer, server_default="1")
    previous_secret_cipher: Mapped[str | None] = mapped_column(Text)
    previous_secret_version: Mapped[int | None] = mapped_column(Integer)
    previous_secret_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    created_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    updated_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IntegrationAppGrant(Base):
    __tablename__ = "integration_app_grants"
    __table_args__ = (
        UniqueConstraint("app_id", "tenant_id", "rule_id", name="integration_app_grants_pair"),
        Index("ix_integration_app_grants_rule_tenant", "rule_id", "tenant_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("integration_apps.id", ondelete="CASCADE")
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    rule_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sync_rules.id", ondelete="CASCADE")
    )


class IntegrationQueryLog(Base):
    __tablename__ = "integration_query_logs"
    __table_args__ = (
        Index("ix_integration_query_logs_created", "created_at"),
        Index("ix_integration_query_logs_app_created", "app_id", "created_at"),
        Index("ix_integration_query_logs_rule_created", "rule_code", "created_at"),
        Index("ix_integration_query_logs_request", "request_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    replica: Mapped[str] = mapped_column(String(40))
    app_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("integration_apps.id", ondelete="SET NULL")
    )
    tenant_id: Mapped[int | None] = mapped_column(BigInteger)
    rule_code: Mapped[str | None] = mapped_column(String(16))
    time_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    page: Mapped[int | None] = mapped_column(Integer)
    page_size: Mapped[int | None] = mapped_column(Integer)
    item_count: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    status_code: Mapped[int] = mapped_column(SmallInteger)
    error_code: Mapped[str | None] = mapped_column(String(40))


class IntegrationRateWindow(Base):
    __tablename__ = "integration_rate_windows"

    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("integration_apps.id", ondelete="CASCADE"), primary_key=True
    )
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)


class IntegrationLease(Base):
    __tablename__ = "integration_leases"
    __table_args__ = (Index("ix_integration_leases_app_expires", "app_id", "expires_at"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("integration_apps.id", ondelete="CASCADE")
    )
    replica: Mapped[str] = mapped_column(String(40))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IntegrationNode(Base):
    __tablename__ = "integration_nodes"

    replica: Mapped[str] = mapped_column(String(40), primary_key=True)
    version: Mapped[str] = mapped_column(String(100))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    db_ok: Mapped[bool] = mapped_column(Boolean)
    targets: Mapped[dict] = mapped_column(JSONB)
