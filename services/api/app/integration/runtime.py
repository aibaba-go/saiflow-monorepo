from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import utcnow
from app.errors import AppError
from app.locks import xact_lock
from app.models import SystemSetting
from app.services.audit_service import record
from app.services.organization_service import Actor

KEY = "integration.runtime"
INTEGRATION_RUNTIME_LOCK = 4207101


class IntegrationRuntime(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    query_timeout_seconds: int = Field(default=10, ge=1, le=60, strict=True)
    default_page_size: int = Field(default=100, ge=1, le=500, strict=True)
    max_page_size: int = Field(default=500, ge=1, le=500, strict=True)
    max_child_rows_per_document: int = Field(default=1000, ge=1, le=10000, strict=True)
    max_response_bytes: int = Field(default=5_000_000, ge=100_000, le=20_000_000, strict=True)
    pool_max_per_target: int = Field(default=5, ge=1, le=20, strict=True)
    pool_wait_seconds: int = Field(default=2, ge=1, le=10, strict=True)
    log_retention_days: int = Field(default=30, ge=1, le=3650, strict=True)
    revision: int = Field(default=0, ge=0, le=2**31 - 1, strict=True)
    updated_by_admin_id: int | None = Field(default=None, gt=0, le=2**63 - 1, strict=True)

    @model_validator(mode="after")
    def page_size_fits_maximum(self) -> Self:
        if self.default_page_size > self.max_page_size:
            raise ValueError("default_page_size must not exceed max_page_size")
        return self


DEFAULTS = IntegrationRuntime()


def invalid_runtime(errors: list[dict]) -> AppError:
    fields = sorted({str(error["loc"][-1]) for error in errors if error["loc"]})
    if not fields or fields == ["body"]:
        fields = ["default_page_size", "max_page_size"]
    return AppError(
        422,
        "integration_runtime_invalid",
        "error.integration_runtime_invalid",
        fields,
        {"fields": fields},
    )


async def load_integration_runtime(db: AsyncSession) -> IntegrationRuntime:
    row = await db.scalar(
        select(SystemSetting)
        .where(SystemSetting.key == KEY)
        .execution_options(populate_existing=True)
    )
    return IntegrationRuntime.model_validate(row.value) if row is not None else DEFAULTS


async def save_integration_runtime(
    db: AsyncSession, body: IntegrationRuntime, admin_id: int
) -> IntegrationRuntime:
    try:
        body = IntegrationRuntime.model_validate(body.model_dump())
    except ValidationError as exc:
        raise invalid_runtime(exc.errors()) from None
    await xact_lock(db, INTEGRATION_RUNTIME_LOCK, 0)
    current = await load_integration_runtime(db)
    if current.revision != body.revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    saved = body.model_copy(
        update={"revision": current.revision + 1, "updated_by_admin_id": admin_id}
    )
    row = await db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=saved.model_dump()))
    else:
        row.value, row.updated_at = saved.model_dump(), utcnow()
    await record(
        db, Actor("admin", admin_id).event("integration.runtime.save", "integration_runtime", KEY)
    )
    await db.commit()
    return saved
