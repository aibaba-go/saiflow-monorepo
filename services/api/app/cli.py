"""Server commands: `python -m app.cli <command>` (run inside the backend container)."""

import argparse
import asyncio
import getpass
import sys

from app.config import load_settings
from app.db import create_engine, create_sessionmaker
from app.integrations.storage import GcsStore


async def _audit_verify() -> int:
    from app.services import audit_service

    engine = create_engine(load_settings())
    try:
        async with create_sessionmaker(engine)() as db:
            broken = await audit_service.find_first_broken(db)
            if broken is not None:
                print(f"audit log BROKEN at id {broken}")
                return 1
            print(f"audit log OK ({await audit_service.count(db)} entries)")
            return 0
    finally:
        await engine.dispose()


def _read_password() -> str:
    """From a terminal: prompt without echo. From a pipe: the first line, as before."""
    if sys.stdin.isatty():
        return getpass.getpass("password: ")
    return sys.stdin.readline().rstrip("\r\n")


async def _admin(command: str, username: str) -> int:
    from app.services import admin_service

    password = "" if command == "admin-disable" else _read_password()
    engine = create_engine(load_settings())
    try:
        async with create_sessionmaker(engine)() as db:
            try:
                if command == "admin-create":
                    await admin_service.create_admin(db, username, password)
                elif command == "admin-reset-password":
                    await admin_service.reset_password(db, username, password)
                else:
                    await admin_service.disable_admin(db, username)
            except ValueError as exc:
                print(f"{command} failed: {exc}")
                return 1
            await db.commit()
            print(f"{command} OK: {username}")
            return 0
    finally:
        await engine.dispose()


async def _smtp_check(to: str) -> int:
    from app.integrations.email import EmailUnavailable, smtp_sender_from

    sender = smtp_sender_from(load_settings())
    if sender is None:
        print("smtp not configured")
        return 1
    try:
        await sender.send(to, "SaiFlow SMTP check", "This is a test message from SaiFlow.\n")
    except EmailUnavailable as exc:
        print(f"smtp FAILED: {exc}")
        return 1
    print("smtp OK")
    return 0


async def _reminders_pass(settings, sessionmaker) -> str:
    from app.clock import utcnow
    from app.integrations.email import smtp_sender_from
    from app.services import reminder_service, review_notice_service

    sender = smtp_sender_from(settings, retries=0)  # one attempt per email (A6, FR-SYS-126)
    # review notice emails go out even when reminders are switched off
    mails = await review_notice_service.send_pending(sessionmaker, sender)
    if not settings.reminders_enabled:
        return f"reminders disabled; review mails {mails}"
    created = await reminder_service.run_once(sessionmaker, sender, utcnow())
    return f"reminders OK ({created} created); review mails {mails}"


async def _reminders(loop: bool) -> int:
    """One pass, or (loop) a pass every REMINDER_INTERVAL_SECONDS until SIGTERM or SIGINT;
    a failed pass is logged and the loop goes on (FR-SYS-037)."""
    import logging
    import signal

    from app.logging_setup import configure_logging

    settings = load_settings()
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    try:
        if not loop:
            print(await _reminders_pass(settings, sessionmaker))
            return 0
        configure_logging()
        log = logging.getLogger("app.reminders")
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                asyncio.get_running_loop().add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C still interrupts
                pass
        while not stop.is_set():
            try:
                log.info(await _reminders_pass(settings, sessionmaker))
            except Exception:
                log.exception("reminder pass failed")
            try:
                await asyncio.wait_for(stop.wait(), settings.reminder_interval_seconds)
            except TimeoutError:
                pass
        return 0
    finally:
        await engine.dispose()


async def _dev_seed() -> int:
    """The fixed local dev account (NFR-DEV-002), only in an isolated development database;
    the target is checked before any connection is made."""
    from app.clock import utcnow
    from app.services import dev_login_service

    settings = load_settings()
    if not dev_login_service.seed_allowed(settings):
        print(
            "dev-seed refused: needs APP_ENV=development, a loopback DB_HOST and "
            "DB_NAME saiflow_dev or saiflow_dev_*"
        )
        return 1
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as db:
            user_id, tenant_id = await dev_login_service.seed(db, utcnow())
            print(f"dev-seed OK: user {user_id}, personal tenant {tenant_id}")
            return 0
    finally:
        await engine.dispose()


ADMIN_COMMANDS = {
    "admin-create": "create a platform admin account (password from standard input)",
    "admin-reset-password": "set a new password (from standard input) and clear the lock",
    "admin-disable": "disable an account and end its sessions",
}


