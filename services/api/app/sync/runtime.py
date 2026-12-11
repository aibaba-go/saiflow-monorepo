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

KEY = "sync.runtime"
RUNTIME_LOCK = 4207005


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = True
    poll_seconds: int = Field(default=5, ge=1, le=60)
    max_retries: int = Field(default=8, ge=0, le=20)
    retry_first_seconds: int = Field(default=10, ge=5, le=600)
    retry_max_seconds: int = Field(default=7200, ge=60, le=86400)
    job_timeout_seconds: int = Field(default=30, ge=5, le=120)
    statement_timeout_seconds: int = Field(default=10, ge=1, le=60)
    backfill_max_days: int = Field(default=31, ge=1, le=366)
    backfill_max_jobs: int = Field(default=10000, ge=1, le=100000)
    revision: int = Field(default=0, ge=0)
    updated_by_admin_id: int | None = None

    @model_validator(mode="after")
    def statement_fits_job(self) -> Self:
        if self.statement_timeout_seconds > self.job_timeout_seconds:
            raise ValueError("statement_timeout_seconds must not exceed job_timeout_seconds")
        return self


DEFAULTS = RuntimeSettings()


async def load_runtime(db: AsyncSession) -> RuntimeSettings:
    row = await db.scalar(
        select(SystemSetting)
        .where(SystemSetting.key == KEY)
        .execution_options(populate_existing=True)
    )
    return RuntimeSettings.model_validate(row.value) if row is not None else DEFAULTS


async def save_runtime(db: AsyncSession, body: RuntimeSettings, admin_id: int) -> RuntimeSettings:
    try:
        body = RuntimeSettings.model_validate(body.model_dump())
    except ValidationError as exc:
        fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
        if not fields:
            fields = ["statement_timeout_seconds", "job_timeout_seconds"]
        raise AppError(
            422, "sync_runtime_invalid", "error.sync_runtime_invalid", fields, {"fields": fields}
        ) from None
    # A row lock alone cannot serialize the initial save when the setting does not exist.
    await xact_lock(db, RUNTIME_LOCK, 0)
    current = await load_runtime(db)
    if current.revision != body.revision:
        raise AppError(409, "sync_revision_conflict", "error.sync_revision_conflict")
    saved = body.model_copy(
        update={
            "revision": current.revision + 1,
            "updated_by_admin_id": admin_id,
        }
    )
    row = await db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=saved.model_dump()))
    else:
        row.value, row.updated_at = saved.model_dump(), utcnow()
    await record(db, Actor("admin", admin_id).event("sync.runtime.save", "sync_runtime", KEY))
    await db.commit()
    return saved


def retry_delay(rt: RuntimeSettings, n: int) -> int:
    return min(rt.retry_first_seconds * 2 ** (n - 1), rt.retry_max_seconds)
