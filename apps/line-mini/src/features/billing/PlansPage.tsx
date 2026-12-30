import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, Check, House, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useSession } from "../../stores/session";
import { Link } from "react-router-dom";

import { BrandLoading } from "../../components/BrandLoading";
import { ErrorText } from "../../components/ErrorText";
import { useSubmit } from "../../hooks/useSubmit";
import { useT, type MessageKey } from "../../i18n";
import { api, call } from "../../services/api";
import { authLiff } from "../auth/session";
import { formatBangkokDateTime, formatCount } from "../../utils/format";
import { can } from "../tenants/permissions";
import { resolveTenant, useCurrentTenant, useTenantChoice } from "../tenants/useCurrentTenant";
import { formatTHB } from "./money";
import { applicableAction, type CatalogPlan } from "./planRules";
import { planName, UsageCard } from "./UsageCard";
import { useUsage } from "./useUsage";
import { Alert } from "../../components/ui/alert";
import { alertDialog, confirmDialog } from "../../components/ui/dialogs";
import { paymentAmount, payments, pendingPayment, usePaymentOrders, useRecurringBilling } from "./payments";
import { PaymentReminder } from "./PaymentReminder";
import { RecurringSubscriptionSection } from "./RecurringSubscriptionCard";
import { ApiError } from "../../services/errors";
import { Button } from "../../components/ui/button";
import { BottomSheet } from "../../components/ui/sheet";

type Period = "month" | "year";
const PERIOD_KEY: Record<Period, MessageKey> = { month: "plans.periodMonth", year: "plans.periodYear" };

/** The price block: the first available price large, the other below it (FR-SYS-053). */
function Prices({ plan }: { plan: CatalogPlan }) {
  const t = useT();
  const lines = [
    plan.monthly_price !== null && t("plans.perMonth", { price: formatTHB(plan.monthly_price, t) }),
    plan.yearly_price !== null && t("plans.perYear", { price: formatTHB(plan.yearly_price, t) }),
  ].filter((x): x is string => Boolean(x));
  return (
    <div className="plan__price">
      <span className={lines[0] ? "plan__price-main" : "plan__price-main plan__price-main--contact"}>
        {lines[0] ?? t("plans.contactUs")}
      </span>
      {lines[1] && <span className="plan__price-alt">{lines[1]}</span>}
    </div>
  );
}

/** One plan: tier badge and name, the price, what it includes and the action at the bottom.
 * The current plan is outlined and labelled; a member who may apply but cannot pick this
 * tier sees why instead of a button. */
function PlanCard({
  plan,
  current,
  action,
  mayApply,
  disabled,
  onChoose,
}: {
  plan: CatalogPlan;
  current: boolean;
  action: "renew" | "apply" | null;
  mayApply: boolean;
  disabled: boolean;
  onChoose(): void;
}) {
  const t = useT();
  const org = plan.tenant_kind === "organization";
  const TierIcon = org ? Building2 : UserRound;
  const note = action ? null : current ? t("plans.inUse") : mayApply ? t("plans.unavailable") : null;
  return (
    <article className={current ? "plan plan--current" : "plan"} data-plan={plan.code}>
      <header className="plan__head">
        <span className="plan__badge" aria-hidden="true">
          <TierIcon size={20} strokeWidth={2} />
        </span>
        <div className="plan__name">
          <h2 className="plan__title">{planName(plan.code, t)}</h2>
          <span className="plan__kind">{t(org ? "plans.kindOrganization" : "plans.kindPersonal")}</span>
        </div>
        {current && <span className="plan__current">{t("plans.current")}</span>}
      </header>
      <Prices plan={plan} />
      <ul className="plan__features">
        <li>
          <Check size={16} strokeWidth={2.5} aria-hidden="true" />
          <span>{t("plans.quota", { n: formatCount(plan.monthly_quota) })}</span>
        </li>
        <li>
          <Check size={16} strokeWidth={2.5} aria-hidden="true" />
          <span>{plan.member_limit === null ? t("plans.membersUnlimited") : t("plans.members", { n: plan.member_limit })}</span>
        </li>
      </ul>
      {action && (
        <Button block variant="primary" disabled={disabled} onClick={onChoose}>
          {t(action === "renew" ? "plans.renew" : "plans.apply")}
        </Button>
      )}
      {note && <div className="plan__na">{note}</div>}
    </article>
  );
}

/** Plans has no tab bar and is often opened straight from a link: a way back home. */
function BackHome() {
  const t = useT();
  return (
    <nav className="plans__nav">
      <Link to="/" className="back-home">
        <House size={16} strokeWidth={2.25} aria-hidden="true" />
        <span>{t("plans.backHome")}</span>
      </Link>
    </nav>
  );
}