async def _ocr_worker(loop: bool) -> int:
    """One recognition pass after recovery, or (loop) the compose service until SIGTERM.
    Without GCS_BUCKET nothing is processed: every job would fail as FILE_MISSING."""
    import logging
    import signal

    from app.clock import utcnow
    from app.logging_setup import configure_logging
    from app.ocr import worker

    settings = load_settings()
    if not settings.gcs_bucket:
        print("ocr worker: GCS_BUCKET is not configured; nothing is processed")
        if not loop:
            return 0
    store = (
        GcsStore(settings.gcs_bucket, settings.gcs_credentials_file)
        if settings.gcs_bucket
        else None
    )
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    try:
        if not loop:
            await worker.recover(sessionmaker, utcnow())
            busy = await worker.run_once(sessionmaker, store, settings)
            print("ocr worker: processed a job" if busy else "ocr worker: idle")
            return 0
        configure_logging()
        logging.getLogger("app.ocr.worker").info("ocr worker started")
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                asyncio.get_running_loop().add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C still interrupts
                pass
        if store is None:
            await stop.wait()  # idle until configured and restarted
            return 0
        await worker.loop(sessionmaker, store, settings, stop)
        return 0
    finally:
        await engine.dispose()


async def _sync_worker(loop: bool) -> int:
    import logging
    import signal

    from app.logging_setup import configure_logging
    from app.sync import worker

    settings = load_settings()
    engine = create_engine(settings, pool_size=2)
    sessionmaker = create_sessionmaker(engine)
    pool = worker.TargetPool(settings)
    try:
        if not loop:
            count = await worker.run_once(sessionmaker, settings, pool)
            print(f"sync worker: processed {count}")
            return 0
        configure_logging()
        logging.getLogger("app.sync.worker").info("sync worker started")
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                asyncio.get_running_loop().add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                pass
        await worker.loop(sessionmaker, settings, stop)
        return 0
    finally:
        await pool.close_all()
        await engine.dispose()


async def _report_rebuild(tenant_id: int | None, failed_only: bool) -> int:
    """Compute the invoice and receipt summary again from the confirmed results (ADR-016)."""
    from app.services import business_document_service

    engine = create_engine(load_settings())
    try:
        counts = await business_document_service.rebuild(
            create_sessionmaker(engine), tenant_id, failed_only=failed_only
        )
        print(
            "report rebuild: " + (", ".join(f"{k} {n}" for k, n in sorted(counts.items())) or "0")
        )
        return 1 if counts["FAILED"] else 0
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("audit-verify", help="check that the operation log was not altered")
    for name, help_text in ADMIN_COMMANDS.items():
        sub.add_parser(name, help=help_text).add_argument("username")
    sub.add_parser("smtp-check", help="send a test email with the SMTP_* settings").add_argument(
        "to"
    )
    sub.add_parser("reminders-run-once", help="run one reminder pass now")
    sub.add_parser("reminders-loop", help="run reminder passes until stopped (compose service)")
    sub.add_parser("ocr-worker-run-once", help="recover, then process one queued OCR job")
    sub.add_parser("ocr-worker-loop", help="process OCR jobs until stopped (compose service)")
    sub.add_parser("sync-worker-run-once", help="process one result synchronization pass")
    sub.add_parser("sync-worker-loop", help="synchronize official results until stopped")
    sub.add_parser("dev-seed", help="local only: create or update the fixed dev account")
    rebuild = sub.add_parser("report-rebuild", help="recompute the invoice and receipt summary")
    rebuild.add_argument("--tenant", type=int, help="only this organization (tenant ID)")
    rebuild.add_argument(
        "--failed",
        action="store_true",
        help="only what is not up to date: failed, never computed, or of an older mapping",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in ("reminders-run-once", "reminders-loop"):
        return asyncio.run(_reminders(args.command == "reminders-loop"))
    if args.command in ("ocr-worker-run-once", "ocr-worker-loop"):
        return asyncio.run(_ocr_worker(args.command == "ocr-worker-loop"))
    if args.command in ("sync-worker-run-once", "sync-worker-loop"):
        return asyncio.run(_sync_worker(args.command == "sync-worker-loop"))
    if args.command == "smtp-check":
        return asyncio.run(_smtp_check(args.to))
    if args.command == "dev-seed":
        return asyncio.run(_dev_seed())
    if args.command == "report-rebuild":
        return asyncio.run(_report_rebuild(args.tenant, args.failed))
    if args.command == "audit-verify":
        return asyncio.run(_audit_verify())
    if args.command in ADMIN_COMMANDS:
        return asyncio.run(_admin(args.command, args.username))
    return 2


if __name__ == "__main__":
    sys.exit(main())
