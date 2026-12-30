"""The overview, expense and sales dashboards, their document lists, what needs attention and
the Excel export (FR-REPORT-024, 033..039). A member without 数据浏览 gets everything from
their own documents only."""

import asyncio
import io
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from openpyxl import Workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_time import bangkok_date
from app.business import dashboard as calc
from app.business import periods
from app.business.dashboard import Filters, money
from app.business.direction import EXPENSE, SALES
from app.business.periods import Period
from app.clock import utcnow
from app.errors import AppError
from app.ocr.xlsx import put
from app.permissions import Permission
from app.repositories import business_query
from app.repositories.business_query import Doc
from app.repositories.report_query import QueryTimeout
from app.services import audit_service, report_service
from app.services.audit_service import AuditEvent
from app.services.tenant_access import TenantContext, submitter_scope

LATEST = 5
ATTENTION_LIMIT = 100
MAX_YEARS = 5


@dataclass(frozen=True)
class Range:
    period: Period
    cutoff: date  # what is owed is counted on this day


def resolve_range(start: date, end: date) -> Range:
    if start > end or start.year < 2000 or end.year > 2100:
        raise AppError(422, "validation_error", "error.validation", ["from", "to"])
    if end.year - start.year > MAX_YEARS:
        raise AppError(422, "validation_error", "error.validation", ["from"])
    return Range(Period(start, end), min(end, bangkok_date(utcnow())))


async def _read[T](
    db: AsyncSession, ctx: TenantContext, needs: tuple[str, ...], run: Callable[[], Awaitable[T]]
) -> T:
    await report_service.require(db, ctx, *needs)
    try:
        await business_query.snapshot(db)
        out = await run()
    except QueryTimeout:
        raise AppError(503, "query_timeout", "error.query_timeout") from None
    await db.rollback()
    return out


def _of(view: str, docs: list[Doc]) -> list[Doc]:
    if view == "overview":
        return docs
    return calc.side(docs, SALES if view == "sales" else EXPENSE)


def row(ctx: TenantContext, d: Doc) -> dict:
    return {
        "job_id": d.job_id,
        "scan_job_ids": d.scan_job_ids,
        "doc_type": d.doc_type,
        "direction": d.direction,
        "doc_no": d.doc_no,
        "doc_date": d.doc_date,
        "counterparty": d.party_key,
        "counterparty_name": d.party_name,
        "tax_id": d.tax_id,
        "tax_id_from_directory": d.tax_id_from_directory,
        "salesman": d.salesman,
        "due_date": d.now.due_date,
        "due_source": d.now.due_source,
        "payment_date": d.now.paid_on,
        "paid_at_issue": d.paid_at_issue,
        "base": money(d.base),
        "discount": money(d.discount),
        "vat": money(d.vat),
        "total": money(d.total),
        "paid": money(d.now.paid),
        "unpaid": money(d.now.unpaid),
        "status": d.now.status,
        "owed_at_cutoff": money(d.asof.unpaid),
        "can_edit": _can_edit(ctx, d.owner_id),
    }


async def page(
    db: AsyncSession, ctx: TenantContext, view: str, r: Range, kind: periods.Kind
) -> dict:
    before, yoy = periods.compared(r.period, kind)

    async def run() -> dict:
        scope = submitter_scope(ctx)
        docs = await business_query.counted(db, ctx.tenant_id, scope, r.cutoff)
        build = {
            "overview": calc.overview_page,
            "expense": calc.expense_page,
            "sales": calc.sales_page,
        }[view]
        out = await asyncio.to_thread(build, docs, r.period, r.cutoff, before, yoy)
        if view == "overview":
            out["latest"] = await business_query.latest(db, ctx.tenant_id, scope, LATEST)
        if view == "expense":
            out["due_soon"] = [row(ctx, d) for d in out["due_soon"]]
        return out

    out = await _read(db, ctx, ("view",), run)
    return {"from": r.period.start, "to": r.period.end, "cutoff": r.cutoff, **out}


