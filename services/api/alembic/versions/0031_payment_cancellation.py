import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None
S = "saiflow_v3"


def upgrade():
    op.add_column("payment_orders", sa.Column("cancelled_at", sa.DateTime(timezone=True)), schema=S)
    op.add_column(
        "payment_orders",
        sa.Column(
            "cancelled_by_admin_id", sa.BigInteger(), sa.ForeignKey(f"{S}.admin_accounts.id")
        ),
        schema=S,
    )
    op.add_column(
        "payment_orders",
        sa.Column(
            "closed_session_ids", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        schema=S,
    )
    op.drop_constraint("payment_orders_status", "payment_orders", type_="check", schema=S)
    op.create_check_constraint(
        "payment_orders_status",
        "payment_orders",
        "status in ('pending','confirming','activated','failed','expired',"
        "'cancelled','needs_attention','resolved')",
        schema=S,
    )


def downgrade():
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.payment_orders WHERE "
        "cancelled_at IS NOT NULL OR cancelled_by_admin_id IS NOT NULL "
        "OR status='cancelled' OR closed_session_ids <> '[]'::jsonb) THEN RAISE EXCEPTION "
        "'cancellation evidence prevents downgrade'; END IF; END $$"
    )
    op.drop_constraint("payment_orders_status", "payment_orders", type_="check", schema=S)
    op.create_check_constraint(
        "payment_orders_status",
        "payment_orders",
        "status in ('pending','confirming','activated','failed','expired',"
        "'needs_attention','resolved')",
        schema=S,
    )
    op.drop_column("payment_orders", "closed_session_ids", schema=S)
    op.drop_column("payment_orders", "cancelled_by_admin_id", schema=S)
    op.drop_column("payment_orders", "cancelled_at", schema=S)
