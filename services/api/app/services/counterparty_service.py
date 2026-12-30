"""Suppliers and customers of an organization: finding the counterparty of a document and
learning new ones from confirmed documents (FR-REPORT-043)."""

from sqlalchemy import any_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.direction import SALES
from app.business.project import name_key
from app.locks import xact_lock
from app.models import Counterparty, CounterpartyName

DIRECTORY_LOCK = 4207011
AMBIGUOUS = "counterparty_ambiguous"


async def lock(db: AsyncSession, tenant_id: int) -> None:
    """Documents, payments, the directory and the own tax ID of an organization depend on
    each other, so they change one transaction at a time."""
    await xact_lock(db, DIRECTORY_LOCK, tenant_id)


async def add_name(db: AsyncSession, tenant_id: int, counterparty_id: int, name: str) -> None:
    await db.execute(
        insert(CounterpartyName)
        .values(
            tenant_id=tenant_id,
            counterparty_id=counterparty_id,
            name_key=name_key(name),
            name=name.strip(),
        )
        .on_conflict_do_nothing()
    )


async def match(
    db: AsyncSession, tenant_id: int, direction: str, name: str, tax_id: str | None
) -> int | None:
    """The counterparty of a document, created when unknown; None when its name belongs to
    several and no tax ID decides. `direction` says whether it is our customer or supplier.
    The directory lock is held until commit, so two first documents of a supplier confirmed
    at the same time still make one entry."""
    await lock(db, tenant_id)
    role = Counterparty.is_customer if direction == SALES else Counterparty.is_supplier
    found: int | None = None
    if tax_id:
        found = await db.scalar(
            select(Counterparty.id).where(
                Counterparty.tenant_id == tenant_id, Counterparty.tax_id == tax_id
            )
        ) or await db.scalar(
            select(Counterparty.id)
            .where(Counterparty.tenant_id == tenant_id, any_(Counterparty.other_tax_ids) == tax_id)
            .order_by(Counterparty.id)
            .limit(1)
        )
    if found is None:
        named = (
            await db.execute(
                select(Counterparty.id, Counterparty.tax_id)
                .join(CounterpartyName, CounterpartyName.counterparty_id == Counterparty.id)
                .where(
                    CounterpartyName.tenant_id == tenant_id,
                    CounterpartyName.name_key == name_key(name),
                )
            )
        ).all()
        if tax_id:
            # the same name under another tax ID is another company; an entry still without
            # a tax ID learns this one
            named = [row for row in named if row.tax_id is None]
            if len(named) == 1:
                found = named[0].id
                await db.execute(
                    update(Counterparty).where(Counterparty.id == found).values(tax_id=tax_id)
                )
        elif len(named) > 1:
            return None
        elif named:
            found = named[0].id
    if found is None:
        found = await db.scalar(
            insert(Counterparty)
            .values(
                tenant_id=tenant_id,
                name=name.strip(),
                tax_id=tax_id,
                is_customer=direction == SALES,
                is_supplier=direction != SALES,
            )
            .returning(Counterparty.id)
        )
    else:
        await db.execute(
            update(Counterparty)
            .where(Counterparty.id == found, role.is_(False))
            .values({role.key: True})
        )
    assert found is not None
    await add_name(db, tenant_id, found, name)
    return found