async def documents(
    db: AsyncSession,
    ctx: TenantContext,
    view: str,
    r: Range,
    filters: Filters,
    page_no: int,
    page_size: int,
) -> dict:
    async def run() -> list[Doc]:
        return await business_query.counted(db, ctx.tenant_id, submitter_scope(ctx), r.cutoff)

    docs = await _read(db, ctx, ("view",), run)
    found = await asyncio.to_thread(calc.select, _of(view, docs), r.period, r.cutoff, filters)
    start = (page_no - 1) * page_size
    return {
        "cutoff": r.cutoff,
        "totals": calc.totals(found),
        "page": page_no,
        "page_size": page_size,
        "items": [row(ctx, d) for d in found[start : start + page_size]],
    }


# ---------------------------------------------------------------- export

_PAID_ON = {
    "sales": ("Payment Received Date", "วันที่รับชำระ", "收款日期"),
    "expense": ("Payment Date", "วันที่ชำระ", "付款日期"),
    "overview": ("Payment Date", "วันที่ชำระ", "付款日期"),
}
_COLUMNS: list[tuple[str, tuple[str, str, str]]] = [
    ("doc_no", ("Document No.", "เลขที่เอกสาร", "单据号")),
    ("doc_type", ("Type", "ประเภท", "类型")),
    ("direction", ("Direction", "ทิศทาง", "方向")),
    ("counterparty_name", ("Counterparty", "คู่ค้า", "往来方")),
    ("tax_id", ("Tax ID", "เลขประจำตัวผู้เสียภาษี", "税号")),
    ("doc_date", ("Document Date", "วันที่เอกสาร", "单据日期")),
    ("due_date", ("Payment Due Date", "วันครบกำหนดชำระ", "付款到期日")),
    ("payment_date", ("", "", "")),
    ("base", ("Amount before VAT", "มูลค่าก่อนภาษี", "不含 VAT 金额")),
    ("discount", ("Discount", "ส่วนลด", "折扣")),
    ("vat", ("VAT", "ภาษีมูลค่าเพิ่ม", "VAT")),
    ("total", ("Total", "ยอดรวม", "合计")),
    ("paid", ("Paid", "ชำระแล้ว", "已付金额")),
    ("unpaid", ("Unpaid amount", "ยอดค้างชำระ", "未付金额")),
    ("status", ("Payment status", "สถานะการชำระ", "付款状态")),
]
_WORDS = {
    "INVOICE": ("Invoice", "ใบแจ้งหนี้", "发票"),
    "RECEIPT": ("Receipt", "ใบเสร็จรับเงิน", "收据"),
    "SALES": ("Sales", "ขาย", "销售"),
    "EXPENSE": ("Expense", "ค่าใช้จ่าย", "支出"),
    "UNPAID": ("Unpaid", "ยังไม่ชำระ", "未付款"),
    "PARTIAL": ("Partially paid", "ชำระบางส่วน", "部分付款"),
    "PAID": ("Paid", "ชำระแล้ว", "已付款"),
}
LANGUAGES = ("en", "th", "zh")
_TITLES = {
    "overview": ("Overview", "ภาพรวม", "总览"),
    "expense": ("Expense", "ค่าใช้จ่าย", "支出"),
    "sales": ("Sales", "ขาย", "销售"),
}


def workbook(view: str, docs: list[Doc], language: str) -> bytes:
    """One header row and one row per document. Amounts and dates are real numbers and
    dates; text is never read as a formula."""
    lang = LANGUAGES.index(language)
    wb = Workbook()
    ws = wb.active
    ws.title = _TITLES[view][lang]
    for col, (key, names) in enumerate(_COLUMNS, 1):
        title = (_PAID_ON[view] if key == "payment_date" else names)[lang]
        put(ws, 1, col, title, bold=True, fill=True)
        ws.column_dimensions[ws.cell(1, col).column_letter].width = 18
    ws.freeze_panes = "A2"
    for line, d in enumerate(docs, 2):
        values = {
            "doc_no": d.doc_no,
            "doc_type": _WORDS[d.doc_type][lang],
            "direction": _WORDS[d.direction][lang],
            "counterparty_name": d.party_name,
            "tax_id": d.tax_id,
            "doc_date": d.doc_date,
            "due_date": d.now.due_date,
            "payment_date": d.now.paid_on,
            "base": d.base,
            "discount": d.discount,
            "vat": d.vat,
            "total": d.total,
            "paid": d.now.paid,
            "unpaid": d.now.unpaid,
            "status": _WORDS[d.now.status][lang],
        }
        for col, (key, _) in enumerate(_COLUMNS, 1):
            value = values[key]
            if value is None:
                continue
            if isinstance(value, str):
                put(ws, line, col, value)
                continue
            cell = ws.cell(line, col, value)
            cell.number_format = "yyyy-mm-dd" if isinstance(value, date) else "#,##0.00"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def export(
    db: AsyncSession, ctx: TenantContext, view: str, r: Range, filters: Filters, language: str
) -> tuple[bytes, str]:
    async def run() -> list[Doc]:
        return await business_query.counted(db, ctx.tenant_id, submitter_scope(ctx), r.cutoff)

    docs = await _read(db, ctx, ("view", "export"), run)

    def build() -> bytes:
        return workbook(view, calc.select(_of(view, docs), r.period, r.cutoff, filters), language)

    data = await asyncio.to_thread(build)
    span = f"{r.period.start}..{r.period.end}"
    scope = "all" if submitter_scope(ctx) is None else "own"
    await audit_service.record(
        db,
        AuditEvent(
            "user",
            str(ctx.user_id),
            "dashboard.export",
            "dashboard",
            f"{ctx.tenant_id}/{view}/{span}/scope={scope}",
            "success",
        ),
    )
    await db.commit()
    return data, f"saiflow-{view}-{r.period.start}-{r.period.end}.xlsx"


