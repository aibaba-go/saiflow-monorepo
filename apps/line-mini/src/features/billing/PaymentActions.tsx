import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { Button } from "../../components/ui/button";
import { confirmDialog } from "../../components/ui/dialogs";
import { useT } from "../../i18n";
import { useSession } from "../../stores/session";
import { formatBangkokDateTime } from "../../utils/format";
import { authLiff } from "../auth/session";
import { can } from "../tenants/permissions";
import { resolveTenant, useCurrentTenant, useTenantChoice } from "../tenants/useCurrentTenant";
import { paymentAmount, payments, pendingPayment, type PaymentOrder } from "./payments";
import { planName } from "./UsageCard";

export function PaymentActions({ order }: { order: PaymentOrder }) {
  const t = useT();
  const client = useQueryClient();
  const { tenant } = useCurrentTenant();
  const userId = useSession(s => s.me?.user_id);
  const [localBusy, setBusy] = useState(false);
  const actionKey = ["payment-action", userId, tenant?.tenant_id, order.id];
  const mutation = useMutation({ mutationKey: actionKey, mutationFn: async (action: "resume" | "cancel" | "recheck") => payments[action](order.id) });
  const busy = useIsMutating({ mutationKey: actionKey }) > 0 || localBusy;
  const [error, setError] = useState<unknown>(null);
  const controller = useRef<AbortController>();
  useEffect(() => () => controller.current?.abort(), [tenant?.tenant_id, userId]);
  const run = async (action: "resume" | "cancel" | "recheck") => {
    if (busy || client.isMutating({ mutationKey: actionKey })) return;
    const scope = new AbortController();
    controller.current = scope;
    const current = () => {
      const { me, tenants } = useSession.getState();
      const active = resolveTenant(me, tenants, useTenantChoice.getState().id);
      return !scope.signal.aborted && me?.kind === "user" && me.user_id === userId && active?.tenant_id === tenant?.tenant_id && can(active, "plan_apply");
    };
    if (!current()) return;
    setBusy(true);
    setError(null);
    try {
      if (action === "cancel") {
        const confirmed = await confirmDialog({
          title: t("payments.cancelTitle"),
          content: `#${order.id} · ${planName(order.plan_code ?? "", t)} · ${t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}\n${paymentAmount(order.amount, order.currency)} · ${t(order.livemode ? "payments.live" : "payments.test")}\n${t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}\n${t("payments.cancelBody")}`,
          confirmText: t("payments.cancelConfirm"), cancelText: t("common.cancel"), danger: true,
        }, scope.signal);
        if (!confirmed || !current()) return;
      }
      if (!current() || client.isMutating({ mutationKey: actionKey })) return;
      const result = await mutation.mutateAsync(action);
      if (!current()) return;
      await Promise.all([
        client.invalidateQueries({ queryKey: ["payments", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["usage", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["recurring-billing", tenant?.tenant_id] }),
        client.invalidateQueries({ queryKey: ["payment-invoices", tenant?.tenant_id] }),
      ]);
      if (current() && "payment_url" in result && result.payment_url) {
        const liff = authLiff();
        if (liff.isInClient()) liff.openWindow({ url: result.payment_url, external: true });
        else window.location.assign(result.payment_url);
      }
    } catch (cause) {
      if (current()) {
        setError(cause);
        void client.invalidateQueries({ queryKey: ["payments", tenant?.tenant_id] });
      }
    } finally {
      if (!scope.signal.aborted) setBusy(false);
    }
  };
  return <div className="space-y-2">
    {order.status === "confirming" && <p>{t("payments.confirmingHint")}</p>}
    <div className="flex flex-wrap gap-2">
      {pendingPayment(order) && <Button variant="primary" disabled={busy} loading={busy} onClick={() => void run("resume")}>{t("payments.resume")}</Button>}
      {order.status === "pending" && order.can_cancel && <Button variant="danger" disabled={busy} onClick={() => void run("cancel")}>{t("payments.cancel")}</Button>}
      {order.status === "confirming" && <Button disabled={busy} loading={busy} onClick={() => void run("recheck")}>{t("payments.refresh")}</Button>}
    </div>
    <ErrorText error={error} />
  </div>;
}
