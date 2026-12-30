"""The overview, expense and sales dashboards (FR-REPORT-033..039). Amounts are strings with
two decimals, percentages strings with one; null = nothing to show or compare with."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Direction = Literal["SALES", "EXPENSE"]
DocType = Literal["INVOICE", "RECEIPT"]
Bucket = Literal["not_due", "d1_30", "d31_60", "d61_90", "d90_plus", "no_due_date"]


class RangeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    start: date = Field(alias="from")
    end: date = Field(alias="to")


class ComparedOut(RangeOut):
    value: str | None
    change_pct: str | None


class FigureOut(BaseModel):
    value: str
    previous: ComparedOut
    year_before: ComparedOut | None  # whole months only


class TrendOut(BaseModel):
    """January to December; `previous` is the year before, null without documents."""

    year: int
    values: list[str | None]
    previous: list[str | None] | None


class RankOut(BaseModel):
    counterparty: str  # the value of the `counterparty` filter
    name: str
    documents: int
    amount: str
    share_pct: str | None


class AgingOut(BaseModel):
    bucket: Bucket
    amount: str
    documents: int


class OwedOut(BaseModel):
    amount: str
    documents: int
    aging: list[AgingOut]


class SalesmanOut(BaseModel):
    salesman: str | None
    amount: str
    documents: int


class RowOut(BaseModel):
    job_id: str
    scan_job_ids: list[str]
    doc_type: DocType
    direction: Direction
    doc_no: str
    doc_date: date
    counterparty: str
    counterparty_name: str
    tax_id: str | None
    tax_id_from_directory: bool
    salesman: str | None
    due_date: date | None
    due_source: Literal["PRINTED", "DERIVED", "NONE"]
    payment_date: date | None
    paid_at_issue: bool
    base: str
    discount: str
    vat: str
    total: str
    paid: str
    unpaid: str
    status: Literal["UNPAID", "PARTIAL", "PAID"]
    owed_at_cutoff: str
    can_edit: bool  # the caller may record payments


class LatestOut(BaseModel):
    job_id: str
    doc_type: DocType
    direction: Literal["SALES", "EXPENSE", "UNKNOWN"]
    doc_no: str | None
    doc_date: date | None
    counterparty_name: str | None
    total_amount: str | None
    official_at: datetime


class PageOut(RangeOut):
    cutoff: date  # receivable and payable are counted on this day


class OverviewOut(PageOut):
    sales: FigureOut
    expense: FigureOut
    balance: FigureOut
    receivable: OwedOut
    payable: OwedOut
    vat_output: str
    vat_input: str
    vat_net: str
    trend: TrendOut
    top_customers: list[RankOut]
    top_suppliers: list[RankOut]
    invoices: int
    receipts: int
    latest: list[LatestOut]


class SideOut(PageOut):
    amount: FigureOut
    documents: int
    previous_documents: int
    trend: TrendOut
    ranking: list[RankOut]
    top1_share_pct: str | None
    top3_share_pct: str | None
    discount: str
    vat: str
    owed: OwedOut
    duplicate_groups: int
    duplicate_scans: int


class ExpenseOut(SideOut):
    discount_ranking: list[RankOut]
    due_soon: list[RowOut]


class SalesOut(SideOut):
    salesmen: list[SalesmanOut]
    overdue: list[RankOut]


class TotalsOut(BaseModel):
    documents: int
    base: str
    discount: str
    vat: str
    total: str
    paid: str
    unpaid: str
    owed_at_cutoff: str


class RowsOut(BaseModel):
    cutoff: date
    totals: TotalsOut
    page: int
    page_size: int
    items: list[RowOut]


class AttentionItemOut(BaseModel):
    job_id: str | None = None
    doc_type: DocType | None = None
    doc_no: str | None = None
    doc_date: date | None = None
    seller_name: str | None = None
    buyer_name: str | None = None
    issues: list[str] = []
    template_id: int | None = None
    template_name: str | None = None
    invoice_no: str | None = None
    counterparty_id: int | None = None
    counterparty_name: str | None = None
    can_edit: bool


class AttentionGroupOut(BaseModel):
    reason: Literal[
        "failed",
        "incomplete",
        "currency_not_thb",
        "direction_unknown",
        "counterparty_ambiguous",
        "template_unmapped",
        "invoice_not_found",
        "standalone_invoice_found",
        "payment_suggestion",
        "counterparty_no_tax_id",
    ]
    count: int
    items: list[AttentionItemOut]  # the first 100


class AttentionOut(BaseModel):
    count: int
    groups: list[AttentionGroupOut]