/** Plans with prices, the current plan and renewal or upgrade applications (FR-SYS-053). */
export function PlansPage() {
  const t = useT();
  const client = useQueryClient();
  const { tenant } = useCurrentTenant();
  const usage = useUsage();
  const orders = usePaymentOrders();
  const recurring = useRecurringBilling();
  const isUser = tenant !== null && tenant.kind !== "guest";
  const catalog = useQuery({
    queryKey: ["plans", tenant?.tenant_id],
    enabled: tenant !== null,
    queryFn: () => call(api.GET("/api/v1/billing/plans")),
  });
  const applications = useQuery({
    queryKey: ["plan-applications", tenant?.tenant_id],
    queryFn: () => call(api.GET("/api/v1/billing/applications")),
    enabled: isUser,
  });
  const tenantId = tenant?.tenant_id;
  const userId = useSession((s) => s.me?.user_id);
  const dialog = useRef<AbortController>();
  useEffect(() => () => dialog.current?.abort(), [tenantId, userId]);
  const [choice, setChoice] = useState<{ tenantId: number | undefined; code: string } | null>(null);
  const [error, setError] = useState<{ tenantId: number | undefined; cause: unknown } | null>(null);
  const choosing = choice?.tenantId === tenantId ? catalog.data?.find((plan) => plan.code === choice?.code) : undefined;

  const submit = useSubmit(async (plan: CatalogPlan, period: Period) => {
    setChoice(null);
    setError(null);
    const controller = new AbortController();
    dialog.current = controller;
    const stillCurrent = () => {
      const { me, tenants } = useSession.getState();
      const active = resolveTenant(me, tenants, useTenantChoice.getState().id);
      return !controller.signal.aborted && me?.user_id === userId && active?.tenant_id === tenantId && can(active, "plan_apply");
    };
    const existing = orders.data?.find(order => pendingPayment(order) && order.plan_code === plan.code && order.period === period);
    if (existing) {
      await alertDialog({ content: `${t("payments.pendingExists")} #${existing.id}`, confirmText: t("common.ok") }, controller.signal);
      return;
    }
    const priced = (period === "month" ? plan.monthly_price : plan.yearly_price) !== null;
    const option = priced ? plan.payments?.find((p) => p.period === period) : undefined;
    if (priced && !option) {
      await alertDialog({ content: t("payments.periodUnavailable"), confirmText: t("common.ok") }, controller.signal);
      return;
    }
    const labels = { plan: planName(plan.code, t), period: t(PERIOD_KEY[period]) };
    const confirmed = await confirmDialog({
      title: t(option ? "payments.confirm" : "plans.confirmTitle", labels),
      content: option ? `${paymentAmount(option.amount, option.currency)} · ${t(option.livemode ? "payments.live" : "payments.test")}\n${t("payments.recurring")}` : undefined,
      confirmText: t(option ? "payments.continue" : "plans.submitApplication"),
      cancelText: t("common.cancel"),
    }, controller.signal);
    if (!confirmed || !stillCurrent()) return;
    try {
      if (option) {
        const { payment_url } = await payments.create(option);
        void client.invalidateQueries({ queryKey: ["payments", tenantId] });
        if (!stillCurrent()) return;
        const liff = authLiff();
        if (liff.isInClient()) liff.openWindow({ url: payment_url, external: true });
        else window.location.assign(payment_url);
      } else {
        await call(api.POST("/api/v1/billing/applications", { body: { plan_code: plan.code, period } }));
        if (stillCurrent()) await alertDialog({ content: t("plans.received"), confirmText: t("common.ok") }, controller.signal);
        await client.invalidateQueries({ queryKey: ["plans", tenantId] });
        await client.invalidateQueries({ queryKey: ["plan-applications", tenantId] });
      }
    } catch (cause) {
      if (stillCurrent()) {
        setError({ tenantId, cause });
        void client.invalidateQueries({ queryKey: ["payments", tenantId] });
      }
    }
  });

  if (catalog.isPending || usage.isPending) return <BrandLoading label={t("common.loading")} />;
  if (catalog.isError)
    return (
      <div className="page">
        <BackHome />
        <ErrorText error={catalog.error} />
      </div>
    );
  const pending = applications.data?.find((a) => a.status === "pending");
  const current = usage.data?.active ? usage.data.plan?.code : null;
  const mayApply = isUser && can(tenant, "plan_apply");

  return (
    <div className="page">
      <BackHome />
      <div>
        <h1 className="page__title plans__title">{t("plans.title")}</h1>
        <p className="plans__subtitle">{t(isUser ? "plans.subtitle" : "plans.guestNote")}</p>
      </div>
      {pending && (
        <Alert tone="warning">
          {t("plans.pending", {
            plan: planName(pending.plan_code, t),
            period: t(PERIOD_KEY[pending.period]),
            date: formatBangkokDateTime(pending.created_at),
          })}
        </Alert>
      )}
      {mayApply && <PaymentReminder key={`${userId}:${tenantId}`} />}
      {mayApply && <RecurringSubscriptionSection key={`recurring:${userId}:${tenantId}`} billing={recurring.data} />}
      {mayApply && <ErrorText error={recurring.error} />}
      {isUser && <UsageCard />}
      <ErrorText error={error?.tenantId === tenantId ? error?.cause : null} />
      {error && error.tenantId === tenantId && error.cause instanceof ApiError && error.cause.code === "payment_pending_exists" && <Link className="back-home" to="/orders">{t("payments.viewOrders")}</Link>}
      {applications.isError && <ErrorText error={applications.error} />}
      <div className="plans">
        {catalog.data.map((plan) => (
          <PlanCard
            key={plan.code}
            plan={plan}
            current={plan.code === current}
            action={applicableAction(plan, tenant?.kind ?? "guest", usage.data, mayApply)}
            mayApply={mayApply}
            disabled={!!pending || !applications.isSuccess || submit.pending || (mayApply && (!recurring.isSuccess || !!recurring.data?.subscription?.blocking))}
            onChoose={() => setChoice({ tenantId, code: plan.code })}
          />
        ))}
      </div>
      <BottomSheet open={!!choosing && mayApply && !pending} onClose={() => setChoice(null)} label={t("plans.choosePeriod")}>
        <div className="section__label">{t("plans.choosePeriod")}</div>
        <div role="listbox" aria-label={t("plans.choosePeriod")} className="choice-list">
          {(["month", "year"] as Period[]).map((p) => (
            <button
              key={p}
              type="button"
              role="option"
              aria-selected={false}
              className="choice-list__item"
              onClick={() => choosing && void submit.run(choosing, p)}
            >
              {t(p === "month" ? "plans.monthly" : "plans.yearly")}
            </button>
          ))}
        </div>
      </BottomSheet>
    </div>
  );
}
