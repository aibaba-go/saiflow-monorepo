import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None
S = "saiflow_v3"


def upgrade():
    op.create_table(
        "sync_rule_codes",
        sa.Column("code", sa.String(16), primary_key=True),
        sa.Column(
            "rule_id", sa.BigInteger(), sa.ForeignKey(f"{S}.sync_rules.id", ondelete="SET NULL")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        schema=S,
    )
    op.add_column(
        "sync_rules",
        sa.Column("api_published", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        schema=S,
    )
    op.add_column("sync_rules", sa.Column("rule_code", sa.String(16)), schema=S)
    op.add_column("sync_rules", sa.Column("query_config", JSONB()), schema=S)
    op.create_unique_constraint("sync_rules_rule_code_key", "sync_rules", ["rule_code"], schema=S)
    op.create_foreign_key(
        "sync_rules_rule_code_fkey",
        "sync_rules",
        "sync_rule_codes",
        ["rule_code"],
        ["code"],
        source_schema=S,
        referent_schema=S,
    )
    op.add_column("sync_targets", sa.Column("reader_username", sa.String(63)), schema=S)
    op.add_column("sync_targets", sa.Column("reader_password_cipher", sa.Text()), schema=S)
    op.create_table(
        "integration_apps",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("appid", sa.String(40), unique=True, nullable=False),
        sa.Column("name", sa.String(100), unique=True, nullable=False),
        sa.Column("description", sa.String(1000), server_default="", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("rate_per_minute", sa.Integer(), server_default="60", nullable=False),
        sa.Column("max_concurrency", sa.Integer(), server_default="2", nullable=False),
        sa.Column("secret_cipher", sa.Text(), nullable=False),
        sa.Column("secret_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("previous_secret_cipher", sa.Text()),
        sa.Column("previous_secret_version", sa.Integer()),
        sa.Column("previous_secret_expires_at", sa.DateTime(timezone=True)),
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
        sa.CheckConstraint("rate_per_minute between 1 and 100000", name="integration_apps_rate"),
        sa.CheckConstraint(
            "max_concurrency between 1 and 100", name="integration_apps_concurrency"
        ),
        schema=S,
    )
    op.create_table(
        "integration_app_grants",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "app_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.integration_apps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column(
            "rule_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.sync_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("app_id", "tenant_id", "rule_id", name="integration_app_grants_pair"),
        schema=S,
    )
    op.create_index(
        "ix_integration_app_grants_rule_tenant",
        "integration_app_grants",
        ["rule_id", "tenant_id"],
        schema=S,
    )
    op.create_table(
        "integration_query_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("replica", sa.String(40), nullable=False),
        sa.Column(
            "app_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.integration_apps.id", ondelete="SET NULL"),
        ),
        sa.Column("tenant_id", sa.BigInteger()),
        sa.Column("rule_code", sa.String(16)),
        sa.Column("time_from", sa.DateTime(timezone=True)),
        sa.Column("page", sa.Integer()),
        sa.Column("page_size", sa.Integer()),
        sa.Column("item_count", sa.Integer()),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("status_code", sa.SmallInteger(), nullable=False),
        sa.Column("error_code", sa.String(40)),
        schema=S,
    )
    for suffix, columns in (
        ("created", ["created_at"]),
        ("app_created", ["app_id", "created_at"]),
        ("rule_created", ["rule_code", "created_at"]),
        ("request", ["request_id"]),
    ):
        op.create_index(
            f"ix_integration_query_logs_{suffix}", "integration_query_logs", columns, schema=S
        )
    op.create_table(
        "integration_rate_windows",
        sa.Column(
            "app_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.integration_apps.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("window_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False),
        schema=S,
    )
    op.create_table(
        "integration_leases",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "app_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.integration_apps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("replica", sa.String(40), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema=S,
    )
    op.create_index(
        "ix_integration_leases_app_expires",
        "integration_leases",
        ["app_id", "expires_at"],
        schema=S,
    )
    op.create_table(
        "integration_nodes",
        sa.Column("replica", sa.String(40), primary_key=True),
        sa.Column("version", sa.String(100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("db_ok", sa.Boolean(), nullable=False),
        sa.Column("targets", JSONB(), nullable=False),
        schema=S,
    )
    op.execute(f"""DO $$ BEGIN
      IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'saiflow_v3_query') THEN
        GRANT USAGE ON SCHEMA {S} TO saiflow_v3_query;
        GRANT SELECT ON {S}.sync_rules, {S}.sync_targets, {S}.sync_rule_codes,
          {S}.integration_apps, {S}.integration_app_grants, {S}.system_settings,
          {S}.tenants TO saiflow_v3_query;
        GRANT SELECT, INSERT, DELETE ON {S}.integration_query_logs TO saiflow_v3_query;
        GRANT SELECT, INSERT, UPDATE, DELETE ON {S}.integration_rate_windows,
          {S}.integration_leases, {S}.integration_nodes TO saiflow_v3_query;
        GRANT USAGE ON SEQUENCE {S}.integration_query_logs_id_seq TO saiflow_v3_query;
      END IF;
    END $$""")


def downgrade():
    for name in (
        "integration_nodes",
        "integration_leases",
        "integration_rate_windows",
        "integration_query_logs",
        "integration_app_grants",
        "integration_apps",
    ):
        op.drop_table(name, schema=S)
    op.drop_constraint("sync_rules_rule_code_fkey", "sync_rules", schema=S, type_="foreignkey")
    op.drop_constraint("sync_rules_rule_code_key", "sync_rules", schema=S, type_="unique")
    for column in ("query_config", "rule_code", "api_published"):
        op.drop_column("sync_rules", column, schema=S)
    op.drop_table("sync_rule_codes", schema=S)
    for column in ("reader_password_cipher", "reader_username"):
        op.drop_column("sync_targets", column, schema=S)
    op.execute(f"DELETE FROM {S}.system_settings WHERE key = 'integration.runtime'")
