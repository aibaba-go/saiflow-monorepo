import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

SELECT_JOBS = """SELECT j.id, j.tenant_id, j.created_by_user_id, f.original_name,
j.status, j.review_status, j.created_at, j.official_at,
CASE WHEN j.status IN ('FAILED','CANCELLED') THEN 'OCR_FAILED'
WHEN j.status NOT IN ('SUCCEEDED','PARTIAL_SUCCESS') THEN 'OCR_PROCESSING'
WHEN j.review_status = 'CONFIRMED' THEN 'CONFIRMED'
WHEN j.review_status IN ('PENDING_L1','PENDING_L2') THEN 'PENDING_REVIEW'
WHEN j.pending_mapping_id IS NOT NULL THEN 'TEMPLATE_MATCHING' ELSE 'VERIFYING' END AS stage
FROM saiflow_v3.ocr_jobs j JOIN saiflow_v3.files f
ON f.id = j.file_id AND f.tenant_id = j.tenant_id"""


def upgrade():
    op.add_column(
        "ocr_jobs", sa.Column("library_removed_at", sa.DateTime(timezone=True)), schema="saiflow_v3"
    )
    op.create_index(
        "audit_confirmed_ocr_job",
        "audit_log",
        ["target_id"],
        schema="saiflow_v3",
        postgresql_where=sa.text(
            "target_type='ocr_job' AND action='result.confirm' AND result='success'"
        ),
    )
    op.execute(
        f"CREATE OR REPLACE VIEW reporting.jobs WITH (security_barrier=true) AS {SELECT_JOBS}"
        " WHERE j.library_removed_at IS NULL"
    )


def downgrade():
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM saiflow_v3.ocr_jobs WHERE library_removed_at IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot downgrade while library-removed jobs exist; use a forward fix")
    op.execute(
        f"CREATE OR REPLACE VIEW reporting.jobs WITH (security_barrier=true) AS {SELECT_JOBS}"
    )
    op.drop_index("audit_confirmed_ocr_job", table_name="audit_log", schema="saiflow_v3")
    op.drop_column("ocr_jobs", "library_removed_at", schema="saiflow_v3")
