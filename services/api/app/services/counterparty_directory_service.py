"""Maintaining the suppliers and customers of an organization (FR-REPORT-042). Reading needs
the dashboards and 数据浏览; changing also needs 核验他人单据. After a change the documents
it concerns find their counterparty again. The operation log has IDs only."""

import re
from dataclasses import dataclass, field, replace

from sqlalchemy import any_, case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.direction import SALES
from app.business.project import name_key
from app.clock import utcnow
from app.errors import AppError
from app.models import BusinessDocument, Counterparty, CounterpartyName
from app.permissions import Permission
from app.services import (
    audit_service,
    business_document_service,
    counterparty_service,
    report_service,
)
from app.services.audit_service import AuditEvent
from app.services.tenant_access import TenantContext, not_found

TAX_ID = re.compile(r"[0-9]{13}")


@dataclass(frozen=True)
class Entry:
    name: str
    tax_id: str | None
    is_supplier: bool
    is_customer: bool
    other_names: list[str] = field(default_factory=list)
    other_tax_ids: list[str] | None = None  # None = keep them


def _denied() -> AppError:
    return AppError(403, "permission_denied", "error.permission_denied")


def _invalid(*fields: str) -> AppError:
    return AppError(422, "validation_error", "error.validation", list(fields))


def can_edit(ctx: TenantContext) -> bool:
    return ctx.has(Permission.DATA_BROWSE) and ctx.has(Permission.VERIFY_OTHERS)


async def _require(db: AsyncSession, ctx: TenantContext, *, edit: bool) -> None:
    await report_service.require(db, ctx, "view")
    if not ctx.has(Permission.DATA_BROWSE) or (edit and not can_edit(ctx)):
        raise _denied()


async def _audit(db: AsyncSession, ctx: TenantContext, action: str, target: str) -> None:
    await audit_service.record(
        db,
        AuditEvent(
            "user", str(ctx.user_id), f"counterparty.{action}", "counterparty", target, "success"
        ),
    )


# ---------------------------------------------------------------- reading


async def _out(db: AsyncSession, parties: list[Counterparty]) -> list[dict]:
    ids = [p.id for p in parties]
    names: dict[int, list[CounterpartyName]] = {}
    for n in await db.scalars(
        select(CounterpartyName)
        .where(CounterpartyName.counterparty_id.in_(ids))
        .order_by(CounterpartyName.name)
        .execution_options(populate_existing=True)
    ):
        names.setdefault(n.counterparty_id, []).append(n)
    used = dict(
        (
            await db.execute(
                select(BusinessDocument.counterparty_id, func.count())
                .where(BusinessDocument.counterparty_id.in_(ids))
                .group_by(BusinessDocument.counterparty_id)
            )
        ).all()
    )
    return [
        {
            "id": p.id,
            "name": p.name,
            "tax_id": p.tax_id,
            "other_tax_ids": p.other_tax_ids,
            "is_supplier": p.is_supplier,
            "is_customer": p.is_customer,
            "other_names": [n.name for n in names.get(p.id, []) if n.name_key != name_key(p.name)],
            "documents": used.get(p.id, 0),
        }
        for p in parties
    ]


