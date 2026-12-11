from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DocumentTemplate,
    DocumentTemplateVersion,
    File,
    OcrJob,
    Organization,
    ResultVersion,
    TemplateMapping,
    Tenant,
    User,
)
from app.ocr import states
from app.sync.sources import JobContext, catalog_from_groups


async def _snapshot(db: AsyncSession, job_id: str):
    return (
        await db.execute(
            select(
                OcrJob,
                ResultVersion,
                DocumentTemplateVersion,
                DocumentTemplate,
                File.original_name,
                func.coalesce(Organization.name, User.display_name, ""),
            )
            .join(File, File.id == OcrJob.file_id)
            .join(Tenant, Tenant.id == OcrJob.tenant_id)
            .outerjoin(Organization, Organization.tenant_id == Tenant.id)
            .outerjoin(User, User.id == Tenant.owner_user_id)
            .outerjoin(ResultVersion, ResultVersion.id == OcrJob.confirmed_version_id)
            .outerjoin(TemplateMapping, TemplateMapping.id == ResultVersion.mapping_id)
            .outerjoin(
                DocumentTemplateVersion,
                DocumentTemplateVersion.id == TemplateMapping.template_version_id,
            )
            .outerjoin(DocumentTemplate, DocumentTemplate.id == DocumentTemplateVersion.template_id)
            .where(OcrJob.id == job_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


def _identity(row) -> dict:
    job, _, version, template, file_name, tenant_name = row
    return {
        "job_id": job.id,
        "tenant_id": job.tenant_id,
        "tenant_name": tenant_name,
        "file_name": file_name,
        "template_code": template.code if template else None,
        "template_version": version.version if version else None,
    }


async def load_identity(db: AsyncSession, job_id: str) -> dict:
    row = await _snapshot(db, job_id)
    return _identity(row) if row is not None else {}


async def load_context(db: AsyncSession, job_id: str, *, now: datetime) -> JobContext | None:
    row = await _snapshot(db, job_id)
    if row is None:
        return None
    job, result, version, _, _, _ = row
    if job.review_status != states.CONFIRMED or result is None or version is None:
        return None
    return JobContext(
        catalog_from_groups(version.groups),
        result.structured,
        {
            **_identity(row),
            "confirmed_by": str(job.confirmed_by_user_id),
            "confirmed_at": job.confirmed_at,
            "official_at": job.official_at,
            "synced_at": now,
        },
    )
