"""The documents behind the dashboards (FR-REPORT-024, 025, 027, 028, 038).

One statement returns every counted paper of an organization once, with its payments; every
figure, list and export is computed from these rows, so they always agree. Payments and
what a person decided belong to the paper: they are gathered over all its scans, also those
the caller may not see. Which scan counts is decided among the scans the caller may see."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import cache

from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.business.payment import Standing, standing
from app.models import BusinessDocument
from app.repositories.report_query import QueryTimeout, is_timeout
from app.services.business_document_service import issuer_key

TIMEOUT_MS = 10_000


@dataclass(frozen=True)
class Doc:
    job_id: str
    owner_id: int | None
    scan_job_ids: list[str]
    doc_type: str
    direction: str
    doc_no: str
    doc_no_key: str
    doc_date: date
    issuer: str
    party_id: int | None
    party_name: str
    tax_id: str | None
    tax_id_from_directory: bool
    salesman: str | None
    base: Decimal
    discount: Decimal
    vat: Decimal
    total: Decimal
    paid_at_issue: bool
    official_at: datetime
    now: Standing  # with every payment recorded so far
    asof: Standing  # with the payments up to the cut-off date

    @property
    def party_key(self) -> str:
        """Suppliers and customers are merged by the directory (FR-REPORT-043)."""
        if self.party_id is not None:
            return str(self.party_id)
        return "n:" + "".join(self.party_name.split()).casefold()


# A paper = same type, direction, issuer and number; a document without a number is alone.
# `seen` = the scans the caller may see that can count; rn = 1 is the one that does.
SCANS = """
with d as (
  select b.*, {issuer} as issuer,
    case when b.doc_no_key is null or b.doc_type is null then b.job_id end as solo
  from saiflow_v3.business_documents b
  where b.tenant_id = :tenant
), paid as (
  select p.document_job_id, sum(p.amount) as amount, max(p.paid_on) as last_on,
    sum(p.amount) filter (where p.paid_on <= :cutoff) as amount_asof,
    max(p.paid_on) filter (where p.paid_on <= :cutoff) as last_asof
  from saiflow_v3.document_payments p
  where p.tenant_id = :tenant
  group by p.document_job_id
), g as (
  select d.*, j.created_by_user_id as owner_id,
    coalesce(sum(paid.amount) over w, 0) as paid_amount,
    max(paid.last_on) over w as last_on,
    coalesce(sum(paid.amount_asof) over w, 0) as paid_asof,
    max(paid.last_asof) over w as last_asof,
    array_agg(d.job_id) over w as all_job_ids,
    bool_or(d.unpaid_manual) over w as unpaid,
    bool_or(d.receipt_standalone) over w as standalone
  from d
  join saiflow_v3.ocr_jobs j on j.id = d.job_id
  left join paid on paid.document_job_id = d.job_id
  window w as (partition by d.doc_type, d.direction, d.issuer, d.doc_no_key, d.solo)
), seen as (
  select g.*,
    row_number() over (
      partition by doc_type, direction, issuer, doc_no_key, solo
      order by official_at desc, job_id desc
    ) as rn,
    array_agg(job_id) over (
      partition by doc_type, direction, issuer, doc_no_key, solo
      order by official_at desc, job_id desc
      rows between unbounded preceding and unbounded following
    ) as scan_job_ids
  from g
  where g.state = 'OK' and g.direction <> 'UNKNOWN'
    and (cast(:submitter as bigint) is null or g.owner_id = :submitter)
)
"""

COUNTED = """
select s.job_id, s.owner_id, s.scan_job_ids, s.doc_type, s.direction, s.doc_no, s.doc_no_key,
  s.doc_date,
  s.issuer, s.counterparty_id, s.salesman, s.base_amount, s.discount_amount, s.vat_amount,
  s.total_amount, s.due_date, s.due_source, s.paid_at_issue, s.official_at, s.unpaid,
  s.paid_amount, s.last_on, s.paid_asof, s.last_asof,
  case s.direction when 'SALES' then s.buyer_name else s.seller_name end as printed_name,
  case s.direction when 'SALES' then s.buyer_tax_id else s.seller_tax_id end as printed_tax_id,
  c.name as party, c.tax_id as party_tax_id
