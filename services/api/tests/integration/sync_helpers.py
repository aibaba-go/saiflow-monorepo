from dataclasses import dataclass
from uuid import uuid4

from pydantic import SecretStr

from app.clock import utcnow
from app.db import create_sessionmaker
from app.models import (
    AdminAccount,
    DocumentTemplate,
    DocumentTemplateVersion,
    File,
    OcrJob,
    OcrRawResult,
    ResultVersion,
    SyncRule,
    SyncRuleVersion,
    SyncTarget,
    TemplateMapping,
    Tenant,
    User,
)
from app.services import sync_service
from app.services.data_source_security import encrypt_secret, sync_target_context
from tests.integration.sync_fixtures import SYNC_DB, SYNC_PASSWORD, SYNC_USER
from tests.unit.sync.helpers import PO_GROUPS, po_config, po_context


@dataclass
class SyncCase:
    db: object
    maker: object
    settings: object
    template: DocumentTemplate
    version: DocumentTemplateVersion
    tenant: Tenant
    admin: AdminAccount

    async def target(self, *, name="PO", database=SYNC_DB, username=SYNC_USER):
        target = SyncTarget(
            name=name,
            host=self.settings.db_host,
            port=self.settings.db_port,
            database=database,
            username=username,
            password_cipher="pending",
            ssl_mode="disable",
            created_by_admin_id=self.admin.id,
            updated_by_admin_id=self.admin.id,
        )
        self.db.add(target)
        await self.db.flush()
        target.password_cipher = encrypt_secret(
            self.settings,
            SYNC_PASSWORD,
            sync_target_context(target.id),
        )
        return target

    async def rule(self, target, *, name="PO rule", config=None, status="ACTIVE"):
        rule = SyncRule(
            name=name,
            target_id=target.id,
            template_id=self.template.id,
            config=config if config is not None else po_config(),
            status=status,
            created_by_admin_id=self.admin.id,
            updated_by_admin_id=self.admin.id,
        )
        self.db.add(rule)
        await self.db.flush()
        self.db.add(
            SyncRuleVersion(
                rule_id=rule.id,
                version=1,
                config=rule.config,
                created_by_admin_id=self.admin.id,
            )
        )
        await self.db.flush()
        return rule

    async def job(self, *, goods=None, po_no="PO-0012", register=True):
        now = utcnow()
        file = File(
            id=str(uuid4()),
            tenant_id=self.tenant.id,
            created_by_user_id=self.tenant.owner_user_id,
            original_name="PO.pdf",
            status="READY",
        )
        self.db.add(file)
        await self.db.flush()
        job = OcrJob(
            id=str(uuid4()),
            tenant_id=self.tenant.id,
            created_by_user_id=self.tenant.owner_user_id,
            file_id=file.id,
            status="SUCCEEDED",
            review_status="CONFIRMED",
            official_at=now,
            confirmed_at=now,
            confirmed_by_user_id=self.tenant.owner_user_id,
        )
        self.db.add(job)
        await self.db.flush()
        raw = OcrRawResult(id=str(uuid4()), job_id=job.id, engine="textin", payload={})
        self.db.add(raw)
        await self.db.flush()
        mapping = TemplateMapping(
            id=str(uuid4()),
            job_id=job.id,
            raw_result_id=raw.id,
            template_id=self.template.id,
            template_version_id=self.version.id,
            source="AUTO",
            status="READY",
        )
        self.db.add(mapping)
        await self.db.flush()
        version = ResultVersion(
            id=str(uuid4()),
            job_id=job.id,
            version=1,
            mapping_id=mapping.id,
            structured=po_context(goods=goods, po_no=po_no).structured,
        )
        self.db.add(version)
        await self.db.flush()
        job.confirmed_version_id = version.id
        job.current_mapping_id = mapping.id
        if register:
            await sync_service.on_official(self.db, job)
        await self.db.commit()
        return job


async def build_case(db, db_engine, settings):
    settings = settings.model_copy(update={"data_source_key": SecretStr("a" * 64)})
    admin = AdminAccount(username="sync", password_hash="unused")
    owner = User(display_name="PO Owner", registered_at=utcnow())
    db.add_all([admin, owner])
    await db.flush()
    tenant = Tenant(kind="personal", owner_user_id=owner.id)
    template = DocumentTemplate(code="sync_po", name="PO", status="ENABLED")
    db.add_all([tenant, template])
    await db.flush()
    version = DocumentTemplateVersion(
        template_id=template.id,
        version=1,
        name="PO",
        groups=PO_GROUPS,
        content_hash="po-fixture",
    )
    db.add(version)
    await db.flush()
    template.current_version_id = version.id
    await db.commit()
    return SyncCase(db, create_sessionmaker(db_engine), settings, template, version, tenant, admin)