# ---------------------------------------------------------------- attention


async def attention(db: AsyncSession, ctx: TenantContext) -> dict:
    """What people still have to decide or complete, over all periods (FR-REPORT-038)."""
    scope, today = submitter_scope(ctx), bangkok_date(utcnow())

    async def run() -> dict:
        found: dict[str, list[dict]] = {}
        for r in await business_query.problems(db, ctx.tenant_id, scope):
            item = {
                "job_id": r.job_id,
                "doc_type": r.doc_type,
                "doc_no": r.doc_no,
                "doc_date": r.doc_date,
                "seller_name": r.seller_name,
                "buyer_name": r.buyer_name,
                "issues": list(r.issues or []),
                "template_id": r.template_id,
                "template_name": r.template_name,
                "can_edit": _can_edit(ctx, r.owner_id),
            }
            found.setdefault(r.reason, []).append(item)

        docs = await business_query.counted(db, ctx.tenant_id, scope, today)
        invoices = docs
        if scope is not None:  # an invoice a colleague scanned is not missing
            invoices = await business_query.counted(db, ctx.tenant_id, None, today)
        by_no = {
            (d.direction, d.issuer, d.doc_no_key): d for d in invoices if d.doc_type == "INVOICE"
        }
        for link in await business_query.open_links(db, ctx.tenant_id, scope):
            invoice = by_no.get((link.direction, link.issuer, link.invoice_no_key))
            if link.standalone:
                reason = None if invoice is None else "standalone_invoice_found"
            elif invoice is None:
                reason = "invoice_not_found"
            elif invoice.now.settled or invoice.now.unpaid == 0 or link.used >= link.total_amount:
                reason = None
            else:
                reason = "payment_suggestion"
            if reason is None:
                continue
            found.setdefault(reason, []).append(
                {
                    "job_id": link.job_id,
                    "doc_type": "RECEIPT",
                    "doc_no": link.doc_no,
                    "doc_date": link.doc_date,
                    "seller_name": link.seller_name,
                    "buyer_name": link.buyer_name,
                    "invoice_no": link.invoice_no,
                    "can_edit": _can_edit(ctx, link.owner_id),
                }
            )
        parties: dict[int, dict] = {}
        for d in docs:
            if d.party_id is not None and d.tax_id is None:
                parties.setdefault(
                    d.party_id,
                    {
                        "counterparty_id": d.party_id,
                        "counterparty_name": d.party_name,
                        "can_edit": ctx.has(Permission.DATA_BROWSE)
                        and ctx.has(Permission.VERIFY_OTHERS),
                    },
                )
        if parties:
            found["counterparty_no_tax_id"] = list(parties.values())
        return found

    found = await _read(db, ctx, ("view",), run)
    groups = [
        {"reason": reason, "count": len(items), "items": items[:ATTENTION_LIMIT]}
        for reason, items in found.items()
    ]
    return {"count": sum(len(items) for items in found.values()), "groups": groups}


def _can_edit(ctx: TenantContext, owner_id: int | None) -> bool:
    mine = owner_id == ctx.user_id
    return ctx.has(Permission.VERIFY_OWN if mine else Permission.VERIFY_OTHERS)
