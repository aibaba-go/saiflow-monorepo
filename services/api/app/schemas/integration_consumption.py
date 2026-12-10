import json
from datetime import datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.errors import AppError

ConsumptionStatus = Literal["PENDING", "RETRY_PENDING", "SUCCEEDED", "EXHAUSTED", "DELETED"]
NoteCode = Literal["NONE", "MANUAL_CHECK_REQUIRED", "MANUAL_CHECK_COMPLETED"]
ErrorCode = Literal[
    "CLIENT_PROCESSING_FAILED", "EXTERNAL_DEPENDENCY_FAILED", "INVALID_CLIENT_RESULT"
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", strict=True)]


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ruleCode: str = Field(min_length=1, max_length=16, strict=True)
    tenantId: str = Field(pattern=r"^[1-9][0-9]{0,18}$", strict=True)
    recordId: UUID
    version: Digest
    attemptId: UUID

    @field_validator("tenantId")
    @classmethod
    def tenant_fits_bigint(cls, value: str) -> str:
        if int(value) > 2**63 - 1:
            raise ValueError("invalid tenant")
        return value


class FailIn(ConfirmIn):
    errorCode: ErrorCode = "CLIENT_PROCESSING_FAILED"


class ProcessingMetadata(BaseModel):
    recordId: UUID
    documentId: Digest
    version: Digest
    attemptId: UUID
    attemptNumber: int
    retryCount: int
    retryLimit: int


class ResultOut(BaseModel):
    requestId: str
    recordId: UUID
    version: Digest
    status: ConsumptionStatus
    retryCount: int
    retryLimit: int
    duplicate: bool


def parse_result(
    raw: bytes, content_type: str | None, outcome: Literal["SUCCESS", "FAILURE"]
) -> ConfirmIn | FailIn:
    model = ConfirmIn if outcome == "SUCCESS" else FailIn
    if not content_type or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise AppError(400, "integration_bad_request", "error.integration_bad_request")
    try:
        return model.model_validate(json.loads(raw.decode("utf-8")))
    except ValidationError as exc:
        fields = sorted(
            {
                str(e["loc"][0]) if e["loc"] and str(e["loc"][0]) in model.model_fields else "body"
                for e in exc.errors()
            }
        )
        raise AppError(
            400, "integration_bad_request", "error.integration_bad_request", fields
        ) from None
    except (ValueError, UnicodeDecodeError):
        raise AppError(400, "integration_bad_request", "error.integration_bad_request") from None


class ConsumptionRevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1, le=2**31 - 1, strict=True)


class ConsumptionUpdateIn(ConsumptionRevisionIn):
    status: Literal["PENDING", "RETRY_PENDING", "SUCCEEDED"] | None = None
    note_code: NoteCode | None = None


class ConsumptionFailIn(ConsumptionRevisionIn):
    error_code: ErrorCode = "CLIENT_PROCESSING_FAILED"


class ConsumptionMonitorFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    tenant_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$", strict=True)
    rule_code: str | None = Field(default=None, max_length=16)
    from_: AwareDatetime | None = Field(default=None, alias="from")
    to: AwareDatetime | None = None

    @field_validator("tenant_id")
    @classmethod
    def tenant_fits_bigint(cls, value: str | None) -> str | None:
        if value is not None and int(value) > 2**63 - 1:
            raise ValueError("invalid tenant")
        return value

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if self.from_ and self.to and not timedelta(0) < self.to - self.from_ <= timedelta(days=31):
            raise ValueError("invalid window")
        return self


class ConsumptionFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    tenant_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$", strict=True)
    rule_code: str | None = Field(default=None, max_length=16)
    document_id: Digest | None = None
    version: Digest | None = None
    status: ConsumptionStatus | None = None
    first_issued_from: AwareDatetime | None = None
    first_issued_to: AwareDatetime | None = None
    page: int = Field(default=1, ge=1, le=2**31 - 1)
    page_size: int = Field(default=50, ge=1, le=100)

    @model_validator(mode="after")
    def check_scope_and_window(self) -> Self:
        ConsumptionMonitorFilter.model_validate(
            {
                "app_id": self.app_id,
                "tenant_id": self.tenant_id,
                "rule_code": self.rule_code,
                "from": self.first_issued_from,
                "to": self.first_issued_to,
            }
        )
        return self


class ConsumptionRecordOut(BaseModel):
    id: UUID
    app_id: int
    app_name: str
    tenant_id: str
    tenant_name: str | None
    rule_code: str
    rule_name: str | None
    document_id: Digest
    version: Digest
    status: ConsumptionStatus
    retry_count: int
    retry_limit: int
    revision: int
    error_code: ErrorCode | None
    note_code: NoteCode
    first_issued_at: datetime
    last_issued_at: datetime
    last_reported_at: datetime | None
    updated_at: datetime


class ConsumptionRecordsOut(BaseModel):
    items: list[ConsumptionRecordOut]
    total: int
    page: int
    page_size: int


class ConsumptionChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_type: Literal["application", "admin", "system"]
    actor_id: str | None
    action: Literal[
        "ISSUED", "RESULT_SUCCESS", "RESULT_FAILURE", "ADMIN_UPDATE", "ADMIN_FAIL", "DELETED"
    ]
    before_status: ConsumptionStatus | None
    after_status: ConsumptionStatus
    before_retry_count: int | None
    after_retry_count: int
    before_note_code: NoteCode | None
    after_note_code: NoteCode
    record_revision: int
    attempt_id: UUID | None
    error_code: ErrorCode | None


class ConsumptionChainCheck(BaseModel):
    valid: bool
    scope: Literal["page_and_boundaries"] = "page_and_boundaries"


class ConsumptionDetailOut(BaseModel):
    record: ConsumptionRecordOut
    changes: list[ConsumptionChangeOut]
    change_total: int
    change_page: int
    current_version: bool | None
    checked_at: datetime | None
    chain_check: ConsumptionChainCheck


class ConsumptionMonitorOut(BaseModel):
    observed_total: int
    by_status: dict[ConsumptionStatus, int]
    observed_retry_count: int
    exhausted_count: int
    current_retry_count: int | None
    verification: Literal["complete", "unavailable"]
    checked_at: datetime | None
