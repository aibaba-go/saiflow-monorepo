import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from time import perf_counter
from typing import Annotated, Any

import psycopg
from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.clock import utcnow
from app.config import Settings, load_settings
from app.db import check_database, create_engine, create_sessionmaker
from app.errors import AppError, _app_error, _respond, register_error_handlers
from app.integration.auth import authenticate, resolve_entry
from app.integration.consumption_types import ConsumptionScope
from app.integration.heartbeat import heartbeat_loop
from app.integration.logs import QueryLogEntry, write_log
from app.integration.pools import ReaderPools
from app.integration.quota import check_rate, lease
from app.integration.request import QueryRequest, parse_query
from app.integration.runtime import DEFAULTS, load_integration_runtime
from app.logging_setup import configure_logging
from app.request_context import RequestIdMiddleware, request_id_var
from app.schemas.common import ErrorResponse
from app.schemas.integration_consumption import (
    ConfirmIn,
    FailIn,
    ProcessingMetadata,
    ResultOut,
    parse_result,
)
from app.services.integration_consumption_query_service import query_consumptions
from app.services.integration_consumption_service import report_result

logger = logging.getLogger("app.integration.query")
_appid = APIKeyHeader(name="appid", scheme_name="IntegrationAppId", auto_error=False)
_secret = APIKeyHeader(name="appSecret", scheme_name="IntegrationAppSecret", auto_error=False)


class QueryResponse(BaseModel):
    requestId: str
    ruleCode: str
    page: int
    pageSize: int
    hasMore: bool
    items: list[dict[str, Any]]
    processing: list[ProcessingMetadata]


async def _query_error(request: Request, exc: AppError):
    response = await _app_error(request, exc)
    response.headers["Cache-Control"] = "no-store"
    return response


async def _validation_error(request: Request, exc: RequestValidationError):
    response = _respond(400, "integration_bad_request", "error.integration_bad_request")
    response.headers["Cache-Control"] = "no-store"
    return response


