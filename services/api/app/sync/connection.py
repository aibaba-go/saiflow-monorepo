import asyncio
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Literal

import psycopg
from psycopg.sql import Identifier

from app.config import Settings
from app.errors import AppError
from app.integration.runtime import IntegrationRuntime
from app.models import SyncTarget
from app.services.data_source_connection import _addresses
from app.services.data_source_security import (
    allowed_address,
    decrypt_secret,
    sync_target_context,
    sync_target_reader_context,
)
from app.sync.runtime import DEFAULTS, RuntimeSettings


@dataclass
class TargetDraft:
    name: str
    description: str
    host: str
    port: int
    database: str
    schema: str
    username: str
    password: str | None = field(repr=False)
    ssl_mode: str
    id: int | None = None
    reader_username: str | None = None
    reader_password: str | None = field(default=None, repr=False)


@dataclass
class CheckItem:
    code: Literal[
        "host",
        "not_business",
        "unique",
        "connect",
        "no_admin_role",
        "privileges",
        "no_business_access",
        "reader_connect",
        "reader_read_only",
        "reader_no_business_access",
    ]
    ok: bool
    detail: str
    fix: str | None = None
    skipped: bool = False


@dataclass
class CheckReport:
    ok: bool
    items: list[CheckItem]
    server_version: str | None = None
    current_user: str | None = None


async def _target_address(settings: Settings, target: TargetDraft | SyncTarget) -> str:
    host = target.host.strip().lower()
    platform_host = settings.db_host.strip().lower()
    allowed = {
        h.strip().lower() for h in settings.data_source_allowed_hosts.split(",") if h.strip()
    }
    if host != platform_host and host not in allowed:
        raise AppError(422, "sync_host_denied", "error.sync_host_denied")
    if target.ssl_mode not in {"disable", "require", "verify-full"} or (
        target.ssl_mode == "disable" and host != platform_host
    ):
        raise AppError(422, "sync_host_denied", "error.sync_host_denied")
    addresses = await _addresses(host, target.port)
    if not addresses or any(
        not (host == platform_host and address.is_loopback)
        and not allowed_address(address, explicitly_allowed=True)
        for address in map(ipaddress.ip_address, addresses)
    ):
        raise AppError(422, "sync_host_denied", "error.sync_host_denied")
    return addresses[0]


def _schema_option(schema: str) -> str:
    if not schema or "\x00" in schema or len(schema.encode()) > 63:
        raise AppError(422, "sync_schema_invalid", "error.sync_schema_invalid", ["schema"])
    name = schema if re.fullmatch(r"[a-z_][a-z0-9_]*", schema) else Identifier(schema).as_string()
    return re.sub(r"([\\\s])", r"\\\1", name)


def session_options(schema: str, rt: RuntimeSettings) -> str:
    name = _schema_option(schema)
    return (
        f"-c statement_timeout={rt.statement_timeout_seconds * 1000} -c lock_timeout=3000 "
        f"-c search_path={name} "
        f"-c idle_in_transaction_session_timeout={(rt.job_timeout_seconds + 5) * 1000}"
    )


def _options(
    target: TargetDraft | SyncTarget, address: str, password: str, rt: RuntimeSettings
) -> dict:
    options = {
        "host": target.host.strip(),
        "hostaddr": address,
        "port": target.port,
        "dbname": target.database,
        "user": target.username,
        "password": password,
        "sslmode": target.ssl_mode,
        "connect_timeout": 5,
        "application_name": "saiflow-sync",
        "options": session_options(target.schema, rt),
    }
    if target.ssl_mode == "verify-full":
        options["sslrootcert"] = "system"
    return options


async def connect(
    settings: Settings, target: SyncTarget, rt: RuntimeSettings
) -> psycopg.AsyncConnection:
    address = await _target_address(settings, target)
    if target.database == settings.db_name:
        raise AppError(422, "sync_business_db_denied", "error.sync_business_db_denied")
    password = decrypt_secret(settings, target.password_cipher, sync_target_context(target.id))
    return await psycopg.AsyncConnection.connect(
        **_options(target, address, password, rt),
        autocommit=False,
    )


