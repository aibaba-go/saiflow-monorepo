"""Which OCR engine reads a document, and what happens when it fails (FR-OCR-021).

- Per document: a service failure (timeout, transport, throttling, server error, balance or
  key problem) is retried `retry_per_document` times with backoff 2, 4, 8 … seconds; then the
  backup engine gets the same budget. A content failure (unreadable image, bad file) fails at
  once, is not retried, is not sent to the backup, and does not count. For TextIn only the
  documented file/content codes (`TEXTIN_CONTENT`) are content failures; any other code,
  known or not, is a service failure.
- Globally: consecutive service failures of the primary are counted in `ocr_engine_health`;
  at `switch_threshold` the primary is switched off, and documents go to the backup. Every
  `probe_interval_seconds` one document tries the primary first; a success switches back.

Engines are synchronous (moved TextIn code, httpx.Client); they run in a worker thread.
"""

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import OcrEngineHealth
from app.ocr.docai import DocAIError
from app.ocr.files import split_pages
from app.ocr.textin.errors import TextInAPIError
from app.services.ocr_settings_service import OcrSettings

Kind = Literal["service", "content"]
log = logging.getLogger(__name__)
SAFE_LOG_CODE = re.compile(
    r"TEXTIN_ERROR_(?:-1|[0-9]{3}|[0-9]{5})|"
    r"DOCAI_ERROR_(?:[1-5][0-9]{2}|CREDENTIALS|RESPONSE|DOCUMENT)|"
    r"VENDOR_(?:TIMEOUT|TRANSPORT)|OCR_CONTENT_FAILED"
)

# TextIn's documented file/content problems; every other TextIn code is a service failure
TEXTIN_CONTENT = {
    "40004",
    "40301",
    "40302",
    "40303",
    "40304",
    "40305",
    "40422",
    "40423",
    "40424",
    "40425",
    "40428",
}


@dataclass
class EngineResult:
    engine: str
    raw: Any
    structured: Any  # TextIn's prompt-mode JSON; None for Document AI (built later, FR-OCR-023)
    page_count: int
    missing_pages: list[int] = field(default_factory=list)
    duration_ms: int = 0


