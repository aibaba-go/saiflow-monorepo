import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None
S = "saiflow_v3"
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("payment_links", sa.Column("stripe_price_id", sa.Text()), schema=S)
    op.add_column("payment_links", sa.Column("interval", sa.Text()), schema=S)
    op.add_column("payment_links", sa.Column("interval_count", sa.BigInteger()), schema=S)
    op.add_column(
        "payment_orders",
        sa.Column("billing_mode", sa.Text(), nullable=False, server_default="one_time"),
        schema=S,
    )
    op.add_column("payment_orders", sa.Column("stripe_price_id", sa.Text()), schema=S)
    op.add_column("payment_orders", sa.Column("checkout_state", sa.Text()), schema=S)
    op.add_column("payment_orders", sa.Column("checkout_idempotency_key", sa.Text()), schema=S)
    op.add_column("payment_orders", sa.Column("checkout_started_at", TS), schema=S)
    op.add_column("payment_orders", sa.Column("checkout_request", JSONB()), schema=S)
    op.add_column("payment_orders", sa.Column("checkout_expires_at", TS), schema=S)
    op.create_unique_constraint(
        "payment_orders_checkout_key", "payment_orders", ["checkout_idempotency_key"], schema=S
    )
    op.create_check_constraint(
        "payment_orders_mode",
        "payment_orders",
        "billing_mode in ('one_time','subscription')",
        schema=S,
    )
    op.create_check_constraint(
        "payment_orders_checkout_state",
        "payment_orders",
        "checkout_state in ('reserved','creating','ready','unknown','failed','closed')",
        schema=S,
    )
    op.create_table(
        "stripe_customers",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("livemode", sa.Boolean(), nullable=False),
        sa.Column("stripe_customer_id", sa.Text()),
        sa.Column("creation_state", sa.Text(), server_default="reserved", nullable=False),
        sa.Column("creation_idempotency_key", sa.Text(), unique=True, nullable=False),
        sa.Column("creation_started_at", TS),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "creation_state in ('reserved','creating','ready','unknown','failed')",
            name="stripe_customers_creation_state",
        ),
        sa.UniqueConstraint("tenant_id", "livemode", name="stripe_customers_tenant_mode"),
        sa.UniqueConstraint("livemode", "stripe_customer_id", name="stripe_customers_external"),
        schema=S,
    )
    op.create_table(
        "recurring_subscriptions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("livemode", sa.Boolean(), nullable=False),
        sa.Column(
            "customer_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.stripe_customers.id"),
            nullable=False,
        ),
        sa.Column(
            "initial_order_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.payment_orders.id"),
            unique=True,
            nullable=False,
        ),
        sa.Column("stripe_subscription_id", sa.Text()),
        sa.Column("stripe_subscription_item_id", sa.Text()),
        sa.Column("plan_code", sa.Text(), sa.ForeignKey(f"{S}.plans.code"), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("stripe_price_id", sa.Text(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("stripe_status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("blocking", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("needs_attention", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("cancel_at_period_end", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("cancel_at", TS),
        sa.Column("current_period_start", TS),
        sa.Column("current_period_end", TS),
        sa.Column("paid_through", TS),
        sa.Column("last_synced_at", TS),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("period in ('month','year')", name="recurring_period"),
        sa.CheckConstraint("amount >= 0", name="recurring_amount"),
        sa.UniqueConstraint("livemode", "stripe_subscription_id", name="recurring_external"),
        schema=S,
    )
    op.create_index(
        "ix_recurring_blocking_tenant",
        "recurring_subscriptions",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("blocking"),
        schema=S,
    )
    op.create_table(
        "stripe_invoices",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("livemode", sa.Boolean(), nullable=False),
        sa.Column("stripe_invoice_id", sa.Text(), nullable=False),
        sa.Column(
            "recurring_subscription_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{S}.recurring_subscriptions.id"),
        ),
        sa.Column("billing_reason", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("amount_paid", sa.BigInteger(), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("period_start", TS),
        sa.Column("period_end", TS),
        sa.Column("paid_at", TS),
        sa.Column(
            "subscription_id", sa.BigInteger(), sa.ForeignKey(f"{S}.subscriptions.id"), unique=True
        ),
        sa.Column("payment_intent_ids", JSONB(), server_default="[]", nullable=False),
        sa.Column("needs_attention", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_paid >= 0", name="stripe_invoices_paid_amount"),
        sa.UniqueConstraint("livemode", "stripe_invoice_id", name="stripe_invoices_external"),
        schema=S,
    )


def downgrade() -> None:
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.stripe_customers) "
        f"OR EXISTS (SELECT 1 FROM {S}.recurring_subscriptions) "
        f"OR EXISTS (SELECT 1 FROM {S}.stripe_invoices) "
        f"OR EXISTS (SELECT 1 FROM {S}.payment_orders WHERE billing_mode='subscription') "
        "THEN RAISE EXCEPTION 'recurring payment evidence prevents downgrade'; END IF; END $$"
    )
    op.drop_table("stripe_invoices", schema=S)
    op.drop_table("recurring_subscriptions", schema=S)
    op.drop_table("stripe_customers", schema=S)
    op.drop_constraint("payment_orders_checkout_state", "payment_orders", type_="check", schema=S)
    op.drop_constraint("payment_orders_mode", "payment_orders", type_="check", schema=S)
    op.drop_constraint("payment_orders_checkout_key", "payment_orders", type_="unique", schema=S)
    for column in (
        "checkout_expires_at",
        "checkout_request",
        "checkout_started_at",
        "checkout_idempotency_key",
        "checkout_state",
        "stripe_price_id",
        "billing_mode",
    ):
        op.drop_column("payment_orders", column, schema=S)
    for column in ("interval_count", "interval", "stripe_price_id"):
        op.drop_column("payment_links", column, schema=S)
