from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import AwareDatetime
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import (
    AdminContext,
    PathId,
    get_admin,
    get_db,
    get_settings,
    require_csrf_header,
)
from app.errors import AppError
from app.integration.runtime import (
    IntegrationRuntime,
    invalid_runtime,
    load_integration_runtime,
    save_integration_runtime,
)
from app.schemas.integration import (
    IntegrationAppCreateIn,
    IntegrationAppOut,
    IntegrationAppRotateIn,
    IntegrationAppsOut,
    IntegrationAppStatusIn,
    IntegrationAppUpdateIn,
    IntegrationLogsOut,
    IntegrationMonitorOut,
    IntegrationOutcome,
    IntegrationRuntimeOut,
    runtime_out,
)
from app.schemas.integration_consumption import (
    ConsumptionDetailOut,
    ConsumptionFailIn,
    ConsumptionFilter,
    ConsumptionMonitorFilter,
    ConsumptionMonitorOut,
    ConsumptionRecordOut,
    ConsumptionRecordsOut,
    ConsumptionRevisionIn,
    ConsumptionUpdateIn,
)
from app.services import integration_app_service as apps
from app.services import integration_consumption_monitor_service as consumption_monitoring
from app.services import integration_consumption_service as consumptions
from app.services import integration_monitor_service as monitoring


class IntegrationAdminRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request):
            try:
                return await original(request)
            except SQLAlchemyError as exc:
                if "Consumption" not in (self.operation_id or ""):
                    raise
                code = getattr(exc.orig, "sqlstate", None) if hasattr(exc, "orig") else None
                timeout = code in {"57014", "55P03"}
                raise AppError(
                    504 if timeout else 503,
                    "integration_timeout" if timeout else "integration_unavailable",
                    "error.integration_timeout" if timeout else "error.integration_unavailable",
                ) from None
            except RequestValidationError as exc:
                if "Consumption" in (self.operation_id or "") and not any(
                    e["loc"][0] == "path" for e in exc.errors()
                ):
                    known = set(ConsumptionFilter.model_fields) | {
                        "from",
                        "to",
                        "revision",
                        "note_code",
                        "error_code",
                        "change_page",
                    }
                    fields = sorted(
                        {
                            str(e["loc"][1])
                            if len(e["loc"]) > 1 and str(e["loc"][1]) in known
                            else "body"
                            for e in exc.errors()
                        }
                    )
                    raise AppError(422, "validation_error", "error.validation", fields) from None
                if self.operation_id == "adminIntegrationSaveRuntime":
                    raise invalid_runtime(exc.errors()) from None
                if self.operation_id in {
                    "adminIntegrationCreateApp",
                    "adminIntegrationUpdateApp",
                    "adminIntegrationSetAppStatus",
                    "adminIntegrationRotateSecret",
                } and not any(e["loc"][0] == "path" for e in exc.errors()):
                    fields = sorted({str(e["loc"][1]) for e in exc.errors() if len(e["loc"]) > 1})
                    raise apps.invalid_app(fields or ["grants"]) from None
                raise

        return handler


