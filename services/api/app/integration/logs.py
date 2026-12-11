import asyncio
import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal

from app.models import IntegrationQueryLog

logger = logging.getLogger("app.integration.logs")


@dataclass
class QueryLogEntry:
    request_id: str
    replica: str
    operation: Literal["query", "retry_query", "confirm", "fail"] = "query"
    duration_ms: int = 0
    status_code: int = 503
    app_id: int | None = None
    tenant_id: int | None = None
    rule_code: str | None = None
    time_from: datetime | None = None
    page: int | None = None
    page_size: int | None = None
    item_count: int | None = None
    error_code: str | None = None


async def write_log(session_factory, entry: QueryLogEntry) -> None:
    try:
        async with asyncio.timeout(2):
            async with session_factory() as db, db.begin():
                db.add(IntegrationQueryLog(**asdict(entry)))
    except Exception as exc:
        logger.warning("query record unavailable: %s", type(exc).__name__)
