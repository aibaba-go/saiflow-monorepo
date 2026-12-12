import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Alert } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { useT } from "../../i18n";
import { ApiError } from "../../services/errors";
import { useSession } from "../../stores/session";
import { openLogin } from "../auth/session";
import { TenantSwitcher } from "../tenants/TenantSwitcher";
import { useCurrentTenant } from "../tenants/useCurrentTenant";
import { PaymentDetails } from "./PaymentHistory";
import { payments } from "./payments";

function PaymentResult({ sessionId, tenantId }: { sessionId: string; tenantId: number }) {
  const t = useT();
  const client = useQueryClient();
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), 60_000);
    return () => window.clearTimeout(timer);
  }, []);
  const result = useQuery({
    queryKey: ["payment-result", tenantId, sessionId],
    queryFn: () => payments.result(sessionId),
    retry: false,
    refetchInterval: ({ state }) => !timedOut && !state.error && (!state.data || ["pending", "confirming"].includes(state.data.status)) ? 2000 : false,
  });
  const order = result.data;
  useEffect(() => {
    if (order?.status !== "activated") return;
    void client.invalidateQueries({ queryKey: ["usage", tenantId] });
    void client.invalidateQueries({ queryKey: ["payments", tenantId] });
  }, [client, order?.status, tenantId]);
  if (result.error instanceof ApiError && result.error.status === 404) return <Alert>{t("payments.notFound")}</Alert>;
  if (result.isError) return <ErrorText error={result.error} />;
  if (!order || order.status === "pending" || order.status === "confirming") {
    return <Alert>{t(timedOut ? "payments.timeout" : "payments.confirming")}</Alert>;
  }
  return (
    <section className="plan">
      <strong>{t(`payments.status.${order.status}`)}</strong>
      <PaymentDetails order={order} />
      {(order.status === "failed" || order.status === "expired") && <p>{t("payments.incomplete")}</p>}
    </section>
  );
}

export function PaymentReturnPage() {
  const t = useT();
  const { pathname, search } = useLocation();
  const [params] = useSearchParams();
  const sessionId = params.get("session_id");
  const me = useSession((s) => s.me);
  const { tenant } = useCurrentTenant();
  return (
    <main className="page">
      <h1 className="page__title">{t("payments.result")}</h1>
      {!sessionId ? (
        <Alert>{t("payments.notFound")}</Alert>
      ) : me?.kind === "user" && tenant ? (
        <>
          <TenantSwitcher />
          <PaymentResult key={`${tenant.tenant_id}:${sessionId}`} sessionId={sessionId} tenantId={tenant.tenant_id} />
        </>
      ) : (
        <Button onClick={() => openLogin(pathname + search)}>{t("login.title")}</Button>
      )}
      <nav className="flex gap-4">
        <Link className="back-home" to="/orders">{t("payments.viewOrders")}</Link>
        <Link className="back-home" to="/plans">{t("payments.plans")}</Link>
        <Link className="back-home" to="/">{t("plans.backHome")}</Link>
      </nav>
    </main>
  );
}