router = APIRouter(
    prefix="/api/v1/admin/integration",
    tags=["admin"],
    dependencies=[Depends(require_csrf_header)],
    route_class=IntegrationAdminRoute,
)
Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[AdminContext, Depends(get_admin)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("/apps", operation_id="adminIntegrationListApps", response_model=IntegrationAppsOut)
async def list_apps(admin: Admin, db: Db, settings: Config, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await apps.list_apps(db, settings, admin.account.id)


@router.post(
    "/apps",
    operation_id="adminIntegrationCreateApp",
    response_model=IntegrationAppOut,
    status_code=201,
)
async def create_app(
    body: IntegrationAppCreateIn, admin: Admin, db: Db, settings: Config, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    app = await apps.save_app(db, settings, body, admin.account.id)
    return await apps.app_out(db, settings, app, admin.account.id)


@router.get("/apps/{id}", operation_id="adminIntegrationGetApp", response_model=IntegrationAppOut)
async def get_app(id: PathId, admin: Admin, db: Db, settings: Config, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await apps.app_out(db, settings, await apps.get_app(db, id), admin.account.id)


@router.put(
    "/apps/{id}", operation_id="adminIntegrationUpdateApp", response_model=IntegrationAppOut
)
async def update_app(
    id: PathId,
    body: IntegrationAppUpdateIn,
    admin: Admin,
    db: Db,
    settings: Config,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    app = await apps.save_app(db, settings, body, admin.account.id, id)
    return await apps.app_out(db, settings, app, admin.account.id)


@router.post(
    "/apps/{id}/status",
    operation_id="adminIntegrationSetAppStatus",
    response_model=IntegrationAppOut,
)
async def set_app_status(
    id: PathId,
    body: IntegrationAppStatusIn,
    admin: Admin,
    db: Db,
    settings: Config,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    app = await apps.set_status(db, id, body.enabled, body.revision, admin.account.id)
    return await apps.app_out(db, settings, app, admin.account.id)


@router.post(
    "/apps/{id}/rotate",
    operation_id="adminIntegrationRotateSecret",
    response_model=IntegrationAppOut,
)
async def rotate_secret(
    id: PathId,
    body: IntegrationAppRotateIn,
    admin: Admin,
    db: Db,
    settings: Config,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    app = await apps.rotate_secret(db, settings, id, body, admin.account.id)
    return await apps.app_out(db, settings, app, admin.account.id)


@router.get("/logs", operation_id="adminIntegrationListLogs", response_model=IntegrationLogsOut)
async def list_logs(
    admin: Admin,
    db: Db,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    app_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    tenant_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    rule_code: Annotated[str | None, Query(max_length=16)] = None,
    outcome: IntegrationOutcome | None = None,
    status_code: Annotated[int | None, Query(ge=100, le=599)] = None,
    request_id: Annotated[str | None, Query(max_length=64)] = None,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
):
    return await monitoring.logs(
        db,
        monitoring.LogFilter(
            created_from=created_from,
            created_to=created_to,
            app_id=app_id,
            tenant_id=tenant_id,
            rule_code=rule_code,
            outcome=outcome,
            status_code=status_code,
            request_id=request_id,
            page=page,
            page_size=page_size,
        ),
    )


@router.get(
    "/monitor", operation_id="adminIntegrationMonitor", response_model=IntegrationMonitorOut
)
async def monitor(
    admin: Admin,
    db: Db,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
):
    return await monitoring.monitor(db, from_, to)


@router.get(
    "/settings/runtime",
    operation_id="adminIntegrationGetRuntime",
    response_model=IntegrationRuntimeOut,
)
async def get_runtime(admin: Admin, db: Db):
    return runtime_out(await load_integration_runtime(db))


@router.put(
    "/settings/runtime",
    operation_id="adminIntegrationSaveRuntime",
    response_model=IntegrationRuntimeOut,
)
async def put_runtime(body: IntegrationRuntime, admin: Admin, db: Db):
    return runtime_out(await save_integration_runtime(db, body, admin.account.id))


@router.get(
    "/consumptions",
    operation_id="adminIntegrationListConsumptions",
    response_model=ConsumptionRecordsOut,
)
async def list_consumptions(
    admin: Admin, db: Db, response: Response, filters: Annotated[ConsumptionFilter, Query()]
):
    response.headers["Cache-Control"] = "no-store"
    return await consumptions.list_records(db, filters)


@router.get(
    "/consumptions/{id}",
    operation_id="adminIntegrationGetConsumption",
    response_model=ConsumptionDetailOut,
)
async def get_consumption(
    id: UUID,
    admin: Admin,
    db: Db,
    settings: Config,
    response: Response,
    change_page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
):
    response.headers["Cache-Control"] = "no-store"
    return await consumptions.get_detail(db, settings, id, change_page)


@router.put(
    "/consumptions/{id}",
    operation_id="adminIntegrationUpdateConsumption",
    response_model=ConsumptionRecordOut,
)
async def update_consumption(
    id: UUID, body: ConsumptionUpdateIn, admin: Admin, db: Db, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await consumptions.update_record(db, id, body, admin.account.id)


@router.post(
    "/consumptions/{id}/fail",
    operation_id="adminIntegrationFailConsumption",
    response_model=ConsumptionRecordOut,
)
async def fail_consumption(
    id: UUID, body: ConsumptionFailIn, admin: Admin, db: Db, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await consumptions.admin_fail_record(db, id, body, admin.account.id)


@router.post(
    "/consumptions/{id}/delete",
    operation_id="adminIntegrationDeleteConsumption",
    response_model=ConsumptionRecordOut,
)
async def delete_consumption(
    id: UUID, body: ConsumptionRevisionIn, admin: Admin, db: Db, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await consumptions.delete_record(db, id, body.revision, admin.account.id)


@router.get(
    "/consumption-monitor",
    operation_id="adminIntegrationConsumptionMonitor",
    response_model=ConsumptionMonitorOut,
)
async def consumption_monitor(
    admin: Admin,
    db: Db,
    settings: Config,
    response: Response,
    filters: Annotated[ConsumptionMonitorFilter, Query()],
):
    response.headers["Cache-Control"] = "no-store"
    return await consumption_monitoring.monitor_consumptions(db, settings, filters)