from seen s
left join saiflow_v3.counterparties c on c.id = s.counterparty_id
where s.rn = 1
  and (
    s.doc_type = 'INVOICE' or s.standalone
    or not exists (
      select 1 from saiflow_v3.receipt_invoice_links l
      where l.receipt_job_id = any(s.all_job_ids)
    )
  )
"""

# invoice numbers of receipts nobody decided on yet, on any scan of the receipt
OPEN_LINKS = """
select s.job_id, s.direction, s.issuer, s.standalone, s.owner_id, s.doc_no, s.doc_date,
  s.seller_name, s.buyer_name, s.total_amount, l.invoice_no, l.invoice_no_key,
  coalesce((
    select sum(p.amount) from saiflow_v3.document_payments p
    where p.receipt_job_id = any(s.all_job_ids)
  ), 0) as used
from seen s
cross join lateral (
  select distinct on (x.invoice_no_key) x.invoice_no_key, x.invoice_no
  from saiflow_v3.receipt_invoice_links x
  where x.receipt_job_id = any(s.all_job_ids)
  order by x.invoice_no_key, x.receipt_job_id
) l
where s.rn = 1 and s.doc_type = 'RECEIPT'
  and not exists (
    select 1 from saiflow_v3.receipt_invoice_links o
    where o.receipt_job_id = any(s.all_job_ids) and o.invoice_no_key = l.invoice_no_key
      and o.status <> 'SUGGESTED'
  )
order by s.doc_date desc, s.job_id, l.invoice_no_key
"""

PROBLEMS = """
select x.reason, b.job_id, b.doc_type, b.doc_no, b.doc_date, b.seller_name, b.buyer_name,
  b.issues, b.template_id, null as template_name, j.created_by_user_id as owner_id,
  b.official_at
from saiflow_v3.business_documents b
join saiflow_v3.ocr_jobs j on j.id = b.job_id
cross join lateral (values
  ('failed', b.state = 'FAILED'),
  ('incomplete', b.state = 'INCOMPLETE' and b.issues <> array['currency_not_thb']),
  ('currency_not_thb', b.state = 'INCOMPLETE' and 'currency_not_thb' = any(b.issues)),
  ('direction_unknown', b.state = 'OK' and b.direction = 'UNKNOWN'),
  ('counterparty_ambiguous', b.state = 'OK' and 'counterparty_ambiguous' = any(b.issues))
) as x (reason, hit)
where b.tenant_id = :tenant and x.hit
  and (cast(:submitter as bigint) is null or j.created_by_user_id = :submitter)
union all
select 'template_unmapped', j.id, null, null, null, null, null, null, t.id, v.name,
  j.created_by_user_id, j.official_at
from saiflow_v3.ocr_jobs j
join saiflow_v3.result_versions r on r.id = j.confirmed_version_id
join saiflow_v3.template_mappings m on m.id = r.mapping_id
join saiflow_v3.document_templates t on t.id = m.template_id
left join saiflow_v3.document_template_versions v on v.id = t.current_version_id
left join saiflow_v3.template_report_mappings k
  on k.template_id = t.id and k.status = 'CONFIRMED'
where j.tenant_id = :tenant and j.official_at is not null and k.template_id is null
  and not exists (select 1 from saiflow_v3.business_documents b where b.job_id = j.id)
  and (cast(:submitter as bigint) is null or j.created_by_user_id = :submitter)
union all
-- official, but never summarized (from before the dashboards) or by an older mapping
select 'failed', j.id, b.doc_type, b.doc_no, b.doc_date, b.seller_name, b.buyer_name, null,
  k.template_id, null, j.created_by_user_id, j.official_at
from saiflow_v3.ocr_jobs j
join saiflow_v3.result_versions r on r.id = j.confirmed_version_id
join saiflow_v3.template_mappings m on m.id = r.mapping_id
join saiflow_v3.template_report_mappings k
  on k.template_id = m.template_id and k.status = 'CONFIRMED'
left join saiflow_v3.business_documents b on b.job_id = j.id
where j.tenant_id = :tenant and j.official_at is not null
  and case when b.job_id is null then k.doc_type <> 'NONE'
    else b.state <> 'FAILED' and b.mapping_revision is distinct from k.revision end
  and (cast(:submitter as bigint) is null or j.created_by_user_id = :submitter)
