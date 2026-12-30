"""The report mapping of a template (FR-REPORT-040): suggested by the system, confirmed by a
person, and only then used. Confirming summarizes the template's documents again."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.business import mapping as rules
from app.business.fields import NONE, STANDARD_FIELDS
from app.clock import utcnow
from app.errors import AppError
from app.models import DocumentTemplate, DocumentTemplateVersion, TemplateReportMapping
from app.services import business_document_service
from app.services import template_management_service as templates
from app.services.template_management_service import Actor


async def _groups(db: AsyncSession, tpl: DocumentTemplate) -> list[dict] | None:
    ver = await templates.version_current(db, tpl)
    return None if ver is None else ver.groups


async def _get(
    db: AsyncSession, template_id: int, *, lock: bool = False
) -> TemplateReportMapping | None:
    q = select(TemplateReportMapping).where(TemplateReportMapping.template_id == template_id)
    if lock:
        q = q.with_for_update()
    return await db.scalar(q.execution_options(populate_existing=True))


async def view(db: AsyncSession, tpl: DocumentTemplate, *, can_edit: bool) -> dict:
    """The stored mapping, or a suggestion when there is none or it no longer fits."""
    groups = await _groups(db, tpl) or []
    row = await _get(db, tpl.id)
    doc_type, suggested = rules.suggest(tpl.name, groups)
    confirmed = row is not None and row.status == "CONFIRMED"
    if row is not None:
        doc_type = row.doc_type
        fields = rules.header_fields(groups)
        kept = {
            k: p
            for k, p in row.fields.items()
            if p in fields and rules.fits(k, fields[p].get("type", "string"))
        }
        # fields a new version renamed: suggest their replacement, never a second use
        extra = {
            k: p
            for k, p in suggested.items()
            if k in row.fields and k not in kept and p not in kept.values()
        }
        suggested = row.fields if confirmed else kept | extra
    return {
        "template_id": tpl.id,
        "status": row.status if row is not None else "SUGGESTED",
        "revision": row.revision if row is not None else 0,
        "doc_type": doc_type,
        "fields": suggested,
        "confirmed_at": row.confirmed_at if row is not None else None,
        "can_edit": can_edit,
        "active": bool(groups),
        "standard_fields": [
            {"key": f.key, "type": f.type, "required": f.required} for f in STANDARD_FIELDS
        ],
        "template_fields": [
            {
                "path": path,
                "name": item["name"],
                "names": item.get("names") or {},
                "group_name": item["group"]["name"],
                "group_names": item["group"].get("names") or {},
                "type": item.get("type", "string"),
            }
            for path, item in rules.header_fields(groups).items()
        ],
    }


def invalid(problems: list[dict]) -> AppError:
    return AppError(
        422,
        "report_mapping_invalid",
        "error.report_mapping_invalid",
        list(dict.fromkeys(p["field"] for p in problems)),
        details={"problems": problems},
    )


async def save(
    db: AsyncSession,
    actor: Actor,
    tpl: DocumentTemplate,
    revision: int,
    doc_type: str,
    fields: dict[str, str],
) -> None:
    """Confirm a mapping; the caller holds the template lock and commits."""
    groups = await _groups(db, tpl)
    if groups is None:
        raise AppError(409, "template_not_active", "error.template_not_active")
    row = await _get(db, tpl.id, lock=True)
    if (row.revision if row is not None else 0) != revision:
        raise templates.revision_conflict(row.revision if row is not None else 0)
    if doc_type == NONE:
        fields = {}
    if problems := rules.problems(doc_type, fields, groups):
        raise invalid(problems)
    if row is None:
        row = TemplateReportMapping(template_id=tpl.id, fallbacks={}, revision=0)
        db.add(row)
    else:
        row.fallbacks = await _fallbacks(db, tpl, row, fields)
    row.doc_type, row.fields, row.status = doc_type, fields, "CONFIRMED"
    row.revision = revision + 1
    row.confirmed_by_user_id, row.confirmed_by_admin_id = actor.user_id, actor.admin_id
    row.confirmed_at = row.updated_at = utcnow()
    await db.flush()
    await templates.audit(
        db,
        actor,
        "template.report_mapping",
        templates.audit_target(tpl.id, tpl.tenant_id, tpl.revision),
    )


async def _fallbacks(
    db: AsyncSession, tpl: DocumentTemplate, row: TemplateReportMapping, fields: dict[str, str]
) -> dict[str, list[str]]:
    """Documents of earlier versions keep the field names of their version. A path the
    current version still has is not kept: there, the person chose another field."""
    current = rules.header_fields(await _groups(db, tpl) or [])
    out = {}
    for key in {**(row.fallbacks or {}), **row.fields, **fields}:
        older = [*(row.fallbacks or {}).get(key, []), row.fields.get(key)]
        paths = [p for p in dict.fromkeys(older) if p and p not in current]
        if paths:
            out[key] = paths
    return out


async def rebuild(sessionmaker: async_sessionmaker, template_id: int) -> dict[str, int]:
    """Summarize the template's official documents again; returns how many ended how."""
    return dict(await business_document_service.rebuild(sessionmaker, template_id=template_id))


async def on_activated(
    db: AsyncSession, tpl: DocumentTemplate, ver: DocumentTemplateVersion, *, confirm: bool
) -> None:
    """A new version without fields the mapping needs: say so before it is activated, then
    wait for a new confirmation (AC-FR-REPORT-040-03). What was counted stays counted."""
    row = await _get(db, tpl.id, lock=True)
    if row is None or row.status != "CONFIRMED":
        return
    broken = [
        p for p in rules.problems(row.doc_type, row.fields, ver.groups) if p["code"] != "missing"
    ]
    if not broken:
        return
    if not confirm:
        raise AppError(
            409,
            "report_mapping_broken",
            "error.report_mapping_broken",
            details={"fields": [p["field"] for p in broken]},
        )
    row.status, row.revision, row.updated_at = "SUGGESTED", row.revision + 1, utcnow()
    await db.flush()
