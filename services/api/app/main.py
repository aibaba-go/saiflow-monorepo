"""FastAPI entry point: assembles the app; no business logic here (STD-005)."""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.config import Settings, check_dev_login, load_settings
from app.cookies import install_cookie_refresh
from app.db import create_engine, create_sessionmaker
from app.errors import register_error_handlers
from app.integrations.email import smtp_sender_from
from app.integrations.line import LineClient
from app.logging_setup import configure_logging
from app.rate_limit import (
    AUTH_LIMIT,
    AUTH_WINDOW,
    GUEST_LIMIT,
    GUEST_WINDOW,
    SlidingWindowLimiter,
)
from app.request_context import RequestIdMiddleware
from app.routers import (
    admin_auth,
    admin_billing,
    admin_data_sources,
    admin_integration,
    admin_ocr,
    admin_organizations,
    admin_payments,
    admin_query,
    admin_reports,
    admin_sync,
    admin_template_samples,
    admin_templates,
    auth,
    billing,
    business_dashboards,
    business_documents,
    counterparties,
    data_sources,
    exports,
    health,
    imports,
    me,
    notifications,
    ocr_jobs,
    organizations,
    payments,
    reports,
    results,
    review_settings,
    reviews,
    template_management,
    template_samples,
    templates,
    uploads,
)


def _secret(value) -> str | None:
    return value.get_secret_value() if value else None


def build_line_clients(settings: Settings, http) -> tuple[LineClient | None, LineClient | None]:
    """(mini app client, web-pc login client). The mini app verifies LIFF ID tokens with
    its LINE MINI App channel; web-pc exchanges authorization codes with its own LINE Login
    channel when one is configured, else with the same channel (one-channel setups)."""
    mini = (
        LineClient(settings.line_channel_id, _secret(settings.line_channel_secret), http)
        if settings.line_channel_id
        else None
    )
    web = (
        LineClient(settings.line_web_channel_id, _secret(settings.line_web_channel_secret), http)
        if settings.line_web_channel_id
        else mini
    )
    return mini, web


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.engine = create_engine(app.state.settings)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    settings = app.state.settings
    app.state.http = httpx.AsyncClient(timeout=5)
    mini, web = build_line_clients(settings, app.state.http)
    if not hasattr(app.state, "line_client"):  # tests may inject a fake first
        app.state.line_client = mini
    if not hasattr(app.state, "line_web_client"):
        app.state.line_web_client = web if settings.line_web_channel_id else app.state.line_client
    if not hasattr(app.state, "guest_limiter"):  # AC-FR-SYS-010-07: 30 per IP per 60 s
        app.state.guest_limiter = SlidingWindowLimiter(GUEST_LIMIT, GUEST_WINDOW)
    if not hasattr(app.state, "auth_limiter"):  # AC-FR-SYS-157-01: 30 per IP per 10 min
        app.state.auth_limiter = SlidingWindowLimiter(AUTH_LIMIT, AUTH_WINDOW)
    if not hasattr(app.state, "email_sender"):  # tests may inject a fake first
        app.state.email_sender = smtp_sender_from(settings)
    try:
        yield
    finally:
        gateway = getattr(app.state, "stripe_gateway", None)
        if gateway is not None:
            await gateway.close()
        await app.state.http.aclose()
        await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    check_dev_login(settings)  # also for settings built in code (NFR-DEV-002)
    configure_logging()
    app = FastAPI(
        title="SaiFlow API",
        version=settings.app_version,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    register_error_handlers(app)
    install_cookie_refresh(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(admin_auth.router)
    app.include_router(organizations.router)
    app.include_router(admin_organizations.router)
    app.include_router(admin_billing.router)
    app.include_router(admin_payments.router)
    app.include_router(admin_ocr.router)
    app.include_router(admin_query.router)
    app.include_router(billing.router)
    app.include_router(payments.router)
    app.include_router(payments.webhook_router)
    app.include_router(notifications.router)
    app.include_router(uploads.router)
    app.include_router(ocr_jobs.router)
    app.include_router(templates.router)
    app.include_router(templates.versions_router)
    app.include_router(results.router)
    app.include_router(exports.router)
    app.include_router(imports.router)
    app.include_router(review_settings.router)
    app.include_router(reviews.router)
    # template-report-management (FR-TEMPLATE-*, FR-REPORT-*)
    app.include_router(template_management.router)
    app.include_router(template_samples.router)
    app.include_router(admin_templates.router)
    app.include_router(admin_template_samples.router)
    app.include_router(reports.router)
    app.include_router(reports.downloads_router)
    app.include_router(admin_reports.router)
    # invoice-receipt-dashboards (FR-REPORT-024..044)
    app.include_router(business_documents.router)
    app.include_router(business_dashboards.router)
    app.include_router(counterparties.router)
    app.include_router(data_sources.router)
    app.include_router(admin_data_sources.router)
    app.include_router(admin_sync.router)
    app.include_router(admin_integration.router)
    return app


def __getattr__(name: str):
    # `uvicorn app.main:app` builds the app lazily, so importing create_app in tests
    # never requires production configuration.
    if name == "app":
        return create_app()
    raise AttributeError(name)
