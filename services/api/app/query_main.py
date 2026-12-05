import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from time import perf_counter
from typing import Annotated, Any

from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from app.clock import utcnow
from app.config import Settings, load_settings
from app.db import check_database, create_engine, create_sessionmaker
from app.errors import AppError, _app_error, _respond, register_error_handlers
from app.integration.auth import authenticate, resolve_entry
from app.integration.encode import dumps
from app.integration.executor import run_query
from app.integration.heartbeat import heartbeat_loop
from app.integration.logs import QueryLogEntry, write_log
from app.integration.pools import ReaderPools
from app.integration.quota import check_rate, lease
from app.integration.request import QueryRequest, parse_query
from app.integration.runtime import DEFAULTS, load_integration_runtime
from app.logging_setup import configure_logging
from app.request_context import RequestIdMiddleware, request_id_var
from app.schemas.common import ErrorResponse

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
    entry = QueryLogEntry(request_id=request_id_var.get(), replica=state.settings.query_replica)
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
                parsed = parse_query(await request.body(), request.headers.get("Content-Type"), rt)
                entry.tenant_id, entry.rule_code = parsed.tenant_id, parsed.rule_code
                entry.time_from, entry.page, entry.page_size = (
                    parsed.since,
                    parsed.page,
                    parsed.page_size,
                )
                phase = "quota"
                await check_rate(db, application)
                async with lease(state.sessionmaker, application, rt, state.settings.query_replica):
                    phase = "query"
                    _, target, cfg = await resolve_entry(db, application, parsed)
                    async with state.pools.connection(state.settings, target, rt) as conn:
                        page = await run_query(conn, target.schema, cfg, parsed, rt)
                    payload = dumps(
                        {
                            "requestId": entry.request_id,
                            "ruleCode": parsed.rule_code,
                            "page": parsed.page,
                            "pageSize": parsed.page_size,
                            "hasMore": page.has_more,
                            "items": page.items,
                        }
                    )
                    if len(payload) > rt.max_response_bytes:
                        raise AppError(413, "integration_too_large", "error.integration_too_large")
            entry.status_code, entry.item_count = 200, len(page.items)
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
    app.add_api_route(
        "/api/integration/v1/query",
        query,
        methods=["POST"],
        operation_id="integrationQuery",
        response_model=QueryResponse,
        responses={
            code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 413, 429, 503, 504)
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": QueryRequest.model_json_schema(by_alias=True),
                    }
                },
            },
        },
    )
    app.add_api_route(
        "/api/integration/healthz", healthz, methods=["GET"], operation_id="integrationHealth"
    )
    app.openapi()["paths"]["/api/integration/v1/query"]["post"]["security"] = [
        {"IntegrationAppId": [], "IntegrationAppSecret": []}
    ]
    return app


def __getattr__(name: str):
    if name == "app":
        return create_query_app()
    raise AttributeError(name)
