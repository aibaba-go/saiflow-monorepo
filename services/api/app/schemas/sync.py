from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.integration.query_config import QueryConfig
from app.schemas.template_management import OwnerItem


class SyncTargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = Field(default=None, gt=0, le=2**63 - 1, strict=True)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=5432, ge=1, le=65535, strict=True)
    database: str = Field(min_length=1, max_length=63)
    schema_name: str = Field(default="public", alias="schema", min_length=1, max_length=63)
    username: str = Field(min_length=1, max_length=63)
    password: str | None = Field(default=None, max_length=1000, repr=False)
    reader_username: str | None = Field(default=None, max_length=63)
    reader_password: str | None = Field(default=None, max_length=1000, repr=False)

    @field_validator("reader_username")
    @classmethod
    def clean_reader_username(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if "\x00" in value:
            raise ValueError("invalid value")
        return value.strip()

    ssl_mode: Literal["disable", "require", "verify-full"] = "disable"
    revision: int | None = Field(default=None, ge=1, le=2**31 - 1, strict=True)

    @field_validator("name", "host", "database", "schema_name", "username")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("invalid value")
        return value


class SyncTargetStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ENABLED", "DISABLED"]
    revision: int = Field(ge=1, le=2**31 - 1, strict=True)


class SyncCheckItemOut(BaseModel):
    code: str
    ok: bool
    detail: str
    fix: str | None = None
    skipped: bool = False


class SyncCheckOut(BaseModel):
    ok: bool
    items: list[SyncCheckItemOut] = Field(default_factory=list)
    server_version: str | None = None
    current_user: str | None = None


class SyncLastCheckOut(SyncCheckOut):
    at: datetime


class SyncTargetOut(BaseModel):
    id: int
    name: str
    description: str
    host: str
    port: int
    database: str
    schema_name: str = Field(alias="schema")
    username: str
    ssl_mode: Literal["disable", "require", "verify-full"]
    status: Literal["ENABLED", "DISABLED"]
    revision: int
    password_configured: bool
    reader_username: str | None
    reader_configured: bool
    rule_count: int
    last_check: SyncLastCheckOut | None = None
    created_by_admin_id: int
    updated_by_admin_id: int
    created_at: datetime
    updated_at: datetime


class SyncTargetsOut(BaseModel):
    items: list[SyncTargetOut]


class SyncTargetDefaultsOut(BaseModel):
    host: str
    port: int
    database: str
    schema_name: str = Field(alias="schema")
    username: str
    ssl_mode: Literal["disable", "require", "verify-full"]


SyncId = Annotated[int, Field(gt=0, le=2**63 - 1, strict=True)]
SyncRevision = Annotated[int, Field(ge=1, le=2**31 - 1, strict=True)]


class ColumnInfoOut(BaseModel):
    name: str = Field(min_length=1, max_length=63)
    data_type: str
    char_max: int | None = None
    precision: int | None = None
    scale: int | None = None
    nullable: bool
    has_default: bool


class TableInfoOut(BaseModel):
    name: str = Field(min_length=1, max_length=63)
    columns: list[ColumnInfoOut] = Field(max_length=1600)
    uniques: list[list[str]] = Field(default_factory=list)
    indexes: list[list[str]] = Field(default_factory=list)


class SyncTableSummaryOut(BaseModel):
    name: str
    column_count: int


class SyncTablesOut(BaseModel):
    items: list[SyncTableSummaryOut]


class SyncFieldOut(BaseModel):
    path: str
    group: str
    key: str
    name: str
    type: str


class SyncDetailTableOut(BaseModel):
    path: str
    group: str
    key: str
    name: str
    columns: list[SyncFieldOut]


class SyncSystemOut(BaseModel):
    name: str
    path: str
    type: str


class SyncViewColumnOut(BaseModel):
    name: str
    type: str
    source: str


class SyncViewOut(BaseModel):
    name: str
    columns: list[SyncViewColumnOut]


class SyncSourcesOut(BaseModel):
    fields: list[SyncFieldOut]
    tables: list[SyncDetailTableOut]
    sys: list[SyncSystemOut]
    views: list[SyncViewOut]


class SyncSampleJobOut(BaseModel):
    job_id: str
    file_name: str
    tenant_name: str
    official_at: datetime
    template_version: int


class SyncSampleJobsOut(BaseModel):
    items: list[SyncSampleJobOut]


class SyncSampleViewOut(SyncViewOut):
    rows: list[list[Any]]


class SyncSampleOut(BaseModel):
    values: dict[str, Any]
    sys: dict[str, Any]
    views: list[SyncSampleViewOut]


class SyncSqlSuggestionOut(BaseModel):
    sql: str


class _SyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SyncRuleIn(_SyncIn):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    target_id: SyncId
    template_id: SyncId
    tenant_id: SyncId | None = None
    config: dict[str, Any]
    status: Literal["ACTIVE", "PAUSED"] | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("invalid name")
        return value


class SyncRuleUpdateIn(SyncRuleIn):
    target_id: SyncId | None = None
    revision: SyncRevision


class SyncRuleCopyIn(_SyncIn):
    name: str = Field(min_length=1, max_length=100)
    target_id: SyncId | None = None
    tenant_id: SyncId | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("invalid name")
        return value


class SyncRulePublishIn(_SyncIn):
    published: bool = Field(strict=True)
    revision: SyncRevision


class SyncRuleStatusIn(_SyncIn):
    status: Literal["ACTIVE", "PAUSED", "DISABLED"]
    revision: SyncRevision


class SyncRuleOut(BaseModel):
    id: int
    name: str
    description: str
    target_id: int
    template_id: int
    tenant_id: int | None
    tenant: OwnerItem | None
    status: Literal["ACTIVE", "PAUSED", "DISABLED", "DELETING"]
    api_published: bool
    rule_code: str | None
    version: int
    revision: int
    config: dict[str, Any]
    created_by_admin_id: int
    updated_by_admin_id: int
    created_at: datetime
    updated_at: datetime
    last_success_at: datetime | None
    last_failure_at: datetime | None
    failed_count: int
    step_count: int


class SyncRulesOut(BaseModel):
    items: list[SyncRuleOut]


class SyncRuleDeleteOut(BaseModel):
    deleted: bool
    jobs: int


class SyncRuleVersionOut(BaseModel):
    version: int
    config: dict[str, Any]
    created_by_admin_id: int
    created_at: datetime


class SyncRuleVersionsOut(BaseModel):
    items: list[SyncRuleVersionOut]


class SyncPresetIn(_SyncIn):
    target_id: SyncId
    template_id: SyncId
    preset: Literal["HEADER", "HEADER_LINES", "LINES", "BLANK"]
    mode: Literal["FIELDS", "SQL"]
    step_tables: list[str] = Field(default_factory=list, max_length=2)
    detail_table: str | None = None


class SyncPresetOut(BaseModel):
    config: dict[str, Any]


class SyncSqlExampleIn(_SyncIn):
    target_id: SyncId
    template_id: SyncId
    table: str = Field(min_length=1, max_length=63)
    detail_table: str | None = None


class SyncSqlExampleOut(BaseModel):
    write: str
    delete: str


class SyncValidateIn(_SyncIn):
    target_id: SyncId
    template_id: SyncId
    config: dict[str, Any]


class SyncIssueOut(BaseModel):
    code: str
    location: str
    message: str
    fix: str | None
    params: dict[str, Any]
    line: int | None
    column: int | None
    severity: Literal["error", "warning"]


class SyncQueryConfigIn(_SyncIn):
    config: QueryConfig
    revision: SyncRevision


class SyncQueryConfigOut(BaseModel):
    config: QueryConfig | None
    derived: bool
    issues: list[SyncIssueOut]
    tables: dict[str, TableInfoOut]


class ValidationOut(BaseModel):
    errors: list[SyncIssueOut]
    warnings: list[SyncIssueOut]


class SyncPreviewIn(_SyncIn):
    template_id: SyncId
    config: dict[str, Any]
    job_id: str = Field(min_length=1, max_length=100)
    step_key: str = Field(min_length=1, max_length=32)
    table_columns: TableInfoOut


class CellPreviewOut(BaseModel):
    column: str
    raw: Any
    value: Any
    error: str | None


class SyncPreviewStepOut(BaseModel):
    key: str
    rows: list[list[CellPreviewOut]]


class SyncPreviewOut(BaseModel):
    steps: list[SyncPreviewStepOut]


class SyncDryRunIn(SyncValidateIn):
    job_id: str = Field(min_length=1, max_length=100)


class SyncErrorOut(BaseModel):
    step: str
    column: str | None = None
    row_no: int | None = None
    sqlstate: str | None = None
    message: str


class SyncDryRunViewOut(SyncViewOut):
    rows: list[dict[str, Any]]


class SyncDryRunStepOut(BaseModel):
    key: str
    deleted: int
    written: int
    sql: str | None
    params: dict[str, Any] | None
    rows: list[dict[str, Any]] | None
    views: list[SyncDryRunViewOut] | None


class DryRunOut(BaseModel):
    ok: bool
    steps: list[SyncDryRunStepOut]
    error: SyncErrorOut | None


class SyncEventRetryIn(_SyncIn):
    ids: list[SyncId] = Field(min_length=1, max_length=500)


class SyncEventRetryOut(BaseModel):
    retried: int
    event_ids: list[int]


class SyncEventDeleteFilter(_SyncIn):
    target_id: SyncId | None = None
    rule_id: SyncId | None = None
    status: Literal["SUCCEEDED", "FAILED", "FINISHED"]
    before: date


class SyncEventDeleteIn(_SyncIn):
    ids: list[SyncId] | None = Field(default=None, min_length=1, max_length=500)
    filter: SyncEventDeleteFilter | None = None
    preview: bool = True

    @model_validator(mode="after")
    def one_selection(self):
        if (self.ids is None) == (self.filter is None):
            raise ValueError("Select either ids or filter.")
        return self


class SyncDeleteTargetOut(BaseModel):
    id: int
    name: str
    jobs: int


class SyncEventDeletePreviewOut(BaseModel):
    records: int
    jobs: int
    targets: list[SyncDeleteTargetOut]


class SyncEventDeleteOut(BaseModel):
    records: int
    jobs: int
    purge_event_ids: list[int]


class SyncBackfillIn(_SyncIn):
    date_from: date
    date_to: date

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.date_to < self.date_from:
            raise ValueError("End date precedes start date.")
        return self


class SyncBackfillOut(BaseModel):
    registered: int


class SyncEventOut(BaseModel):
    id: int
    job_id: str
    tenant_id: int
    tenant_name: str
    target_id: int
    target_name: str
    rule_id: int
    rule_name: str
    rule_version: int | None
    trigger: Literal["CONFIRM", "RESULT_DELETED", "RETRY", "BACKFILL", "RECORD_DELETE"]
    action: Literal["WRITE", "REVOKE", "PURGE", "NONE"] | None
    status: Literal["PENDING", "RETRYING", "SUCCEEDED", "FAILED"]
    attempts: int
    next_attempt_at: datetime
    step_rows: dict[str, Any] | None
    duration_ms: int | None
    last_error: SyncErrorOut | None
    note: str | None
    created_at: datetime
    finished_at: datetime | None


class SyncEventsOut(BaseModel):
    items: list[SyncEventOut]
    total: int


class SyncOverviewTargetOut(BaseModel):
    id: int
    name: str
    status: Literal["ENABLED", "DISABLED"]
    last_check: SyncLastCheckOut | None


class SyncOverviewOut(BaseModel):
    enabled: bool
    failed: int
    total_records: int
    targets: list[SyncOverviewTargetOut]