async def listing(
    db: AsyncSession,
    ctx: TenantContext,
    *,
    q: str,
    role: str | None,
    without_tax_id: bool,
    page: int,
    page_size: int,
) -> dict:
    await _require(db, ctx, edit=False)
    where = [Counterparty.tenant_id == ctx.tenant_id]
    if key := name_key(q):
        named = select(CounterpartyName.counterparty_id).where(
            CounterpartyName.tenant_id == ctx.tenant_id,
            CounterpartyName.name_key.contains(key, autoescape=True),
        )
        where.append(
            or_(Counterparty.id.in_(named), Counterparty.tax_id.contains(key, autoescape=True))
        )
    if role is not None:
        where.append(Counterparty.is_supplier if role == "supplier" else Counterparty.is_customer)
    if without_tax_id:
        where.append(Counterparty.tax_id.is_(None))
    total = await db.scalar(select(func.count()).select_from(Counterparty).where(*where))
    found = await db.scalars(
        select(Counterparty)
        .where(*where)
        .order_by(func.lower(Counterparty.name), Counterparty.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "total": total or 0,
        "page": page,
        "page_size": page_size,
        "can_edit": can_edit(ctx),
        "items": await _out(db, list(found)),
    }


# ---------------------------------------------------------------- changing


async def _begin(db: AsyncSession, ctx: TenantContext) -> None:
    await _require(db, ctx, edit=True)
    await counterparty_service.lock(db, ctx.tenant_id)


async def _one(db: AsyncSession, ctx: TenantContext, party_id: int) -> Counterparty:
    party = await db.scalar(
        select(Counterparty)
        .where(Counterparty.id == party_id, Counterparty.tenant_id == ctx.tenant_id)
        .execution_options(populate_existing=True)
    )
    if party is None:
        raise not_found()
    return party


def _clean(entry: Entry) -> Entry:
    bad = []
    name = " ".join(entry.name.split())
    if not name_key(name) or len(name) > 300:
        bad.append("name")
    tax_id = (entry.tax_id or "").strip() or None
    if tax_id is not None and not TAX_ID.fullmatch(tax_id):
        bad.append("tax_id")
    if not (entry.is_supplier or entry.is_customer):
        bad.append("is_supplier")
    others = {name_key(n): " ".join(n.split()) for n in entry.other_names if name_key(n)}
    others.pop(name_key(name), None)
    if any(len(n) > 300 for n in others.values()):
        bad.append("other_names")
    extra = entry.other_tax_ids
    if extra is not None:
        extra = list(dict.fromkeys(t.strip() for t in extra if t.strip() != tax_id))
        if any(not TAX_ID.fullmatch(t) for t in extra):
            bad.append("other_tax_ids")
    if bad:
        raise _invalid(*bad)
    return Entry(name, tax_id, entry.is_supplier, entry.is_customer, list(others.values()), extra)


async def _claim_tax_ids(
    db: AsyncSession, ctx: TenantContext, entry: Entry, party_id: int | None
) -> None:
    """The main tax ID belongs to one entry only; naming it here takes it off the further
    numbers of others. A further number must not be anybody's main one."""
    others = [Counterparty.tenant_id == ctx.tenant_id]
    if party_id is not None:
        others.append(Counterparty.id != party_id)
    for field_name, numbers in (
        ("tax_id", [entry.tax_id] if entry.tax_id else []),
        ("other_tax_ids", entry.other_tax_ids or []),
    ):
        taken = (
            await db.execute(
                select(Counterparty.id, Counterparty.name)
                .where(*others, Counterparty.tax_id.in_(numbers))
                .limit(1)
            )
        ).one_or_none()
        if taken is not None:
            raise AppError(
                409,
                "counterparty_tax_id_taken",
                "error.counterparty_tax_id_taken",
                [field_name],
                details={"counterparty_id": taken.id, "name": taken.name},
            )
        for number in numbers:
            await db.execute(
                update(Counterparty)
                .where(*others, any_(Counterparty.other_tax_ids) == number)
                .values(other_tax_ids=func.array_remove(Counterparty.other_tax_ids, number))
            )


async def _set_names(db: AsyncSession, ctx: TenantContext, party_id: int, entry: Entry) -> None:
    names = [entry.name, *entry.other_names]
    await db.execute(
        delete(CounterpartyName).where(
            CounterpartyName.counterparty_id == party_id,
            CounterpartyName.name_key.not_in([name_key(n) for n in names]),
        )
    )
    for n in names:
        await counterparty_service.add_name(db, ctx.tenant_id, party_id, n)


async def _rematch(
    db: AsyncSession, ctx: TenantContext, names: set[str], numbers: set[str | None]
) -> None:
    await db.flush()
    await business_document_service.rematch(
        db,
        ctx.tenant_id,
        lambda name, number: name_key(name) in names or (number is not None and number in numbers),
    )


async def _state(db: AsyncSession, party: Counterparty) -> tuple[set[str], set[str | None]]:
    """The names and numbers that lead to an entry."""
    keys = await db.scalars(
        select(CounterpartyName.name_key).where(CounterpartyName.counterparty_id == party.id)
    )
    return set(keys), {party.tax_id, *party.other_tax_ids}


async def _result(db: AsyncSession, ctx: TenantContext, party_id: int) -> dict:
    out = (await _out(db, [await _one(db, ctx, party_id)]))[0]
    await db.commit()
    return out


async def create(db: AsyncSession, ctx: TenantContext, entry: Entry) -> dict:
    await _begin(db, ctx)
    entry = _clean(entry)
    await _claim_tax_ids(db, ctx, entry, None)
    party = Counterparty(
        tenant_id=ctx.tenant_id,
        name=entry.name,
        tax_id=entry.tax_id,
        other_tax_ids=entry.other_tax_ids or [],
        is_supplier=entry.is_supplier,
        is_customer=entry.is_customer,
    )
    db.add(party)
    await db.flush()
    await _set_names(db, ctx, party.id, entry)
    await _rematch(db, ctx, *await _state(db, party))
    await _audit(db, ctx, "create", str(party.id))
    return await _result(db, ctx, party.id)


async def _printed(db: AsyncSession, party_id: int) -> tuple[set[str], set[str]]:
    """The name keys and tax IDs on the documents of an entry."""
    sold = BusinessDocument.direction == SALES
    name = case((sold, BusinessDocument.buyer_name), else_=BusinessDocument.seller_name)
    number = case((sold, BusinessDocument.buyer_tax_id), else_=BusinessDocument.seller_tax_id)
    rows = (
        await db.execute(
            select(name, number).where(BusinessDocument.counterparty_id == party_id).distinct()
        )
    ).all()
    return {name_key(n) for n, _ in rows if n}, {t for _, t in rows if t}


async def save(db: AsyncSession, ctx: TenantContext, party_id: int, entry: Entry) -> dict:
    await _begin(db, ctx)
    party = await _one(db, ctx, party_id)
    entry = _clean(entry)
    await _claim_tax_ids(db, ctx, entry, party_id)
    names, numbers = await _state(db, party)
    extra = party.other_tax_ids if entry.other_tax_ids is None else entry.other_tax_ids
    # after a correction the documents with the old name or number must still be found
    printed_names, printed_numbers = await _printed(db, party_id)
    if party.tax_id != entry.tax_id and party.tax_id in printed_numbers:
        extra = [*extra, party.tax_id]
    old_name = name_key(party.name)
    if old_name in printed_names - {name_key(n) for n in (entry.name, *entry.other_names)}:
        entry = replace(entry, other_names=[*entry.other_names, party.name])
    party.name, party.tax_id = entry.name, entry.tax_id
    party.other_tax_ids = [t for t in dict.fromkeys(extra) if t != entry.tax_id]
    party.is_supplier, party.is_customer = entry.is_supplier, entry.is_customer
    party.updated_at = utcnow()
    await db.flush()
    await _set_names(db, ctx, party_id, entry)
    new_names, new_numbers = await _state(db, party)
    if (names, numbers) != (new_names, new_numbers):
        await _rematch(db, ctx, names | new_names, numbers | new_numbers)
    await _audit(db, ctx, "update", str(party_id))
    return await _result(db, ctx, party_id)


async def remove(db: AsyncSession, ctx: TenantContext, party_id: int) -> None:
    await _begin(db, ctx)
    party = await _one(db, ctx, party_id)
    used = await db.scalar(
        select(BusinessDocument.job_id).where(BusinessDocument.counterparty_id == party_id).limit(1)
    )
    if used is not None:
        raise AppError(409, "counterparty_in_use", "error.counterparty_in_use")
    names, numbers = await _state(db, party)
    await db.execute(delete(Counterparty).where(Counterparty.id == party_id))
    await _rematch(db, ctx, names, numbers)  # a name it shared may be clear now
    await _audit(db, ctx, "delete", str(party_id))
    await db.commit()


async def merge(db: AsyncSession, ctx: TenantContext, target_id: int, source_id: int) -> dict:
    """`source` becomes part of `target`: its documents, names, roles and tax IDs. What a
    person chose for a document stays chosen."""
    await _begin(db, ctx)
    if target_id == source_id:
        raise _invalid("source_id")
    target, source = await _one(db, ctx, target_id), await _one(db, ctx, source_id)
    names, numbers = await _state(db, source)
    spelled = await db.scalars(
        select(CounterpartyName.name).where(CounterpartyName.counterparty_id == source_id)
    )
    for name in spelled.all():
        await counterparty_service.add_name(db, ctx.tenant_id, target_id, name)
    await db.execute(
        update(BusinessDocument)
        .where(BusinessDocument.counterparty_id == source_id)
        .values(counterparty_id=target_id, updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    extra = [*target.other_tax_ids, *source.other_tax_ids]
    values = {
        "tax_id": target.tax_id or source.tax_id,
        "is_supplier": target.is_supplier or source.is_supplier,
        "is_customer": target.is_customer or source.is_customer,
        "updated_at": utcnow(),
    }
    if source.tax_id is not None:
        extra.append(source.tax_id)
    values["other_tax_ids"] = [t for t in dict.fromkeys(extra) if t != values["tax_id"]]
    await db.execute(
        delete(Counterparty)
        .where(Counterparty.id == source_id)
        .execution_options(synchronize_session=False)
    )
    await db.execute(update(Counterparty).where(Counterparty.id == target_id).values(**values))
    await _rematch(db, ctx, names, numbers)
    await _audit(db, ctx, "merge", f"{target_id}<-{source_id}")
    return await _result(db, ctx, target_id)