async def connect_reader(settings: Settings, target: SyncTarget, rt: IntegrationRuntime) -> dict:
    address = await _target_address(settings, target)
    if target.database == settings.db_name:
        raise AppError(422, "sync_business_db_denied", "error.sync_business_db_denied")
    if _separate_reader(target):
        if not target.reader_password_cipher:
            raise AppError(503, "integration_unavailable", "error.integration_unavailable")
        user = target.reader_username
        password = decrypt_secret(
            settings, target.reader_password_cipher, sync_target_reader_context(target.id)
        )
    else:
        user = target.username
        password = decrypt_secret(settings, target.password_cipher, sync_target_context(target.id))
    return _reader_options(target, address, user, password, rt)


def _separate_reader(target: TargetDraft | SyncTarget) -> bool:
    return bool(target.reader_username) and target.reader_username != target.username


def _reader_options(
    target: TargetDraft | SyncTarget,
    address: str,
    user: str,
    password: str,
    rt: IntegrationRuntime,
) -> dict:
    return {
        **_options(target, address, password, DEFAULTS),
        "user": user,
        "application_name": "saiflow-query",
        "options": (
            f"-c statement_timeout={rt.query_timeout_seconds * 1000} -c lock_timeout=1000 "
            f"-c search_path={_schema_option(target.schema)} -c default_transaction_read_only=on "
            f"-c idle_in_transaction_session_timeout={(rt.query_timeout_seconds + 5) * 1000}"
        ),
    }


async def _check_reader(
    settings: Settings, draft: TargetDraft, address: str, password: str, report: CheckReport
) -> None:
    stage = 7

    def result(index: int, ok: bool, detail: str, fix: str | None = None) -> bool:
        report.items[index] = CheckItem(report.items[index].code, ok, detail, None if ok else fix)
        return ok

    try:
        async with asyncio.timeout(20):
            options = _reader_options(
                draft, address, draft.reader_username, password, IntegrationRuntime()
            )
            async with await psycopg.AsyncConnection.connect(**options, autocommit=True) as conn:
                result(7, True, "Reader connected.")
                stage = 8
                rights = await (
                    await conn.execute(
                        "SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles "
                        "WHERE rolname=current_user"
                    )
                ).fetchone()
                privileges = await (
                    await conn.execute(
                        "SELECT has_schema_privilege(current_user, %s, 'USAGE'), "
                        "has_schema_privilege(current_user, %s, 'CREATE'), "
                        "has_database_privilege(current_user, current_database(), 'CREATE'), "
                        "has_database_privilege(current_user, current_database(), 'TEMPORARY')",
                        (draft.schema, draft.schema),
                    )
                ).fetchone()
                writable = await (
                    await conn.execute(
                        "SELECT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n "
                        "ON n.oid=c.relnamespace WHERE n.nspname=%s "
                        "AND c.relkind IN ('r','p','v','m','f') "
                        "AND has_table_privilege(current_user,c.oid,"
                        "'INSERT,UPDATE,DELETE,TRUNCATE'))",
                        (draft.schema,),
                    )
                ).fetchone()
                if not result(
                    8,
                    rights is not None
                    and not any(rights)
                    and privileges[0]
                    and not any(privileges[1:])
                    and not writable[0],
                    "Reader requires schema USAGE, no write/DDL privileges and a separate account.",
                    "Use a read-only role; revoke write, CREATE and TEMPORARY privileges.",
                ):
                    return
            stage = 9
            platform_addresses = await _addresses(settings.db_host, settings.db_port)
            probe = {
                **options,
                "host": settings.db_host,
                "hostaddr": platform_addresses[0],
                "port": settings.db_port,
                "dbname": settings.db_name,
            }
            try:
                async with await psycopg.AsyncConnection.connect(**probe, autocommit=True):
                    result(
                        9,
                        False,
                        "Reader can connect to the business database.",
                        "Revoke business database CONNECT from the reader and PUBLIC.",
                    )
            except psycopg.Error as exc:
                denied = exc.sqlstate == "42501" or (
                    f'permission denied for database "{settings.db_name}"' in str(exc)
                    and "User does not have CONNECT privilege." in str(exc)
                )
                if not denied:
                    raise
                result(9, True, "Reader business database connection denied.")
    except (psycopg.Error, TimeoutError, AppError):
        result(
            stage,
            False,
            "Reader connection or privilege check failed.",
            "Check the reader account, password, network and grants.",
        )


