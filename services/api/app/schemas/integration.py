from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.integration.runtime import IntegrationRuntime
from app.schemas.sync import SyncId, SyncRevision
from app.schemas.template_management import OwnerItem


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntegrationGrantIn(_Strict):
    tenant_id: SyncId
    rule_id: SyncId


class IntegrationAppIn(_Strict):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    rate_per_minute: int = Field(default=60, ge=1, le=100000, strict=True)
    max_concurrency: int = Field(default=2, ge=1, le=100, strict=True)
    retry_limit: int = Field(default=3, ge=0, le=100, strict=True)
    grants: list[IntegrationGrantIn] = Field(default_factory=list, max_length=10000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("invalid name")
        return value


class IntegrationAppCreateIn(IntegrationAppIn):
    enabled: bool = Field(default=True, strict=True)


class IntegrationAppUpdateIn(IntegrationAppIn):
    revision: SyncRevision


class IntegrationAppStatusIn(_Strict):
    enabled: bool = Field(strict=True)
    revision: SyncRevision


class IntegrationAppRotateIn(_Strict):
    previous_expires_at: AwareDatetime | None
    revision: SyncRevision


class IntegrationGrantOut(BaseModel):
    tenant_id: int
    tenant: OwnerItem
    rule_id: int
    rule_name: str
    rule_code: str


class IntegrationAppOut(BaseModel):
    id: int
    appid: str
    name: str
    description: str
    enabled: bool
    rate_per_minute: int
    max_concurrency: int
    retry_limit: int
    app_secret: str = Field(repr=False)
    previous_secret_expires_at: datetime | None
    grants: list[IntegrationGrantOut]
    last_called_at: datetime | None
    revision: int
    created_at: datetime
    updated_at: datetime


class IntegrationAppsOut(BaseModel):
    items: list[IntegrationAppOut]


IntegrationOutcome = Literal["success", "client_error", "auth", "rate_limited", "server_error"]


class IntegrationLogOut(BaseModel):
    id: int
    request_id: str
    created_at: datetime
    replica: str
    operation: Literal["query", "retry_query", "confirm", "fail"] = "query"
    app_id: int | None
    app_name: str | None
    tenant_id: int | None
    rule_code: str | None
    time_from: datetime | None
    page: int | None
    page_size: int | None
    item_count: int | None
    duration_ms: int
    status_code: int
    error_code: str | None


class IntegrationLogsOut(BaseModel):
    items: list[IntegrationLogOut]
    total: int


class IntegrationAggregate(BaseModel):
    total: int
    success: int
    rate_limited: int
    p95_ms: float | None


class IntegrationTrendPoint(IntegrationAggregate):
    bucket: datetime


class IntegrationAppStats(IntegrationAggregate):
    app_id: int | None
    app_name: str | None


class IntegrationRuleStats(IntegrationAggregate):
    rule_code: str | None
    rule_name: str | None


class IntegrationNodeHealth(BaseModel):
    replica: str
    alive: bool
    heartbeat_at: datetime
    version: str
    db_ok: bool


class IntegrationTargetHealth(BaseModel):
    id: int
    name: str
    status: str
    reachable: bool | None
    checked_at: datetime | None


class IntegrationBacklog(BaseModel):
    count: int
    oldest_at: datetime | None
    oldest_age_seconds: int | None


class IntegrationHealth(BaseModel):
    nodes: list[IntegrationNodeHealth]
    targets: list[IntegrationTargetHealth]
    backlog: IntegrationBacklog


class IntegrationMonitorOut(IntegrationAggregate):
    success_rate: float
    non_success_by_code: dict[str, int]
    trend: list[IntegrationTrendPoint]
    by_app: list[IntegrationAppStats]
    by_rule: list[IntegrationRuleStats]
    health: IntegrationHealth


class RuntimeLimit(BaseModel):
    min: int
    max: int
    default: int


class IntegrationRuntimeOut(IntegrationRuntime):
    limits: dict[str, RuntimeLimit]


def runtime_out(runtime: IntegrationRuntime) -> dict:
    limits = {}
    for name, field in IntegrationRuntime.model_fields.items():
        if name in {"revision", "updated_by_admin_id"}:
            continue
        bounds = {}
        for constraint in field.metadata:
            if hasattr(constraint, "ge"):
                bounds["min"] = constraint.ge
            if hasattr(constraint, "le"):
                bounds["max"] = constraint.le
        limits[name] = {**bounds, "default": field.default}
    return {**runtime.model_dump(), "limits": limits}
