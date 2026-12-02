import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None
S = "saiflow_v3"


def upgrade():
    op.create_table(
        "sync_targets",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("database", sa.Text(), nullable=False),
        sa.Column("schema", sa.Text(), server_default="public", nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_cipher", sa.Text(), nullable=False),
        sa.Column("ssl_mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="ENABLED", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("last_check", JSONB()),
        sa.Column(
            "created_by_admin_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.admin_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "updated_by_admin_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.admin_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("port between 1 and 65535", name="sync_targets_port"),
        sa.CheckConstraint(
            "ssl_mode in ('disable','require','verify-full')", name="sync_targets_ssl_mode"
        ),
        sa.CheckConstraint("status in ('ENABLED','DISABLED')", name="sync_targets_status"),
        schema=S,
    )
    op.create_table(
        "sync_rules",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "target_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_targets.id"), nullable=False
        ),
        sa.Column(
            "template_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.document_templates.id"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id")),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("config", JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_by_admin_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.admin_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "updated_by_admin_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.admin_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status in ('ACTIVE','PAUSED','DISABLED')", name="sync_rules_status"),
        schema=S,
    )
    op.create_table(
        "sync_rule_versions",
        sa.Column(
            "rule_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_rules.id"), primary_key=True
        ),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("config", JSONB(), nullable=False),
        sa.Column(
            "created_by_admin_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.admin_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        schema=S,
    )
    op.create_table(
        "sync_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("job_id", sa.Text(), sa.ForeignKey(f"{S}.ocr_jobs.id"), nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column(
            "target_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_targets.id"), nullable=False
        ),
        sa.Column("rule_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_rules.id"), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("action", sa.Text()),
        sa.Column("rule_version", sa.Integer()),
        sa.Column("status", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("step_rows", JSONB()),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("last_error", JSONB()),
        sa.Column("write_intents", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "trigger in ('CONFIRM','RESULT_DELETED','RETRY','BACKFILL','RECORD_DELETE')",
            name="sync_events_trigger",
        ),
        sa.CheckConstraint(
            "action in ('WRITE','REVOKE','PURGE','NONE')", name="sync_events_action"
        ),
        sa.CheckConstraint(
            "status in ('PENDING','RETRYING','SUCCEEDED','FAILED')", name="sync_events_status"
        ),
        sa.ForeignKeyConstraint(
            ["rule_id", "rule_version"],
            [f"{S}.sync_rule_versions.rule_id", f"{S}.sync_rule_versions.version"],
        ),
        schema=S,
    )
    op.create_index(
        "ix_sync_events_due",
        "sync_events",
        ["next_attempt_at"],
        schema=S,
        postgresql_where=sa.text("status IN ('PENDING','RETRYING')"),
    )
    op.create_index(
        "ix_sync_events_rule_created", "sync_events", ["rule_id", "created_at"], schema=S
    )
    op.create_index(
        "ix_sync_events_target_created", "sync_events", ["target_id", "created_at"], schema=S
    )
    op.create_index("ix_sync_events_job_rule", "sync_events", ["job_id", "rule_id"], schema=S)
    op.create_table(
        "sync_states",
        sa.Column("job_id", sa.Text(), sa.ForeignKey(f"{S}.ocr_jobs.id"), primary_key=True),
        sa.Column(
            "rule_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_rules.id"), primary_key=True
        ),
        sa.Column(
            "target_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_targets.id"), nullable=False
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("tenant_name", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("template_code", sa.Text(), nullable=False),
        sa.Column("template_version", sa.Integer(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["rule_id", "rule_version"],
            [f"{S}.sync_rule_versions.rule_id", f"{S}.sync_rule_versions.version"],
        ),
        schema=S,
    )
    op.execute(f"""DO $$ BEGIN
      IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'saiflow_v3_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON {S}.sync_targets, {S}.sync_rules,
          {S}.sync_rule_versions, {S}.sync_events, {S}.sync_states TO saiflow_v3_app;
        GRANT USAGE, SELECT ON SEQUENCE {S}.sync_targets_id_seq, {S}.sync_rules_id_seq,
          {S}.sync_events_id_seq TO saiflow_v3_app;
      END IF;
    END $$""")


def downgrade():
    for name in ("sync_states", "sync_events", "sync_rule_versions", "sync_rules", "sync_targets"):
        op.drop_table(name, schema=S)
    op.execute(f"DELETE FROM {S}.system_settings WHERE key = 'sync.runtime'")
