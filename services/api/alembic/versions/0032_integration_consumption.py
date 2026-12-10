import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None
S = "saiflow_v3"


def upgrade():
    op.add_column(
        "integration_apps",
        sa.Column("retry_limit", sa.Integer(), server_default="3", nullable=False),
        schema=S,
    )
    op.create_check_constraint(
        "integration_apps_retry_limit",
        "integration_apps",
        "retry_limit between 0 and 100",
        schema=S,
    )
    op.add_column(
        "integration_query_logs",
        sa.Column("operation", sa.String(16), server_default="query", nullable=False),
        schema=S,
    )
    op.create_table(
        "integration_consumptions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "app_id", sa.BigInteger(), sa.ForeignKey(f"{S}.integration_apps.id"), nullable=False
        ),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column(
            "rule_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_rules.id", ondelete="SET NULL")
        ),
        sa.Column("rule_code", sa.String(16), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("identity_cipher", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), server_default="PENDING", nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("retry_limit", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("note_code", sa.String(32), server_default="NONE", nullable=False),
        sa.Column(
            "first_issued_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_issued_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_reported_at", sa.DateTime(timezone=True)),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "app_id",
            "tenant_id",
            "rule_code",
            "document_id",
            "version",
            name="integration_consumptions_version",
        ),
        sa.CheckConstraint(
            "status in ('PENDING','RETRY_PENDING','SUCCEEDED','EXHAUSTED','DELETED')",
            name="integration_consumptions_status",
        ),
        sa.CheckConstraint(
            "retry_limit between 0 and 100 AND retry_count between 0 and retry_limit",
            name="integration_consumptions_retries",
        ),
        sa.CheckConstraint("revision >= 1", name="integration_consumptions_revision"),
        sa.CheckConstraint(
            "note_code in ('NONE','MANUAL_CHECK_REQUIRED','MANUAL_CHECK_COMPLETED')",
            name="integration_consumptions_note",
        ),
        sa.CheckConstraint(
            "error_code in ('CLIENT_PROCESSING_FAILED','EXTERNAL_DEPENDENCY_FAILED',"
            "'INVALID_CLIENT_RESULT')",
            name="integration_consumptions_error",
        ),
        schema=S,
    )
    op.create_index(
        "ix_integration_consumptions_scope_status_updated",
        "integration_consumptions",
        ["app_id", "tenant_id", "rule_code", "status", "updated_at", "id"],
        schema=S,
    )
    op.create_index(
        "ix_integration_consumptions_document",
        "integration_consumptions",
        ["app_id", "tenant_id", "rule_code", "document_id", "version"],
        schema=S,
    )
    op.create_table(
        "integration_consumption_attempts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "record_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{S}.integration_consumptions.id"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("outcome", sa.String(8)),
        sa.Column("reported_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(40)),
        sa.UniqueConstraint("record_id", "number", name="integration_consumption_attempts_number"),
        sa.CheckConstraint(
            "number between 0 and 100", name="integration_consumption_attempts_range"
        ),
        sa.CheckConstraint(
            "outcome in ('SUCCESS','FAILURE')", name="integration_consumption_attempts_outcome"
        ),
        sa.CheckConstraint(
            "(outcome IS NULL AND reported_at IS NULL AND error_code IS NULL) OR "
            "(outcome IS NOT NULL AND reported_at IS NOT NULL)",
            name="integration_consumption_attempts_reported",
        ),
        sa.CheckConstraint(
            "error_code in ('CLIENT_PROCESSING_FAILED','EXTERNAL_DEPENDENCY_FAILED',"
            "'INVALID_CLIENT_RESULT')",
            name="integration_consumption_attempts_error",
        ),
        schema=S,
    )
    op.create_table(
        "integration_consumption_changes",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "record_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{S}.integration_consumptions.id"),
            nullable=False,
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(64)),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("before_status", sa.String(16)),
        sa.Column("after_status", sa.String(16), nullable=False),
        sa.Column("before_retry_count", sa.Integer()),
        sa.Column("after_retry_count", sa.Integer(), nullable=False),
        sa.Column("before_note_code", sa.String(32)),
        sa.Column("after_note_code", sa.String(32), nullable=False),
        sa.Column("record_revision", sa.Integer(), nullable=False),
        sa.Column(
            "attempt_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{S}.integration_consumption_attempts.id"),
        ),
        sa.Column("error_code", sa.String(40)),
        sa.Column("prev_hash", sa.LargeBinary(), nullable=False),
        sa.Column("hash", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint(
            "actor_type in ('application','admin','system')",
            name="integration_consumption_changes_actor",
        ),
        sa.CheckConstraint(
            "action in ('ISSUED','RESULT_SUCCESS','RESULT_FAILURE','ADMIN_UPDATE',"
            "'ADMIN_FAIL','DELETED')",
            name="integration_consumption_changes_action",
        ),
        schema=S,
    )
    op.create_index(
        "ix_integration_consumption_changes_record",
        "integration_consumption_changes",
        ["record_id", "occurred_at", "id"],
        schema=S,
    )
    op.execute(f"""CREATE FUNCTION {S}.protect_consumption_attempt() RETURNS trigger AS $$
    BEGIN
      IF NEW.id IS DISTINCT FROM OLD.id OR NEW.record_id IS DISTINCT FROM OLD.record_id
        OR NEW.number IS DISTINCT FROM OLD.number OR NEW.issued_at IS DISTINCT FROM OLD.issued_at
        OR (OLD.outcome IS NOT NULL AND NEW IS DISTINCT FROM OLD) THEN
        RAISE EXCEPTION 'accepted processing attempts are immutable' USING ERRCODE='23514';
      END IF;
      RETURN NEW;
    END;
    $$ LANGUAGE plpgsql""")
    op.execute(
        f"CREATE TRIGGER consumption_attempt_immutable BEFORE UPDATE ON "
        f"{S}.integration_consumption_attempts FOR EACH ROW "
        f"EXECUTE FUNCTION {S}.protect_consumption_attempt()"
    )
    op.execute(f"""DO $$ DECLARE role_name text; BEGIN
      FOREACH role_name IN ARRAY ARRAY['saiflow_v3_app','saiflow_v3_query'] LOOP
        IF EXISTS (SELECT FROM pg_roles WHERE rolname=role_name) THEN
          EXECUTE format('GRANT USAGE ON SCHEMA {S} TO %I', role_name);
          EXECUTE format('GRANT SELECT, INSERT, UPDATE ON
            {S}.integration_consumptions, {S}.integration_consumption_attempts TO %I',
            role_name);
          EXECUTE format('REVOKE DELETE, TRUNCATE ON
            {S}.integration_consumptions, {S}.integration_consumption_attempts FROM %I',
            role_name);
          EXECUTE format('GRANT SELECT, INSERT ON
            {S}.integration_consumption_changes TO %I', role_name);
          EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON
            {S}.integration_consumption_changes FROM %I', role_name);
          EXECUTE format('GRANT USAGE ON SEQUENCE
            {S}.integration_consumption_changes_id_seq TO %I', role_name);
        END IF;
      END LOOP;
    END $$""")


def downgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text(f"SELECT EXISTS (SELECT FROM {S}.integration_consumptions)")):
        raise RuntimeError("cannot downgrade populated downstream processing state")
    op.drop_table("integration_consumption_changes", schema=S)
    op.drop_table("integration_consumption_attempts", schema=S)
    op.drop_table("integration_consumptions", schema=S)
    op.execute(f"DROP FUNCTION {S}.protect_consumption_attempt()")
    op.drop_column("integration_query_logs", "operation", schema=S)
    op.drop_constraint("integration_apps_retry_limit", "integration_apps", type_="check", schema=S)
    op.drop_column("integration_apps", "retry_limit", schema=S)
