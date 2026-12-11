import os

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None
S = "saiflow_v3"
TABLE = "subscription_expiry_changes"


def upgrade() -> None:
    app = os.environ.get("DB_APP_USER", "saiflow_v3_app")
    if not app.isascii() or not app.replace("_", "").isalnum():
        raise ValueError("invalid application role")
    op.create_table(
        TABLE,
        sa.Column(
            "audit_log_id", sa.BigInteger(), sa.ForeignKey(f"{S}.audit_log.id"), primary_key=True
        ),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column(
            "subscription_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.subscriptions.id"),
            nullable=False,
        ),
        sa.Column("old_ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("new_ends_at", sa.DateTime(timezone=True), nullable=False),
        schema=S,
    )
    op.create_index(
        "ix_expiry_changes_tenant_subscription", TABLE, ["tenant_id", "subscription_id"], schema=S
    )
    op.execute(f'GRANT SELECT, INSERT ON {S}.{TABLE} TO "{app}"')
    op.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON {S}.{TABLE} FROM "{app}"')
    op.execute(f"""
        CREATE FUNCTION {S}.subscription_expiry_changes_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'subscription_expiry_changes is append-only';
        END; $$
    """)
    op.execute(
        f"CREATE TRIGGER subscription_expiry_changes_append_only "
        f"BEFORE UPDATE OR DELETE OR TRUNCATE ON {S}.{TABLE} FOR EACH STATEMENT "
        f"EXECUTE FUNCTION {S}.subscription_expiry_changes_append_only()"
    )


def downgrade() -> None:
    op.execute(f"LOCK TABLE {S}.{TABLE} IN ACCESS EXCLUSIVE MODE")
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.{TABLE}) THEN "
        "RAISE EXCEPTION 'expiry evidence prevents downgrade'; END IF; END $$"
    )
    op.drop_table(TABLE, schema=S)
    op.execute(f"DROP FUNCTION {S}.subscription_expiry_changes_append_only()")
