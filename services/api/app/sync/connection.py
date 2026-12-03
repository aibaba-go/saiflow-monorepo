import asyncio
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Literal

import psycopg
from psycopg.sql import Identifier

from app.config import Settings
from app.errors import AppError
from app.models import SyncTarget
from app.services.data_source_connection import _addresses
from app.services.data_source_security import allowed_address, decrypt_secret, sync_target_context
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
    ]
    ok: bool
    detail: str
    fix: str | None = None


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


def session_options(schema: str, rt: RuntimeSettings) -> str:
    if not schema or "\x00" in schema or len(schema.encode()) > 63:
        raise AppError(422, "sync_schema_invalid", "error.sync_schema_invalid", ["schema"])
    name = schema if re.fullmatch(r"[a-z_][a-z0-9_]*", schema) else Identifier(schema).as_string()
    name = re.sub(r"([\\\s])", r"\\\1", name)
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


async def check_target(
    settings: Settings, draft: TargetDraft, password: str, others: list[SyncTarget]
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
    report.ok = True
    return report
