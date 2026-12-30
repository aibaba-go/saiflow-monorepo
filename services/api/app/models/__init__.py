"""ORM models (schema saiflow_v3). Importing this package registers every table."""

from app.models.admin import AdminAccount, AdminSession
from app.models.audit import AuditLog
from app.models.billing import (
    FreeQuota,
    Plan,
    PlanApplication,
    QuotaReservation,
    Subscription,
    SubscriptionExpiryChange,
)
from app.models.business_document import (
    BusinessDocument,
    Counterparty,
    CounterpartyName,
    DocumentPayment,
    ReceiptInvoiceLink,
    TemplateReportMapping,
)
from app.models.data_source import DataSource, ReportSourceRef
from app.models.document import Export, File, OcrJob, OcrRawResult, ResultVersion
from app.models.email_code import EmailCode
from app.models.impersonation import ImpersonationTicket
from app.models.integration import (
    IntegrationApp,
    IntegrationAppGrant,
    IntegrationConsumption,
    IntegrationConsumptionAttempt,
    IntegrationConsumptionChange,
    IntegrationLease,
    IntegrationNode,
    IntegrationQueryLog,
    IntegrationRateWindow,
    SyncRuleCode,
)
from app.models.notification import Notification, Reminder
from app.models.ocr_engine import OcrEngineHealth
from app.models.organization import (
    Invitation,
    Membership,
    Organization,
    OrganizationApplication,
    Role,
    VerificationApplication,
)
from app.models.payment import (
    PaymentLink,
    PaymentOrder,
    RecurringSubscription,
    StripeCustomer,
    StripeEvent,
    StripeInvoice,
)
from app.models.report import Report, ReportSnapshot, ReportTemplateRef
from app.models.review import ResultChange, ReviewLevel, ReviewNotice, ReviewRecord, ReviewRound
from app.models.session import CustomerSession
from app.models.setting import SystemSetting
from app.models.sync import SyncEvent, SyncRule, SyncRuleVersion, SyncState, SyncTarget
from app.models.template import (
    DocumentTemplate,
    DocumentTemplateVersion,
    TemplateGrantTarget,
    TemplateMapping,
)
from app.models.template_sample import TemplateSample
from app.models.tenant import Tenant
from app.models.user import User

__all__ = [
    "AdminAccount",
    "AdminSession",
    "AuditLog",
    "BusinessDocument",
    "Counterparty",
    "CounterpartyName",
    "DocumentPayment",
    "ReceiptInvoiceLink",
    "TemplateReportMapping",
    "DataSource",
    "ReportSourceRef",
    "DocumentTemplate",
    "DocumentTemplateVersion",
    "Export",
    "File",
    "ImpersonationTicket",
    "IntegrationApp",
    "IntegrationAppGrant",
    "IntegrationConsumption",
    "IntegrationConsumptionAttempt",
    "IntegrationConsumptionChange",
    "IntegrationLease",
    "IntegrationNode",
    "IntegrationQueryLog",
    "IntegrationRateWindow",
    "SyncRuleCode",
    "OcrEngineHealth",
    "OcrJob",
    "OcrRawResult",
    "ResultVersion",
    "Report",
    "ReportSnapshot",
    "ReportTemplateRef",
    "ResultChange",
    "ReviewLevel",
    "ReviewNotice",
    "ReviewRecord",
    "ReviewRound",
    "TemplateGrantTarget",
    "TemplateMapping",
    "TemplateSample",
    "CustomerSession",
    "EmailCode",
    "FreeQuota",
    "Plan",
    "PaymentLink",
    "PaymentOrder",
    "StripeEvent",
    "StripeCustomer",
    "StripeInvoice",
    "RecurringSubscription",
    "PlanApplication",
    "QuotaReservation",
    "Reminder",
    "Subscription",
    "SubscriptionExpiryChange",
    "Invitation",
    "Membership",
    "Notification",
    "Organization",
    "OrganizationApplication",
    "Role",
    "SystemSetting",
    "SyncEvent",
    "SyncRule",
    "SyncRuleVersion",
    "SyncState",
    "SyncTarget",
    "VerificationApplication",
    "Tenant",
    "User",
]
