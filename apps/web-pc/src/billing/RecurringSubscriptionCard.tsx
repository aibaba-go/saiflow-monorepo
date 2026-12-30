import { useQueryClient } from "@tanstack/react-query";
import { Button, Card, Space, Tag, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ME_KEY, type Me } from "../auth/session";
import { ErrorText } from "../components/ErrorText";
import { formatBangkokDate } from "../format";
import { useT } from "../i18n";
import { can } from "../tenants/permissions";
import { resolveTenant, useTenantChoice } from "../tenants/useCurrentTenant";
import { useTenant } from "../tenants/useTenant";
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
  return <Card title={t("payments.subscription")} data-testid="recurring-subscription">
    <Space direction="vertical">
      <Typography.Text strong>{planName(subscription.plan_code, t)} · {t(subscription.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</Typography.Text>
      <Typography.Text>{paymentAmount(subscription.amount, subscription.currency)} · {t(subscription.livemode ? "payments.live" : "payments.test")}</Typography.Text>
      <Tag>{subscription.stripe_status}</Tag>
      {subscription.cancel_at_period_end && <Typography.Text>{t("payments.cancelScheduled")}</Typography.Text>}
      {subscription.paid_through && <Typography.Text>{t("payments.paidThrough", { date: formatBangkokDate(subscription.paid_through) })}</Typography.Text>}
      {billing.final_ends_at && <Typography.Text>{t("payments.coverage", { date: formatBangkokDate(billing.final_ends_at) })}</Typography.Text>}
      <Typography.Text>{subscription.next_charge_at ? t("payments.nextCharge", { date: formatBangkokDate(subscription.next_charge_at) }) : t("payments.noNextCharge")}</Typography.Text>
      {subscription.needs_attention && <Typography.Text type="warning">{subscription.reason ?? t("payments.manual")}</Typography.Text>}
      {!billing.portal_ready && <Typography.Text type="warning">{t("payments.portalUnavailable")}</Typography.Text>}
      <Space wrap>
        <Button onClick={onManage} disabled={busy || !billing.portal_ready} loading={busy}>{t("payments.manage")}</Button>
        <Button onClick={onSync} disabled={busy} loading={busy}>{t("payments.sync")}</Button>
      </Space>
    </Space>
  </Card>;
}

export function RecurringSubscriptionSection({ billing }: { billing: RecurringBilling | undefined }) {
  const client = useQueryClient();
  const { tenant } = useTenant();
  const userId = useTenantChoice(s => s.userId);
  const [params, setParams] = useSearchParams();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const mounted = useRef(true);
  const consumed = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const current = () => {
    const state = useTenantChoice.getState();
    const me = client.getQueryData<Me | null>(ME_KEY);
    const active = resolveTenant(me, state.tenants ?? [], state.id);
    return mounted.current && me?.user_id === userId && state.userId === userId && active?.tenant_id === tenant?.tenant_id && can(active, "plan_apply");
  };
  const run = async (action: "portal" | "sync") => {
    if (running.current || !current()) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      if (action === "portal") {
        const result = await payments.portal();
        if (current()) window.location.assign(result.url);
      } else {
        await payments.syncSubscription();
        if (!current()) return;
        await Promise.all(["recurring-billing", "payment-invoices", "payments", "usage"].map(key => client.invalidateQueries({ queryKey: [key, tenant?.tenant_id] })));
      }
    } catch (cause) {
      if (current()) setError(cause);
    } finally {
      running.current = false;
      if (mounted.current) setBusy(false);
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
