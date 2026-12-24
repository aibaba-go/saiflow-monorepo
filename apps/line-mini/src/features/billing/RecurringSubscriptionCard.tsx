import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Button } from "../../components/ui/button";
import { useT } from "../../i18n";
import { useSession } from "../../stores/session";
import { formatBangkokDate } from "../../utils/format";
import { authLiff } from "../auth/session";
import { can } from "../tenants/permissions";
import { resolveTenant, useCurrentTenant, useTenantChoice } from "../tenants/useCurrentTenant";
import { paymentAmount, payments, type RecurringBilling } from "./payments";
import { planName } from "./UsageCard";

export function RecurringSubscriptionCard({ billing, onManage, onSync, busy }: {
  billing: RecurringBilling;
  onManage: () => void;
  onSync: () => void;
  busy: boolean;
}) {
  const t = useT();
  const subscription = billing.subscription;
  if (!subscription) return null;
  return <section className="plan min-w-0 space-y-3 break-words" data-testid="recurring-subscription">
    <h2 className="section__label">{t("payments.subscription")}</h2>
    <p className="font-semibold">{planName(subscription.plan_code, t)} · {t(subscription.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</p>
    <p>{paymentAmount(subscription.amount, subscription.currency)} · {t(subscription.livemode ? "payments.live" : "payments.test")}</p>
    <p>{subscription.stripe_status}</p>
    {subscription.cancel_at_period_end && <p>{t("payments.cancelScheduled")}</p>}
    {subscription.paid_through && <p>{t("payments.paidThrough", { date: formatBangkokDate(subscription.paid_through) })}</p>}
    {billing.final_ends_at && <p>{t("payments.coverage", { date: formatBangkokDate(billing.final_ends_at) })}</p>}
    <p>{subscription.next_charge_at ? t("payments.nextCharge", { date: formatBangkokDate(subscription.next_charge_at) }) : t("payments.noNextCharge")}</p>
    {subscription.needs_attention && <p className="text-warning">{subscription.reason ?? t("payments.manual")}</p>}
    {!billing.portal_ready && <p className="text-warning">{t("payments.portalUnavailable")}</p>}
    <div className="flex flex-wrap gap-2">
      <Button onClick={onManage} disabled={busy || !billing.portal_ready} loading={busy}>{t("payments.manage")}</Button>
      <Button onClick={onSync} disabled={busy} loading={busy}>{t("payments.sync")}</Button>
    </div>
  </section>;
}

export function RecurringSubscriptionSection({ billing }: { billing: RecurringBilling | undefined }) {
  const client = useQueryClient();
  const { tenant } = useCurrentTenant();
  const userId = useSession(s => s.me?.user_id);
  const [params, setParams] = useSearchParams();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const scope = useRef(new AbortController());
  const consumed = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    scope.current = controller;
    return () => controller.abort();
  }, [tenant?.tenant_id, userId]);
  const current = () => {
    const { me, tenants } = useSession.getState();
    const active = resolveTenant(me, tenants, useTenantChoice.getState().id);
    return !scope.current.signal.aborted && me?.kind === "user" && me.user_id === userId && active?.tenant_id === tenant?.tenant_id && can(active, "plan_apply");
  };
  const run = async (action: "portal" | "sync") => {
    if (running.current || !current()) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      if (action === "portal") {
        const result = await payments.portal();
        if (!current()) return;
        const liff = authLiff();
        if (liff.isInClient()) liff.openWindow({ url: result.url, external: true });
        else window.location.assign(result.url);
      } else {
        await payments.syncSubscription();
        if (!current()) return;
        await Promise.all(["recurring-billing", "payment-invoices", "payments", "usage"].map(key => client.invalidateQueries({ queryKey: [key, tenant?.tenant_id] })));
      }
    } catch (cause) {
      if (current()) setError(cause);
    } finally {
      running.current = false;
      if (!scope.current.signal.aborted) setBusy(false);
    }
  };
  useEffect(() => {
    if (!billing || params.get("portal_return") !== "1" || consumed.current || !current()) return;
    consumed.current = true;
    const next = new URLSearchParams(params);
    next.delete("portal_return");
    setParams(next, { replace: true });
    void run("sync");
  });
  return <>
    {billing && <RecurringSubscriptionCard billing={billing} onManage={() => void run("portal")} onSync={() => void run("sync")} busy={busy} />}
    <ErrorText error={error} />
  </>;
}
