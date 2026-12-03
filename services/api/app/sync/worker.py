import asyncio
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timedelta

import asyncpg
import psycopg
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import aliased

from app.clock import utcnow
from app.config import Settings
from app.errors import AppError
from app.models import OcrJob, SyncEvent, SyncRule, SyncRuleVersion, SyncState, SyncTarget
from app.services.data_source_security import decrypt_secret, sync_target_context
from app.services.sync_service import finish_rule_delete
from app.sync.catalog import CatalogCache, read_tables
from app.sync.connection import connect
from app.sync.executor import StepFailure, remove_job, write_job
from app.sync.jobdata import load_context
from app.sync.render import RenderError
from app.sync.rule_config import RuleConfig
from app.sync.runtime import DEFAULTS, RuntimeSettings, load_runtime, retry_delay
from app.sync.sources import REVOKE_SYS_VARS

logger = logging.getLogger("app.sync.worker")


class TargetPool:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.catalog = CatalogCache()
        self._connections: dict[int, tuple[tuple[int, int, int], psycopg.AsyncConnection]] = {}

    async def get(self, target: SyncTarget, rt: RuntimeSettings) -> psycopg.AsyncConnection:
        key = (target.revision, rt.statement_timeout_seconds, rt.job_timeout_seconds)
        entry = self._connections.get(target.id)
        if entry is not None and (entry[0] != key or entry[1].closed or target.status != "ENABLED"):
            await entry[1].close()
            del self._connections[target.id]
            entry = None
        if target.status != "ENABLED":
            raise AppError(409, "sync_target_disabled", "error.sync_target_disabled")
        if entry is None:
            conn = await connect(self.settings, target, rt)
            self._connections[target.id] = (key, conn)
            return conn
        return entry[1]

    async def prune(self, active: set[int]) -> None:
        for target_id in set(self._connections) - active:
            _, conn = self._connections.pop(target_id)
            await conn.close()

    async def close_all(self) -> None:
        await self.prune(set())


def error_record(exc: BaseException, target: SyncTarget, password: str | None) -> dict:
    message = getattr(exc, "message", None) or str(exc) or type(exc).__name__
    message = re.sub(r"postgres(?:ql)?://[^\s]+", "[connection removed]", message, flags=re.I)
    message = re.sub(
        r"\b(?:host|hostaddr|user|password)\s*=\s*(?:'(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"|\S+)",
        "[connection option removed]",
        message,
        flags=re.I,
    )
    for secret in (password, target.password_cipher, target.host, target.username):
        if secret:
            message = message.replace(secret, "[removed]")
    record = {"step": getattr(exc, "step", ""), "message": message[:1000]}
    for key in ("column", "row_no", "sqlstate"):
        value = getattr(exc, key, None)
        if value is not None:
            record[key] = value
    return record