class EngineFailure(RuntimeError):
    def __init__(self, kind: Kind, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.kind, self.code, self.message = kind, code, message


class EngineUnavailable(RuntimeError):
    """No configured engine can be used (keys missing)."""


class JobCancelled(RuntimeError):
    """The job was cancelled while waiting for an engine (FR-OCR-022)."""


class Engine(Protocol):
    name: str

    def run(self, *, kind: str, content: bytes, filename: str, pages: int) -> EngineResult: ...


def classify(err: BaseException) -> Kind:
    if isinstance(err, (httpx.TimeoutException, httpx.TransportError)):
        return "service"
    if isinstance(err, TextInAPIError):
        return "content" if str(err.code) in TEXTIN_CONTENT else "service"
    if isinstance(err, DocAIError):
        status = err.http_status
        if status is None:
            return "service" if err.service else "content"
        # throttling, outage, or a credentials/permission/processor problem: not the document
        if status in (401, 403, 404, 408, 429) or status >= 500:
            return "service"
        return "content"
    if isinstance(err, EngineFailure):
        return err.kind
    return "content"


def error_code(engine: str, err: BaseException) -> str:
    if isinstance(err, EngineFailure):
        return err.code
    if isinstance(err, httpx.TimeoutException):
        return "VENDOR_TIMEOUT"
    if isinstance(err, httpx.TransportError):
        return "VENDOR_TRANSPORT"
    if isinstance(err, TextInAPIError):
        return f"TEXTIN_ERROR_{err.code}"
    if isinstance(err, DocAIError):
        return f"DOCAI_ERROR_{err.code}"
    return "OCR_CONTENT_FAILED"


async def _health(sm: async_sessionmaker[AsyncSession], engine: str) -> OcrEngineHealth | None:
    async with sm() as db:
        return await db.get(OcrEngineHealth, engine)


async def _update_health(
    sm: async_sessionmaker[AsyncSession], engine: str, change: Callable[[OcrEngineHealth], None]
) -> None:
    async with sm() as db:
        row = (
            await db.execute(
                select(OcrEngineHealth).where(OcrEngineHealth.engine == engine).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            row = OcrEngineHealth(engine=engine, consecutive_failures=0)
            db.add(row)
        change(row)
        await db.commit()


def _record_failure(threshold: int, now: datetime, has_backup: bool):
    def change(row: OcrEngineHealth) -> None:
        row.consecutive_failures = (row.consecutive_failures or 0) + 1
        if has_backup and row.consecutive_failures >= threshold and row.switched_at is None:
            row.switched_at = now

    return change


def _record_success(row: OcrEngineHealth) -> None:
    row.consecutive_failures, row.switched_at = 0, None


async def _plan(
    sm, settings: OcrSettings, engines: dict[str, Engine], now: datetime
) -> list[tuple[str, int]]:
    """The engines to try, in order, each with its number of attempts."""
    primary = settings.primary_engine
    backup = settings.backup_engine if settings.backup_engine != "none" else None
    tries = settings.retry_per_document + 1
    order: list[tuple[str, int]] = [(primary, tries)] + ([(backup, tries)] if backup else [])
    health = await _health(sm, primary)
    if backup and health is not None and health.switched_at is not None:
        since = health.last_probe_at or health.switched_at
        if now - since >= timedelta(seconds=settings.probe_interval_seconds):
            await _update_health(sm, primary, lambda r: setattr(r, "last_probe_at", now))
            order = [(primary, 1), (backup, tries)]  # one probe, then the backup as usual
        else:
            order = [(backup, tries), (primary, tries)]  # switched: the primary is the fallback
    usable = [(name, n) for name, n in order if name in engines]
    if not usable:
        raise EngineUnavailable("no OCR engine is configured")
    return usable


async def recognise(
    sm: async_sessionmaker[AsyncSession],
    *,
    kind: str,
    content: bytes,
    filename: str,
    pages: int,
    settings: OcrSettings,
    engines: dict[str, Engine],
    now: datetime,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    cancelled: Callable[[], Awaitable[bool]] | None = None,
) -> EngineResult:
    """Read the document with the planned engines; raises EngineFailure or EngineUnavailable.
    `cancelled` is checked before every engine call (FR-OCR-022)."""
    plan = await _plan(sm, settings, engines, now)
    has_backup = settings.backup_engine != "none" and settings.backup_engine in engines
    last: EngineFailure | None = None
    for index, (name, attempts) in enumerate(plan):
        engine = engines[name]
        for attempt in range(attempts):
            if cancelled is not None and await cancelled():
                raise JobCancelled
            try:
                result = await asyncio.to_thread(
                    engine.run, kind=kind, content=content, filename=filename, pages=pages
                )
            except Exception as err:  # noqa: BLE001  every engine error is classified
                failure = (
                    err
                    if isinstance(err, EngineFailure)
                    else EngineFailure(classify(err), error_code(name, err), str(err)[:300])
                )
                action = "stop"
                if failure.kind == "service":
                    if attempt < attempts - 1:
                        action = "retry"
                    elif index + 1 < len(plan):
                        action = "switch"
                log.error(
                    "OCR engine failure: engine=%s error_code=%s action=%s",
                    name if name in ("textin", "google_docai") else "unknown",
                    failure.code if SAFE_LOG_CODE.fullmatch(failure.code) else "VENDOR_ERROR",
                    action,
                )
                if failure.kind == "content":
                    raise failure from err
                last = failure
                if name == settings.primary_engine:
                    await _update_health(
                        sm, name, _record_failure(settings.switch_threshold, now, has_backup)
                    )
                if attempt < attempts - 1:
                    await sleep(2 ** (attempt + 1))
                continue
            if name == settings.primary_engine:
                await _update_health(sm, name, _record_success)
            return result
    assert last is not None
    raise last


class TextInEngine:
    """TextIn prompt-mode extraction (main's only OCR path): its JSON is both the raw result
    and the first structured result.

    A PDF of several pages is sent page by page (FR-OCR-030): asked for the whole file,
    TextIn answers with one page only when all pages repeat the same header, and it stops at
    20 pages. Pages already read are kept, so a retry only asks for the others."""

    name = "textin"
    PARALLEL = 4

    def __init__(self, client) -> None:
        self._client = client
        self._read: dict[tuple[str, int], Any] = {}  # (content hash, page) → its JSON

    def _page(self, filename: str, content: bytes, key: tuple[str, int]) -> None:
        from app.ocr.textin.adapter import run_extraction
        from app.ocr.textin.errors import EmptyAnswerError

        try:
            out = run_extraction(self._client, filename=filename, content=content, params={})
        except EmptyAnswerError:
            self._read[key] = None
        else:
            self._read[key] = out["structured"] or None

    def _pages(self, filename: str, content: bytes, pages: int) -> EngineResult:
        digest = hashlib.sha256(content).hexdigest()
        keys = [(digest, page) for page in range(1, pages + 1)]
        # split here, not in the threads: PyMuPDF is not thread-safe
        parts = split_pages(content, [key[1] for key in keys if key not in self._read])
        with ThreadPoolExecutor(self.PARALLEL) as pool:
            calls = [
                pool.submit(self._page, filename, part, (digest, page))
                for page, part in parts.items()
            ]
            try:
                for call in calls:
                    call.result()
            except Exception:
                pool.shutdown(wait=True, cancel_futures=True)
                raise
        found = {f"page_{key[1]}": self._read[key] for key in keys if self._read[key] is not None}
        if not found:
            for key in keys:
                del self._read[key]
            raise TextInAPIError(-1, "no page has any structured content")
        return EngineResult(
            engine=self.name,
            raw=found,
            structured=found,
            page_count=pages,
            missing_pages=[key[1] for key in keys if self._read[key] is None],
        )

    def run(self, *, kind: str, content: bytes, filename: str, pages: int) -> EngineResult:
        from app.ocr.textin.adapter import run_extraction

        if kind == "pdf" and pages > 1:
            return self._pages(filename, content, pages)
        out = run_extraction(self._client, filename=filename, content=content, params={})
        return EngineResult(
            engine=self.name,
            raw=out["structured"],
            structured=out["structured"],
            page_count=out["page_count"] or pages,
            missing_pages=list(out.get("missing_pages") or []),
            duration_ms=out.get("duration_ms") or 0,
        )


class DocAIEngine:
    """Google Document AI OCR: raw documents only; the LLM builds the structure later."""

    name = "google_docai"

    def __init__(self, client) -> None:
        self._client = client

    def run(self, *, kind: str, content: bytes, filename: str, pages: int) -> EngineResult:
        raw = self._client.process(content, kind, pages=pages)
        read = sum(len(doc.get("pages") or []) for doc in raw["documents"])
        return EngineResult(engine=self.name, raw=raw, structured=None, page_count=read or pages)


def build_engines(settings) -> dict[str, Engine]:
    """The engines whose keys are configured (FR-SYS-005 key status); others are unavailable."""
    from app.ocr.docai import DocAIClient, docai_configured, token_for
    from app.ocr.textin.client import TextInClient
    from app.ocr.textin.config import textin_settings

    engines: dict[str, Engine] = {}
    textin = textin_settings(settings)
    if textin is not None:
        engines["textin"] = TextInEngine(TextInClient(textin))
    if docai_configured(settings):
        engines["google_docai"] = DocAIEngine(
            DocAIClient(
                project=settings.docai_project_id,
                location=settings.docai_location,
                processor=settings.docai_processor_id,
                version=settings.docai_processor_version,
                token_provider=token_for(settings.gcs_credentials_file.strip()),
            )
        )
    return engines
