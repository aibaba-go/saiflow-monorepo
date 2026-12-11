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
    LargeBinary,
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
        CheckConstraint("retry_limit between 0 and 100", name="integration_apps_retry_limit"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    appid: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(1000), server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    rate_per_minute: Mapped[int] = mapped_column(Integer, server_default="60")
    max_concurrency: Mapped[int] = mapped_column(Integer, server_default="2")
    retry_limit: Mapped[int] = mapped_column(Integer, server_default="3")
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
    operation: Mapped[str] = mapped_column(String(16), server_default="query")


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


class IntegrationConsumption(Base):
    __tablename__ = "integration_consumptions"
    __table_args__ = (
        UniqueConstraint(
            "app_id",
            "tenant_id",
            "rule_code",
            "document_id",
            "version",
            name="integration_consumptions_version",
        ),
        CheckConstraint(
            "status in ('PENDING','RETRY_PENDING','SUCCEEDED','EXHAUSTED','DELETED')",
            name="integration_consumptions_status",
        ),
        CheckConstraint(
            "retry_limit between 0 and 100 AND retry_count between 0 and retry_limit",
            name="integration_consumptions_retries",
        ),
        CheckConstraint("revision >= 1", name="integration_consumptions_revision"),
        CheckConstraint(
            "note_code in ('NONE','MANUAL_CHECK_REQUIRED','MANUAL_CHECK_COMPLETED')",
            name="integration_consumptions_note",
        ),
        CheckConstraint(
            "error_code in ('CLIENT_PROCESSING_FAILED','EXTERNAL_DEPENDENCY_FAILED',"
            "'INVALID_CLIENT_RESULT')",
            name="integration_consumptions_error",
        ),
        Index(
            "ix_integration_consumptions_scope_status_updated",
            "app_id",
            "tenant_id",
            "rule_code",
            "status",
            "updated_at",
            "id",
        ),
        Index(
            "ix_integration_consumptions_document",
            "app_id",
            "tenant_id",
            "rule_code",
            "document_id",
            "version",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    app_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("integration_apps.id"))
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    rule_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sync_rules.id", ondelete="SET NULL")
    )
    rule_code: Mapped[str] = mapped_column(String(16))
    document_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    identity_cipher: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), server_default="PENDING")
    retry_count: Mapped[int] = mapped_column(Integer, server_default="0")
    retry_limit: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    error_code: Mapped[str | None] = mapped_column(String(40))
    note_code: Mapped[str] = mapped_column(String(32), server_default="NONE")
    first_issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IntegrationConsumptionAttempt(Base):
    __tablename__ = "integration_consumption_attempts"
    __table_args__ = (
        UniqueConstraint("record_id", "number", name="integration_consumption_attempts_number"),
        CheckConstraint("number between 0 and 100", name="integration_consumption_attempts_range"),
        CheckConstraint(
            "outcome in ('SUCCESS','FAILURE')", name="integration_consumption_attempts_outcome"
        ),
        CheckConstraint(
            "(outcome IS NULL AND reported_at IS NULL AND error_code IS NULL) OR "
            "(outcome IS NOT NULL AND reported_at IS NOT NULL)",
            name="integration_consumption_attempts_reported",
        ),
        CheckConstraint(
            "error_code in ('CLIENT_PROCESSING_FAILED','EXTERNAL_DEPENDENCY_FAILED',"
            "'INVALID_CLIENT_RESULT')",
            name="integration_consumption_attempts_error",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    record_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("integration_consumptions.id")
    )
    number: Mapped[int] = mapped_column(Integer)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    outcome: Mapped[str | None] = mapped_column(String(8))
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(40))


class IntegrationConsumptionChange(Base):
    __tablename__ = "integration_consumption_changes"
    __table_args__ = (
        CheckConstraint(
            "actor_type in ('application','admin','system')",
            name="integration_consumption_changes_actor",
        ),
        CheckConstraint(
            "action in ('ISSUED','RESULT_SUCCESS','RESULT_FAILURE','ADMIN_UPDATE',"
            "'ADMIN_FAIL','DELETED')",
            name="integration_consumption_changes_action",
        ),
        Index("ix_integration_consumption_changes_record", "record_id", "occurred_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    record_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("integration_consumptions.id")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor_type: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(24))
    before_status: Mapped[str | None] = mapped_column(String(16))
    after_status: Mapped[str] = mapped_column(String(16))
    before_retry_count: Mapped[int | None] = mapped_column(Integer)
    after_retry_count: Mapped[int] = mapped_column(Integer)
    before_note_code: Mapped[str | None] = mapped_column(String(32))
    after_note_code: Mapped[str] = mapped_column(String(32))
    record_revision: Mapped[int] = mapped_column(Integer)
    attempt_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("integration_consumption_attempts.id")
    )
    error_code: Mapped[str | None] = mapped_column(String(40))
    prev_hash: Mapped[bytes] = mapped_column(LargeBinary)
    hash: Mapped[bytes] = mapped_column(LargeBinary)