async def record_check(db, target_id: int, ok: bool, now: datetime) -> None:
    target = await db.scalar(
        select(SyncTarget)
        .where(SyncTarget.id == target_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    previous = target.last_check
    if previous is not None and now - datetime.fromisoformat(previous["at"]) < timedelta(minutes=1):
        return
    target.last_check = {"at": now.isoformat(), "ok": ok}


async def _write_intents(db, event, state) -> list[dict]:
    rows = await db.scalars(
        select(SyncEvent.write_intents)
        .where(
            SyncEvent.job_id == event.job_id,
            SyncEvent.rule_id == event.rule_id,
            SyncEvent.id <= event.id,
            or_(
                SyncEvent.id == event.id,
                SyncEvent.status.in_(("PENDING", "RETRYING", "FAILED")),
                event.action == "PURGE",
            ),
        )
        .order_by(SyncEvent.id.desc())
    )
    intents = []
    for attempts in rows:
        for intent in reversed(attempts):
            if intent not in intents:
                intents.append(intent)
    if state is not None:
        intent = {
            "rule_version": state.rule_version,
            "identity": {key: getattr(state, key) for key in REVOKE_SYS_VARS},
        }
        if intent not in intents:
            intents.append(intent)
    return intents


async def process_pair(db, events, rule, target, rt, pool, now) -> int:
    event = events[0]
    if target.status != "ENABLED" or (rule.status != "ACTIVE" and event.action != "PURGE"):
        return 0
    started = time.monotonic()
    await db.scalar(select(OcrJob).where(OcrJob.id == event.job_id).with_for_update())
    state = await db.get(SyncState, (event.job_id, event.rule_id))
    ctx = await load_context(db, event.job_id, now=now())
    if ctx is not None and event.action != "PURGE":
        intent = {
            "rule_version": rule.version,
            "identity": {key: ctx.sys[key] for key in REVOKE_SYS_VARS},
        }
        if intent not in event.write_intents:
            event.write_intents = [*event.write_intents, intent]
            event.action, event.rule_version = "WRITE", rule.version
            ids, rule_id, target_id = [item.id for item in events], rule.id, target.id
            await db.commit()
            events = list(
                await db.scalars(
                    select(SyncEvent)
                    .where(SyncEvent.id.in_(ids))
                    .order_by(SyncEvent.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            rule = await db.get(SyncRule, rule_id, populate_existing=True)
            target = await db.get(SyncTarget, target_id, populate_existing=True)
            return await process_pair(db, events, rule, target, rt, pool, now)
    results = []
    if event.action == "PURGE" or ctx is None:
        intents = await _write_intents(db, event, state)
        event.action = "PURGE" if event.action == "PURGE" else "REVOKE" if intents else "NONE"
        removals = []
        for intent in intents:
            snapshot = await db.get(SyncRuleVersion, (rule.id, intent["rule_version"]))
            config = RuleConfig.model_validate(snapshot.config)
            if event.action == "PURGE" or config.revoke == "DELETE":
                removals.append((config, intent["identity"]))
        if intents:
            event.rule_version = state.rule_version if state else intents[0]["rule_version"]
        if removals:
            async with asyncio.timeout(rt.job_timeout_seconds):
                conn = await pool.get(target, rt)
                tables = await pool.catalog.get(
                    target.id,
                    target.revision,
                    lambda: read_tables(conn, target.schema),
                )
                config, identity = removals[-1]
                results = await remove_job(
                    conn,
                    config,
                    identity,
                    tables,
                    target.schema,
                    prior=removals[:-1],
                )
        if state is not None:
            await db.delete(state)
        if event.action == "PURGE":
            await db.execute(
                delete(SyncEvent).where(
                    SyncEvent.job_id == event.job_id,
                    SyncEvent.rule_id == event.rule_id,
                    SyncEvent.id <= event.id,
                )
            )
            if results:
                await record_check(db, target.id, True, now())
            if (
                rule.status == "DELETING"
                and await finish_rule_delete(db, rule.id, skip_locked=True) is None
            ):
                await db.rollback()
                return 0
            await db.commit()
            return 1
        if event.action == "NONE":
            event.note = "无需处理"
    else:
        event.action, event.rule_version = "WRITE", rule.version
        snapshot = await db.get(SyncRuleVersion, (rule.id, rule.version))
        config = RuleConfig.model_validate(snapshot.config)
        async with asyncio.timeout(rt.job_timeout_seconds):
            conn = await pool.get(target, rt)
            tables = await pool.catalog.get(
                target.id,
                target.revision,
                lambda: read_tables(conn, target.schema),
            )
            results = await write_job(conn, config, ctx, tables, target.schema)
        if state is None:
            state = SyncState(job_id=event.job_id, rule_id=rule.id)
            db.add(state)
        state.target_id, state.rule_version = target.id, rule.version
        for key in REVOKE_SYS_VARS:
            setattr(state, key, ctx.sys[key])
        state.synced_at = ctx.sys["synced_at"]
    event.status, event.finished_at, event.last_error = "SUCCEEDED", now(), None
    event.duration_ms = int((time.monotonic() - started) * 1000)
    event.step_rows = {r.key: {"deleted": r.deleted, "written": r.written} for r in results}
    for merged in events[1:]:
        merged.action, merged.rule_version = event.action, event.rule_version
        merged.status, merged.finished_at, merged.note = "SUCCEEDED", event.finished_at, "已合并"
        merged.last_error = None
    if results:
        await record_check(db, target.id, True, now())
    await db.commit()
    return len(events)


def _due(now):
    earlier = aliased(SyncEvent)
    blocked = (
        select(earlier.id)
        .where(
            earlier.job_id == SyncEvent.job_id,
            earlier.rule_id == SyncEvent.rule_id,
            earlier.id < SyncEvent.id,
            or_(
                earlier.status.in_(("PENDING", "RETRYING")) & (earlier.next_attempt_at > now),
                (earlier.action == "PURGE")
                & (earlier.status == "FAILED")
                & SyncEvent.action.is_distinct_from("PURGE"),
            ),
        )
        .correlate(SyncEvent)
        .exists()
    )
    return (
        ~blocked,
        SyncEvent.status.in_(("PENDING", "RETRYING")),
        SyncEvent.next_attempt_at <= now,
        or_(SyncRule.status == "ACTIVE", SyncEvent.action == "PURGE"),
        SyncTarget.status == "ENABLED",
    )


async def run_once(sessionmaker, settings, pool: TargetPool, *, now: Callable = utcnow) -> int:
    async with sessionmaker() as db:
        rt = await load_runtime(db)
        active = set(await db.scalars(select(SyncTarget.id).where(SyncTarget.status == "ENABLED")))
        await pool.prune(active)
        if not rt.enabled:
            return 0
        rows = list(
            await db.scalars(
                select(SyncEvent)
                .join(SyncRule)
                .join(SyncTarget, SyncTarget.id == SyncEvent.target_id)
                .where(*_due(now()))
                .order_by(SyncEvent.trigger == "BACKFILL", SyncEvent.id)
                .limit(100)
                .with_for_update(skip_locked=True, of=SyncEvent)
            )
        )
        groups = OrderedDict()
        for event in rows:
            groups.setdefault((event.job_id, event.rule_id), []).append((event.id, event.action))
        count = 0
        for (_, rule_id), group in groups.items():
            pending = []
            segments = []
            for event_id, action in sorted(group):
                if action == "PURGE":
                    if pending:
                        segments.append(pending)
                        pending = []
                    segments.append([event_id])
                else:
                    pending.append(event_id)
            if pending:
                segments.append(pending)
            for ids in segments:
                events = list(
                    await db.scalars(
                        select(SyncEvent)
                        .join(SyncRule)
                        .join(SyncTarget, SyncTarget.id == SyncEvent.target_id)
                        .where(SyncEvent.id.in_(ids), *_due(now()))
                        .order_by(SyncEvent.id)
                        .with_for_update(skip_locked=True, of=SyncEvent)
                        .execution_options(populate_existing=True)
                    )
                )
                if not events:
                    continue
                rule = await db.get(SyncRule, rule_id, populate_existing=True)
                target = await db.get(SyncTarget, events[0].target_id, populate_existing=True)
                try:
                    count += await process_pair(db, events, rule, target, rt, pool, now)
                except (psycopg.Error, StepFailure, RenderError, TimeoutError, AppError) as exc:
                    event = events[0]
                    event_id, target_id = event.id, target.id
                    action, version = event.action, event.rule_version
                    try:
                        password = decrypt_secret(
                            settings,
                            target.password_cipher,
                            sync_target_context(target_id),
                        )
                    except AppError:
                        password = None
                    error = error_record(exc, target, password)
                    await db.rollback()
                    await pool.prune(set(pool._connections) - {target_id})
                    event = await db.scalar(
                        select(SyncEvent)
                        .where(SyncEvent.id == event_id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    event.action, event.rule_version = action, version
                    event.attempts += 1
                    event.last_error = error
                    if event.attempts <= rt.max_retries:
                        event.status = "RETRYING"
                        event.next_attempt_at = now() + timedelta(
                            seconds=retry_delay(rt, event.attempts),
                        )
                    else:
                        event.status, event.finished_at = "FAILED", now()
                    await record_check(db, target_id, False, now())
                    await db.commit()
                    count += 1
                    break
        return count


async def loop(sessionmaker, settings: Settings, stop: asyncio.Event) -> None:
    pool, wake = TargetPool(settings), asyncio.Event()
    listener, rt = None, DEFAULTS
    try:
        while not stop.is_set():
            wake.clear()
            try:
                if listener is None or listener.is_closed():
                    listener = await asyncpg.connect(
                        host=settings.db_host,
                        port=settings.db_port,
                        database=settings.db_name,
                        user=settings.db_user,
                        password=settings.db_password.get_secret_value(),
                        timeout=3,
                    )
                    await listener.add_listener("saiflow_sync", lambda *args: wake.set())
            except Exception as exc:
                logger.warning("sync listener failed: %s", type(exc).__name__)
            try:
                await run_once(sessionmaker, settings, pool)
                async with sessionmaker() as db:
                    rt = await load_runtime(db)
            except Exception as exc:
                logger.warning("sync pass failed: %s", type(exc).__name__)
            waiting = [asyncio.create_task(stop.wait()), asyncio.create_task(wake.wait())]
            try:
                await asyncio.wait(
                    waiting,
                    timeout=rt.poll_seconds,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in waiting:
                    task.cancel()
                await asyncio.gather(*waiting, return_exceptions=True)
    finally:
        await pool.close_all()
        if listener is not None:
            await listener.close()
