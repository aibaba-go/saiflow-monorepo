from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class SyncTarget(Base):
    __tablename__ = "sync_targets"
    __table_args__ = (
        CheckConstraint("port between 1 and 65535", name="sync_targets_port"),
        CheckConstraint(
            "ssl_mode in ('disable','require','verify-full')", name="sync_targets_ssl_mode"
        ),
        CheckConstraint("status in ('ENABLED','DISABLED')", name="sync_targets_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    description: Mapped[str] = mapped_column(Text, server_default="")
    host: Mapped[str] = mapped_column(Text)
    port: Mapped[int] = mapped_column(Integer)
    database: Mapped[str] = mapped_column(Text)
    schema: Mapped[str] = mapped_column(Text, server_default="public")
    username: Mapped[str] = mapped_column(Text)
    password_cipher: Mapped[str] = mapped_column(Text)
    reader_username: Mapped[str | None] = mapped_column(String(63))
    reader_password_cipher: Mapped[str | None] = mapped_column(Text)
    ssl_mode: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="ENABLED")
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    last_check: Mapped[dict | None] = mapped_column(JSONB)
    created_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    updated_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SyncRule(Base):
    __tablename__ = "sync_rules"
    __table_args__ = (
        CheckConstraint(
            "status in ('ACTIVE','PAUSED','DISABLED','DELETING')", name="sync_rules_status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    description: Mapped[str] = mapped_column(Text, server_default="")
    target_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_targets.id"))
    template_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("document_templates.id"))
    tenant_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    status: Mapped[str] = mapped_column(Text, server_default="ACTIVE")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    config: Mapped[dict] = mapped_column(JSONB)
    api_published: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    rule_code: Mapped[str | None] = mapped_column(
        String(16),
        ForeignKey("sync_rule_codes.code", name="sync_rules_rule_code_fkey", use_alter=True),
        unique=True,
    )
    query_config: Mapped[dict | None] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    created_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    updated_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SyncRuleVersion(Base):
    __tablename__ = "sync_rule_versions"

    rule_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_rules.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    config: Mapped[dict] = mapped_column(JSONB)
    created_by_admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admin_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SyncEvent(Base):
    __tablename__ = "sync_events"
    __table_args__ = (
        CheckConstraint(
            "trigger in ('CONFIRM','RESULT_DELETED','RETRY','BACKFILL','RECORD_DELETE')",
            name="sync_events_trigger",
        ),
        CheckConstraint("action in ('WRITE','REVOKE','PURGE','NONE')", name="sync_events_action"),
        CheckConstraint(
            "status in ('PENDING','RETRYING','SUCCEEDED','FAILED')", name="sync_events_status"
        ),
        ForeignKeyConstraint(
            ["rule_id", "rule_version"],
            ["sync_rule_versions.rule_id", "sync_rule_versions.version"],
        ),
        Index(
            "ix_sync_events_due",
            "next_attempt_at",
            postgresql_where=text("status IN ('PENDING','RETRYING')"),
        ),
        Index("ix_sync_events_rule_created", "rule_id", "created_at"),
        Index("ix_sync_events_target_created", "target_id", "created_at"),
        Index("ix_sync_events_job_rule", "job_id", "rule_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job_id: Mapped[str] = mapped_column(Text, ForeignKey("ocr_jobs.id"))
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    target_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_targets.id"))
    rule_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_rules.id"))
    trigger: Mapped[str] = mapped_column(Text)
    action: Mapped[str | None] = mapped_column(Text)
    rule_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    step_rows: Mapped[dict | None] = mapped_column(JSONB)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[dict | None] = mapped_column(JSONB)
    write_intents: Mapped[list[dict]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyncState(Base):
    __tablename__ = "sync_states"
    __table_args__ = (
        ForeignKeyConstraint(
            ["rule_id", "rule_version"],
            ["sync_rule_versions.rule_id", "sync_rule_versions.version"],
        ),
    )

    job_id: Mapped[str] = mapped_column(Text, ForeignKey("ocr_jobs.id"), primary_key=True)
    rule_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_rules.id"), primary_key=True)
    target_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_targets.id"))
    rule_version: Mapped[int] = mapped_column(Integer)
    tenant_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tenants.id"))
    tenant_name: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text)
    template_code: Mapped[str] = mapped_column(Text)
    template_version: Mapped[int] = mapped_column(Integer)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