order by official_at desc, job_id
"""

LATEST = """
select b.job_id, b.doc_type, b.direction, b.doc_no, b.doc_date, b.total_amount, b.official_at,
  coalesce(c.name, case b.direction when 'SALES' then b.buyer_name
    when 'EXPENSE' then b.seller_name end) as counterparty_name
from saiflow_v3.business_documents b
join saiflow_v3.ocr_jobs j on j.id = b.job_id
left join saiflow_v3.counterparties c on c.id = b.counterparty_id
where b.tenant_id = :tenant and b.doc_type is not null and b.state <> 'EXCLUDED'
  and (cast(:submitter as bigint) is null or j.created_by_user_id = :submitter)
order by b.official_at desc, b.job_id desc
limit :top
"""


@cache
def _scans_sql() -> str:
    """SCANS with the one definition of the issuer (business_document_service)."""
    compiled = issuer_key(aliased(BusinessDocument, name="b")).compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )
    return SCANS.replace("{issuer}", str(compiled).replace("%%", "%"))


async def snapshot(db: AsyncSession) -> None:
    """Everything read next comes from one moment, without writing, under a time limit. The
    caller ends the transaction."""
    await db.rollback()
    await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    await db.execute(
        text("SELECT set_config('statement_timeout', :v, true)"), {"v": f"{TIMEOUT_MS}ms"}
    )


async def rows(db: AsyncSession, sql: str, params: dict) -> Sequence:
    try:
        return (await db.execute(text(sql), params)).all()
    except DBAPIError as exc:
        await db.rollback()
        if is_timeout(exc):
            raise QueryTimeout() from exc
        raise


def _doc(r) -> Doc:
    common = {
        "total": r.total_amount,
        "doc_date": r.doc_date,
        "due_date": r.due_date,
        "due_source": r.due_source,
        "paid_at_issue": r.paid_at_issue,
    }
    return Doc(
        job_id=r.job_id,
        owner_id=r.owner_id,
        scan_job_ids=r.scan_job_ids,
        doc_type=r.doc_type,
        direction=r.direction,
        doc_no=r.doc_no,
        doc_no_key=r.doc_no_key,
        doc_date=r.doc_date,
        issuer=r.issuer,
        party_id=r.counterparty_id,
        party_name=r.party or r.printed_name,
        tax_id=r.printed_tax_id or r.party_tax_id,
        tax_id_from_directory=r.printed_tax_id is None and r.party_tax_id is not None,
        salesman=" ".join((r.salesman or "").split()) or None,
        base=r.base_amount,
        discount=r.discount_amount or Decimal("0.00"),
        vat=r.vat_amount or Decimal("0.00"),
        total=r.total_amount,
        paid_at_issue=r.paid_at_issue,
        official_at=r.official_at,
        now=standing(**common, unpaid_manual=r.unpaid, paid=r.paid_amount, last_paid_on=r.last_on),
        # any payment, even after the cut-off, tells that it was not paid at issue
        asof=standing(
            **common,
            unpaid_manual=r.unpaid or r.last_on is not None,
            paid=r.paid_asof,
            last_paid_on=r.last_asof,
        ),
    )


async def counted(
    db: AsyncSession, tenant_id: int, submitter: int | None, cutoff: date
) -> list[Doc]:
    params = {"tenant": tenant_id, "submitter": submitter, "cutoff": cutoff}
    found = await rows(db, _scans_sql() + COUNTED, params)
    # in a thread: a large organization must not hold up the requests of others
    return await asyncio.to_thread(lambda: [_doc(r) for r in found])


async def open_links(db: AsyncSession, tenant_id: int, submitter: int | None) -> Sequence:
    params = {"tenant": tenant_id, "submitter": submitter, "cutoff": date.max}
    return await rows(db, _scans_sql() + OPEN_LINKS, params)


async def problems(db: AsyncSession, tenant_id: int, submitter: int | None) -> Sequence:
    return await rows(db, PROBLEMS, {"tenant": tenant_id, "submitter": submitter})


async def latest(db: AsyncSession, tenant_id: int, submitter: int | None, top: int) -> list[dict]:
    found = await rows(db, LATEST, {"tenant": tenant_id, "submitter": submitter, "top": top})
    return [
        dict(r._mapping)
        | {"total_amount": None if r.total_amount is None else f"{r.total_amount:.2f}"}
        for r in found
    ]