async def _unexpected_error(request: Request, exc: Exception):
    logger.warning("query service unavailable: %s", type(exc).__name__)
    response = _respond(503, "integration_unavailable", "error.integration_unavailable")
    response.headers["X-Request-ID"] = request_id_var.get()
    response.headers["Cache-Control"] = "no-store"
    return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings
    app.state.engine = create_engine(settings)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.pools = ReaderPools()
    task = asyncio.create_task(
        heartbeat_loop(settings, app.state.sessionmaker, app.state.pools, utcnow())
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await app.state.pools.close_all()
        await app.state.engine.dispose()


async def query(
    request: Request,
    appid: Annotated[str | None, Security(_appid)],
    secret: Annotated[str | None, Security(_secret)],
):
    state = request.app.state
    started = perf_counter()
    operation = request.url.path.rsplit("/", 1)[1].replace("-", "_")
    entry = QueryLogEntry(
        request_id=request_id_var.get(), replica=state.settings.query_replica, operation=operation
    )
    phase = "auth"
    try:
        async with asyncio.timeout(DEFAULTS.query_timeout_seconds) as deadline:
            async with state.sessionmaker() as db:
                application = await authenticate(db, state.settings, appid, secret)
                entry.app_id = application.id
                rt = await load_integration_runtime(db)
                deadline.reschedule(
                    asyncio.get_running_loop().time()
                    + max(0, rt.query_timeout_seconds - (perf_counter() - started))
                )
                phase = "body"
                raw, content_type = await request.body(), request.headers.get("Content-Type")
                querying = operation in {"query", "retry_query"}
                if querying:
                    parsed = parse_query(raw, content_type, rt)
                    entry.tenant_id, entry.rule_code = parsed.tenant_id, parsed.rule_code
                    entry.time_from, entry.page, entry.page_size = (
                        parsed.since,
                        parsed.page,
                        parsed.page_size,
                    )
                else:
                    outcome = "SUCCESS" if operation == "confirm" else "FAILURE"
                    body = parse_result(raw, content_type, outcome)
                    entry.tenant_id, entry.rule_code = int(body.tenantId), body.ruleCode
                phase = "quota"
                await check_rate(db, application)
                async with lease(state.sessionmaker, application, rt, state.settings.query_replica):
                    phase = "query" if querying else "report"
                    rule, target, cfg = await resolve_entry(
                        db, application, entry.rule_code, entry.tenant_id
                    )
                    scope = ConsumptionScope(
                        application.id, entry.tenant_id, rule.id, entry.rule_code
                    )
                    if querying:
                        async with state.pools.connection(state.settings, target, rt) as conn:
                            page = await query_consumptions(
                                state.sessionmaker,
                                conn,
                                state.settings,
                                target,
                                cfg,
                                scope,
                                parsed,
                                rt,
                                "ordinary" if operation == "query" else "retry",
                                application.retry_limit,
                                entry.request_id,
                            )
                        payload = page.response_bytes
                        entry.item_count = len(page.items)
                    else:
                        result = await report_result(db, scope, body, outcome, entry.request_id)
                        payload = result.model_dump_json().encode()
            entry.status_code = 200
            return Response(
                payload, media_type="application/json", headers={"Cache-Control": "no-store"}
            )
    except AppError as exc:
        entry.status_code, entry.error_code = exc.status, exc.code
        raise
    except TimeoutError:
        code = "integration_quota_unavailable" if phase == "quota" else "integration_timeout"
        entry.status_code, entry.error_code = (503 if phase == "quota" else 504), code
        raise AppError(entry.status_code, code, f"error.{code}") from None
    except (psycopg.Error, SQLAlchemyError) as exc:
        sqlstate = getattr(exc, "sqlstate", None) or getattr(
            getattr(exc, "orig", None), "sqlstate", None
        )
        timed_out = sqlstate in {"57014", "55P03"}
        code = (
            "integration_timeout"
            if timed_out
            else "integration_config_stale"
            if sqlstate in {"42P01", "42703"}
            else "integration_unavailable"
        )
        entry.status_code, entry.error_code = (504 if timed_out else 503), code
        raise AppError(entry.status_code, code, f"error.{code}") from None
    except Exception as exc:
        logger.warning("query failed: %s", type(exc).__name__)
        entry.status_code, entry.error_code = 503, "integration_unavailable"
        raise AppError(503, entry.error_code, "error.integration_unavailable") from None
    finally:
        entry.duration_ms = min(2**31 - 1, int((perf_counter() - started) * 1000))
        await write_log(state.sessionmaker, entry)


async def healthz(request: Request):
    state = request.app.state
    if not await check_database(state.engine, timeout=2):
        raise AppError(503, "integration_unavailable", "error.integration_unavailable")
    return {"status": "ok", "replica": state.settings.query_replica}


def create_query_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging()
    app = FastAPI(
        title="SaiFlow Integration Query API",
        version=settings.app_version,
        openapi_url="/api/integration/v1/openapi.json",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    register_error_handlers(app)
    app.add_exception_handler(AppError, _query_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unexpected_error)
    app.add_middleware(RequestIdMiddleware)
    for path, operation_id, input_model, output_model in (
        ("query", "integrationQuery", QueryRequest, QueryResponse),
        ("retry-query", "integrationRetryQuery", QueryRequest, QueryResponse),
        ("confirm", "integrationConfirm", ConfirmIn, ResultOut),
        ("fail", "integrationFail", FailIn, ResultOut),
    ):
        app.add_api_route(
            f"/api/integration/v1/{path}",
            query,
            methods=["POST"],
            operation_id=operation_id,
            response_model=output_model,
            responses={
                code: {"model": ErrorResponse}
                for code in (400, 401, 403, 404, 409, 413, 429, 503, 504)
            },
            openapi_extra={
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {"schema": input_model.model_json_schema(by_alias=True)}
                    },
                }
            },
        )
    app.add_api_route(
        "/api/integration/healthz", healthz, methods=["GET"], operation_id="integrationHealth"
    )
    for path in ("query", "retry-query", "confirm", "fail"):
        app.openapi()["paths"][f"/api/integration/v1/{path}"]["post"]["security"] = [
            {"IntegrationAppId": [], "IntegrationAppSecret": []}
        ]
    return app


def __getattr__(name: str):
    if name == "app":
        return create_query_app()
    raise AttributeError(name)
