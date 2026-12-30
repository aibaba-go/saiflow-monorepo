"""The counterparty directory: suppliers and customers with their tax IDs (FR-REPORT-042)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import (
    BIGINT_MAX,
    PathId,
    get_db,
    get_tenant_context,
    require_csrf_header,
)
from app.services import counterparty_directory_service as svc
from app.services.tenant_access import TenantContext

router = APIRouter(
    prefix="/api/v1/counterparties",
    tags=["counterparties"],
    dependencies=[Depends(require_csrf_header)],
)

Db = Annotated[AsyncSession, Depends(get_db)]
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]


class CounterpartyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    tax_id: str | None = None
    is_supplier: bool = False
    is_customer: bool = False
    other_names: list[str] = Field(default=[], max_length=200)
    # further numbers its documents carry; left out = keep them
    other_tax_ids: list[str] | None = Field(default=None, max_length=50)

    def entry(self) -> svc.Entry:
        return svc.Entry(**self.model_dump())


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: int = Field(gt=0, le=BIGINT_MAX)  # disappears


class CounterpartyOut(BaseModel):
    id: int
    name: str
    tax_id: str | None
    other_tax_ids: list[str]
    is_supplier: bool
    is_customer: bool
    other_names: list[str]
    documents: int  # 0 = can be deleted


class CounterpartiesOut(BaseModel):
    total: int
    page: int
    page_size: int
    can_edit: bool
    items: list[CounterpartyOut]


@router.get("", operation_id="listCounterparties", response_model=CounterpartiesOut)
async def listing(
    ctx: Tenant,
    db: Db,
    q: Annotated[str, Query(max_length=300)] = "",
    role: Literal["supplier", "customer"] | None = None,
    without_tax_id: bool = False,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> CounterpartiesOut:
    found = await svc.listing(
        db, ctx, q=q, role=role, without_tax_id=without_tax_id, page=page, page_size=page_size
    )
    return CounterpartiesOut(**found)


@router.post("", operation_id="createCounterparty", status_code=201, response_model=CounterpartyOut)
async def create(req: CounterpartyIn, ctx: Tenant, db: Db) -> CounterpartyOut:
    return CounterpartyOut(**await svc.create(db, ctx, req.entry()))


@router.put("/{counterparty_id}", operation_id="updateCounterparty", response_model=CounterpartyOut)
async def save(
    counterparty_id: PathId, req: CounterpartyIn, ctx: Tenant, db: Db
) -> CounterpartyOut:
    return CounterpartyOut(**await svc.save(db, ctx, counterparty_id, req.entry()))


@router.delete("/{counterparty_id}", operation_id="deleteCounterparty", status_code=204)
async def remove(counterparty_id: PathId, ctx: Tenant, db: Db) -> Response:
    await svc.remove(db, ctx, counterparty_id)
    return Response(status_code=204)


@router.post(
    "/{counterparty_id}/merge", operation_id="mergeCounterparty", response_model=CounterpartyOut
)
async def merge(counterparty_id: PathId, req: MergeIn, ctx: Tenant, db: Db) -> CounterpartyOut:
    return CounterpartyOut(**await svc.merge(db, ctx, counterparty_id, req.source_id))
