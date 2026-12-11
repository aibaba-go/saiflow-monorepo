import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.errors import AppError
from app.integration.runtime import IntegrationRuntime

BANGKOK = ZoneInfo("Asia/Bangkok")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ruleCode: str = Field(min_length=1, max_length=16, strict=True)
    tenantId: str = Field(pattern=r"^[1-9][0-9]{0,18}$", strict=True)
    from_: str | None = Field(default=None, alias="from")
    timestemp: int | None = Field(default=None, ge=0, le=253402300799999, strict=True)
    page: int = Field(default=1, ge=1, le=2**31 - 1, strict=True)
    pageSize: int | None = Field(default=None, ge=1, le=500, strict=True)

    @field_validator("tenantId")
    @classmethod
    def tenant_fits_bigint(cls, value: str) -> str:
        if int(value) > 2**63 - 1:
            raise ValueError("invalid tenant")
        return value

    @field_validator("from_")
    @classmethod
    def valid_from(cls, value: str | None) -> str:
        if value is None or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", value
        ):
            raise ValueError("invalid time")
        try:
            datetime.fromisoformat(value).replace(tzinfo=BANGKOK).astimezone(UTC)
        except (ValueError, OverflowError):
            raise ValueError("invalid time") from None
        return value

    @field_validator("timestemp", "pageSize")
    @classmethod
    def explicit_null_rejected(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("invalid integer")
        return value


@dataclass(frozen=True)
class ParsedQuery:
    rule_code: str
    tenant_id: int
    since: datetime | None
    page: int
    page_size: int


def _bad(fields: list[str] | None = None) -> AppError:
    return AppError(400, "integration_bad_request", "error.integration_bad_request", fields)


def parse_query(raw: bytes, content_type: str | None, rt: IntegrationRuntime) -> ParsedQuery:
    if not content_type or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise _bad()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _bad() from None
    if not isinstance(data, dict):
        raise _bad()
    if "from" in data and "timestemp" in data:
        raise _bad(["from", "timestemp"])
    try:
        body = QueryRequest.model_validate(data)
    except ValidationError as exc:
        fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
        raise _bad(fields) from None
    page_size = body.pageSize if body.pageSize is not None else rt.default_page_size
    if page_size > rt.max_page_size:
        raise _bad(["pageSize"])
    since = None
    if body.from_ is not None:
        since = datetime.fromisoformat(body.from_).replace(tzinfo=BANGKOK).astimezone(UTC)
    elif body.timestemp is not None:
        since = EPOCH + timedelta(milliseconds=body.timestemp)
    return ParsedQuery(body.ruleCode, int(body.tenantId), since, body.page, page_size)