async def check_target(
    settings: Settings,
    draft: TargetDraft,
    password: str,
    others: list[SyncTarget],
    reader_password: str | None = None,
) -> CheckReport:
    report = CheckReport(
        False,
        [
            CheckItem(c, False, "skipped")
            for c in (
                "host",
                "not_business",
                "unique",
                "connect",
                "no_admin_role",
                "privileges",
                "no_business_access",
            )
        ],
    )

    separate = _separate_reader(draft)
    report.items.extend(
        CheckItem(code, not separate, "skipped", skipped=not separate)
        for code in ("reader_connect", "reader_read_only", "reader_no_business_access")
    )

    def result(i: int, ok: bool, detail: str, fix: str | None = None) -> bool:
        report.items[i] = CheckItem(report.items[i].code, ok, detail, None if ok else fix)
        return ok

    try:
        address = await _target_address(settings, draft)
        session_options(draft.schema, DEFAULTS)
    except AppError:
        result(
            0,
            False,
            "Host, SSL mode or schema is not allowed.",
            "Use the platform host, or allowlist the host and enable SSL; check schema.",
        )
        return report
    result(0, True, "Allowed host and SSL mode.")
    if not result(
        1,
        draft.database != settings.db_name,
        "Target must not be the business database.",
        "Select a separate synchronization database.",
    ):
        return report
    duplicate = any(
        t.id != draft.id
        and (t.host.strip().lower(), t.port, t.database, t.schema)
        == (draft.host.strip().lower(), draft.port, draft.database, draft.schema)
        for t in others
    )
    if not result(
        2,
        not duplicate,
        "Connection is unique." if not duplicate else "Duplicate target.",
        "Use the existing target or select another database/schema.",
    ):
        return report
    stage = 3
    try:
        async with asyncio.timeout(20):
            async with await psycopg.AsyncConnection.connect(
                **_options(draft, address, password, DEFAULTS),
                autocommit=True,
            ) as conn:
                version, user = await (
                    await conn.execute("SELECT version(), current_user")
                ).fetchone()
                report.server_version = (
                    str(version).replace(password, "[redacted]") if password else version
                )
                report.current_user = (
                    str(user).replace(password, "[redacted]") if password else user
                )
                result(3, True, "Connected.")
                stage = 4
                privileges = await (
                    await conn.execute(
                        "SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles "
                        "WHERE rolname = current_user"
                    )
                ).fetchone()
                if not result(
                    4,
                    privileges is not None and not any(privileges),
                    "Account must not be superuser or create roles/databases.",
                    "Use a dedicated low-privilege writer account.",
                ):
                    return report
                stage = 5
                privileges = await (
                    await conn.execute(
                        "SELECT has_schema_privilege(current_user, %s, 'USAGE'), "
                        "has_schema_privilege(current_user, %s, 'CREATE'), "
                        "has_database_privilege(current_user, current_database(), 'CREATE'), "
                        "has_database_privilege(current_user, current_database(), 'TEMPORARY')",
                        (draft.schema, draft.schema),
                    )
                ).fetchone()
                usage, schema_create, db_create, temporary = privileges
                if not result(
                    5,
                    usage and temporary and not schema_create and not db_create,
                    "Requires schema USAGE and TEMPORARY, without CREATE permissions.",
                    "Apply the deployment writer grants; revoke CREATE permissions.",
                ):
                    return report
                stage = 6
                platform_addresses = await _addresses(settings.db_host, settings.db_port)
                probe = {
                    **_options(draft, address, password, DEFAULTS),
                    "host": settings.db_host,
                    "hostaddr": platform_addresses[0],
                    "port": settings.db_port,
                    "dbname": settings.db_name,
                }
                try:
                    async with await psycopg.AsyncConnection.connect(**probe, autocommit=True):
                        result(
                            6,
                            False,
                            "Account can connect to the business database.",
                            "Revoke business database CONNECT from this account and PUBLIC.",
                        )
                        return report
                except psycopg.Error as exc:
                    denied = exc.sqlstate == "42501" or (
                        f'permission denied for database "{settings.db_name}"' in str(exc)
                        and "User does not have CONNECT privilege." in str(exc)
                    )
                    if not denied:
                        raise
                    result(6, True, "Business database connection denied.")
    except (psycopg.Error, TimeoutError, AppError):
        result(
            stage,
            False,
            "Connection or privilege check failed.",
            "Check the account, password, network and required grants.",
        )
        return report
    if separate:
        await _check_reader(settings, draft, address, reader_password or "", report)
    report.ok = all(item.ok for item in report.items)
    return report
