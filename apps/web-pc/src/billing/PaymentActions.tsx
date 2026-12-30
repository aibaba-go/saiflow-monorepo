import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Modal, Space, Typography } from "antd";
import { useEffect, useRef, useState } from "react";

import { ErrorText } from "../components/ErrorText";
import { formatBangkokDateTime } from "../format";
import { useT } from "../i18n";
import { can } from "../tenants/permissions";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { useTenant } from "../tenants/useTenant";
import { paymentAmount, payments, pendingPayment, type PaymentOrder } from "./payments";
import { planName } from "./UsageCard";

export function PaymentActions({ order }: { order: PaymentOrder }) {
  const t = useT();
  const client = useQueryClient();
  const { tenant } = useTenant();
  const userId = useTenantChoice(s => s.userId);
  const [confirm, setConfirm] = useState(false);
  const [localBusy, setBusy] = useState(false);
  const actionKey = ["payment-action", userId, tenant?.tenant_id, order.id];
  const mutation = useMutation({ mutationKey: actionKey, mutationFn: async (action: "resume" | "cancel" | "recheck") => payments[action](order.id) });
  const busy = useIsMutating({ mutationKey: actionKey }) > 0 || localBusy;
  const [error, setError] = useState<unknown>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const current = () => {
    const state = useTenantChoice.getState();
    const active = state.tenants?.find(item => item.tenant_id === (state.id ?? tenant?.tenant_id));
    return mounted.current && state.userId === userId && (state.id ?? active?.tenant_id) === tenant?.tenant_id && can(active ?? null, "plan_apply");
  };
  const run = async (action: "resume" | "cancel" | "recheck") => {
    if (busy || client.isMutating({ mutationKey: actionKey }) || !current()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutation.mutateAsync(action);
      if (!current()) return;
      setConfirm(false);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["payments", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["usage", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["recurring-billing", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["payment-invoices", tenant?.tenant_id] }),
      ]);
      if (current() && "payment_url" in result && result.payment_url) window.location.assign(result.payment_url);
    } catch (cause) {
      if (current()) {
        setError(cause);
        void client.invalidateQueries({ queryKey: ["payments", tenant?.tenant_id] });
      }
    } finally {
      if (mounted.current) setBusy(false);
    }
  };
  const pending = pendingPayment(order);
  return <>
    {order.status === "confirming" && <p>{t("payments.confirmingHint")}</p>}
    <Space wrap>
      {pending && <Button type="primary" disabled={busy} loading={busy} onClick={() => void run("resume")}>{t("payments.resume")}</Button>}
      {order.status === "pending" && order.can_cancel && <Button danger disabled={busy} onClick={() => setConfirm(true)}>{t("payments.cancel")}</Button>}
      {order.status === "confirming" && <Button disabled={busy} loading={busy} onClick={() => void run("recheck")}>{t("payments.refresh")}</Button>}
    </Space>
    {!confirm && <ErrorText error={error} />}
    {confirm && <Modal open={confirm} title={t("payments.cancelTitle")} okText={t("payments.cancelConfirm")} cancelText={t("common.cancel")}
      okButtonProps={{ danger: true, disabled: busy, loading: busy, autoInsertSpace: false }} onOk={() => void run("cancel")} onCancel={() => !busy && setConfirm(false)} closable={!busy} maskClosable={!busy} keyboard={!busy}>
      <Space direction="vertical">
        <Typography.Text strong>#{order.id} · {planName(order.plan_code ?? "", t)} · {t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</Typography.Text>
        <Typography.Text>{paymentAmount(order.amount, order.currency)} · {t(order.livemode ? "payments.live" : "payments.test")}</Typography.Text>
        <Typography.Text>{t("payments.cancelBody")}</Typography.Text>
        <Typography.Text>{t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}</Typography.Text>
        <ErrorText error={error} />
      </Space>
    </Modal>}
  </>;
}
