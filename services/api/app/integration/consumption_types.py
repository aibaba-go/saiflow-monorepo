from dataclasses import dataclass
from typing import Any, Literal

from app.schemas.integration_consumption import ProcessingMetadata

QueryKind = Literal["ordinary", "retry"]


@dataclass(frozen=True)
class DocumentCandidate:
    identity: tuple[Any, ...]
    document_id: str
    version: str


@dataclass(frozen=True)
class ConsumptionScope:
    app_id: int
    tenant_id: int
    rule_id: int | None
    rule_code: str


@dataclass(frozen=True)
class ConsumptionPage:
    items: list[dict]
    processing: list[ProcessingMetadata]
    has_more: bool
    response_bytes: bytes


@dataclass(frozen=True)
class ConsumptionSnapshot:
    status: str
    retry_count: int
    note_code: str
