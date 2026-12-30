"""The overview, expense and sales dashboards (FR-REPORT-024, 033..039). Every route needs an
organization on a plan with reports and 报表查看; the export also needs 导出."""

from datetime import date
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.dashboard import Filters, parse_month
from app.business.periods import Kind
from app.dependencies import get_db, get_tenant_context, require_csrf_header
from app.schemas.business_dashboard import (
    AttentionOut,
    Bucket,
    ExpenseOut,
    OverviewOut,
    RowsOut,
    SalesOut,
)
from app.services import business_dashboard_service as svc
from app.services.export_service import XLSX_MIME
from app.services.tenant_access import TenantContext

router = APIRouter(
    prefix="/api/v1/business-dashboards",
    tags=["business-dashboards"],
    dependencies=[Depends(require_csrf_header)],
)

Db = Annotated[AsyncSession, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]
View = Literal["overview", "expense", "sales"]
Text = Annotated[str | None, Query(max_length=500)]
Month = Annotated[
    str | None,
    Query(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$", description="Replaces from / to"),
]
Owed = Annotated[
    Bucket | None, Query(description="What is owed on the cut-off date, whatever the period")
]


def date_range(
    start: Annotated[date, Query(alias="from")], end: Annotated[date, Query(alias="to")]
) -> svc.Range:
    return svc.resolve_range(start, end)


def list_filters(
    counterparty: Text = None,
    salesman: Text = None,  # empty = documents without a salesman
    month: Month = None,
    duplicates: bool = False,
    aging: Owed = None,
    overdue: bool = False,
    due_soon: bool = False,
) -> Filters:
    return Filters(
        counterparty=counterparty,
        salesman=salesman,
        month=parse_month(month) if month else None,
        duplicates=duplicates,
        aging=aging,
        overdue=overdue,
        due_soon=due_soon,
    )


Range = Annotated[svc.Range, Depends(date_range)]
ListFilters = Annotated[Filters, Depends(list_filters)]


@router.get("/attention", operation_id="getDashboardAttention", response_model=AttentionOut)
async def attention(ctx: Tenant, db: Db) -> AttentionOut:
    return AttentionOut(**await svc.attention(db, ctx))


@router.get("/overview", operation_id="getOverviewDashboard", response_model=OverviewOut)
async def overview(ctx: Tenant, db: Db, r: Range, compare: Kind = "custom") -> OverviewOut:
    return OverviewOut(**await svc.page(db, ctx, "overview", r, compare))


@router.get("/expense", operation_id="getExpenseDashboard", response_model=ExpenseOut)
async def expense(ctx: Tenant, db: Db, r: Range, compare: Kind = "custom") -> ExpenseOut:
    return ExpenseOut(**await svc.page(db, ctx, "expense", r, compare))


@router.get("/sales", operation_id="getSalesDashboard", response_model=SalesOut)
async def sales(ctx: Tenant, db: Db, r: Range, compare: Kind = "custom") -> SalesOut:
    return SalesOut(**await svc.page(db, ctx, "sales", r, compare))


@router.get("/{view}/documents", operation_id="listDashboardDocuments", response_model=RowsOut)
async def documents(
    view: View,
    ctx: Tenant,
    db: Db,
    r: Range,
    filters: ListFilters,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> RowsOut:
    return RowsOut(**await svc.documents(db, ctx, view, r, filters, page, page_size))


@router.get("/{view}/export", operation_id="exportDashboardDocuments", response_class=Response)
async def export(
    view: View,
    ctx: Tenant,
    db: Db,
    r: Range,
    filters: ListFilters,
    language: Literal["en", "th", "zh"] = "en",
) -> Response:
    data, name = await svc.export(db, ctx, view, r, filters, language)
    return Response(
        data,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "private, no-store",
        },
    )
