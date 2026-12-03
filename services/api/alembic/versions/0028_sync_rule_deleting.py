from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

S = "saiflow_v3"


def upgrade():
    op.drop_constraint("sync_rules_status", "sync_rules", schema=S, type_="check")
    op.create_check_constraint(
        "sync_rules_status",
        "sync_rules",
        "status in ('ACTIVE','PAUSED','DISABLED','DELETING')",
        schema=S,
    )


def downgrade():
    op.execute(f"UPDATE {S}.sync_rules SET status = 'DISABLED' WHERE status = 'DELETING'")
    op.drop_constraint("sync_rules_status", "sync_rules", schema=S, type_="check")
    op.create_check_constraint(
        "sync_rules_status",
        "sync_rules",
        "status in ('ACTIVE','PAUSED','DISABLED')",
        schema=S,
    )
