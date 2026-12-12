import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None
S = "saiflow_v3"


def upgrade():
    op.add_column(
        "payment_orders",
        sa.Column("cancelled_by_user_id", sa.BigInteger(), sa.ForeignKey(f"{S}.users.id")),
        schema=S,
    )


def downgrade():
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}.payment_orders WHERE "
        "cancelled_by_user_id IS NOT NULL) THEN RAISE EXCEPTION "
        "'customer cancellation evidence prevents downgrade'; END IF; END $$"
    )
    op.drop_column("payment_orders", "cancelled_by_user_id", schema=S)
