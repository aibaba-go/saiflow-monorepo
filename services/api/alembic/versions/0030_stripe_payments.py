import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None
S = "saiflow_v3"
TS = sa.DateTime(timezone=True)


def upgrade():
    op.create_table(
        "stripe_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("received_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", TS),
        sa.Column("error_code", sa.Text()),
        schema=S,
    )
    op.create_table(
        "payment_links",
        sa.Column("plan_code", sa.Text(), sa.ForeignKey(f"{S}.plans.code"), primary_key=True),
        sa.Column("period", sa.Text(), primary_key=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("stripe_link_id", sa.Text(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("livemode", sa.Boolean(), nullable=False),
        sa.Column("return_url_ok", sa.Boolean(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("period in ('month','year')", name="payment_links_period"),
        schema=S,
    )
    op.create_table(
        "payment_orders",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("reference", sa.Text(), unique=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id")),
        sa.Column("applicant_user_id", sa.BigInteger(), sa.ForeignKey(f"{S}.users.id")),
        sa.Column("plan_code", sa.Text(), sa.ForeignKey(f"{S}.plans.code")),
        sa.Column("period", sa.Text()),
        sa.Column("link_id", sa.Text()),
        sa.Column("link_url", sa.Text()),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("livemode", sa.Boolean(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("stripe_session_id", sa.Text(), unique=True),
        sa.Column("payment_intent_id", sa.Text()),
        sa.Column(
            "subscription_id", sa.BigInteger(), sa.ForeignKey(f"{S}.subscriptions.id"), unique=True
        ),
        sa.Column("reason", sa.Text()),
        sa.Column("resolution_note", sa.Text()),
        sa.Column("resolved_by_admin_id", sa.BigInteger(), sa.ForeignKey(f"{S}.admin_accounts.id")),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("paid_at", TS),
        sa.Column("activated_at", TS),
        sa.Column("resolved_at", TS),
        sa.CheckConstraint("amount >= 0", name="payment_orders_amount"),
        sa.CheckConstraint(
            "status in ('pending','confirming','activated','failed','expired',"
            "'needs_attention','resolved')",
            name="payment_orders_status",
        ),
        schema=S,
    )
    op.create_index("ix_payment_orders_intent", "payment_orders", ["payment_intent_id"], schema=S)
    op.create_index(
        "ix_payment_orders_tenant_created", "payment_orders", ["tenant_id", "created_at"], schema=S
    )
    op.drop_constraint("subscriptions_source", "subscriptions", type_="check", schema=S)
    op.create_check_constraint(
        "subscriptions_source",
        "subscriptions",
        "source in ('auto','admin','application','online_payment')",
        schema=S,
    )


def downgrade():
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.subscriptions "
        "WHERE source='online_payment') THEN RAISE EXCEPTION "
        "'online payment subscriptions prevent downgrade'; END IF; END $$"
    )
    op.drop_constraint("subscriptions_source", "subscriptions", type_="check", schema=S)
    op.create_check_constraint(
        "subscriptions_source",
        "subscriptions",
        "source in ('auto','admin','application')",
        schema=S,
    )
    op.drop_table("payment_orders", schema=S)
    op.drop_table("payment_links", schema=S)
    op.drop_table("stripe_events", schema=S)
