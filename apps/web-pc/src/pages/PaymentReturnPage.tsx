import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Result, Space, Spin, Tag, Typography } from "antd";
import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { useMe } from "../auth/session";
import { paymentAmount, payments } from "../billing/payments";
import { planName } from "../billing/UsageCard";
import { ErrorText } from "../components/ErrorText";
import { Page } from "../components/Page";
import { liffId } from "../config";
import { formatBangkokDate } from "../format";
import { useT } from "../i18n";
import { ApiError } from "../services/errors";
import { useTenant } from "../tenants/useTenant";

export function PaymentReturnPage() {
  const me = useMe();
  const location = useLocation();
  const t = useT();
  if (me.isPending) return <Spin />;
  if (me.isError) return <ErrorText error={me.error} />;
  const id = new URLSearchParams(location.search).get("session_id");
  const openLine = liffId && id && (
    <a referrerPolicy="no-referrer" href={`https://liff.line.me/${encodeURIComponent(liffId)}?${new URLSearchParams({ payment_session: id })}`}>
      {t("payments.openLine")}
    </a>
  );
  const login = <Link to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`}>{t("payments.loginPc")}</Link>;
  return (
    <Page name="payment-return" title={t("payments.result")}>
      {me.data?.registered ? (
        <><PaymentResult />{openLine}</>
      ) : (
        <Result title={t(id ? "payments.result" : "payments.notFound")} extra={<Space>{openLine}{login}</Space>} />
      )}
    </Page>
  );
}

function PaymentResult() {
  const [params] = useSearchParams();
  const { tenant } = useTenant();
  const id = params.get("session_id") ?? "";
  return <ResultPoll key={`${tenant?.tenant_id}:${id}`} sessionId={id} tenantId={tenant?.tenant_id} />;
}

function ResultPoll({ sessionId, tenantId }: { sessionId: string; tenantId: number | undefined }) {
  const t = useT();
  const client = useQueryClient();
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), 60000);
    return () => window.clearTimeout(timer);
  }, []);
  const result = useQuery({
    queryKey: ["payment-result", tenantId, sessionId],
    queryFn: () => payments.result(sessionId),
    enabled: !!sessionId && !!tenantId,
    refetchInterval: (query) => !timedOut && !query.state.error && (!query.state.data || ["pending", "confirming"].includes(query.state.data.status)) ? 2000 : false,
  });
  const order = result.data;
  useEffect(() => {
    if (order?.status === "activated") {
      void client.invalidateQueries({ queryKey: ["usage", tenantId] });
      void client.invalidateQueries({ queryKey: ["payments", tenantId] });
    }
  }, [client, order?.status, tenantId]);
  const links = <Space><Link to="/orders">{t("payments.viewOrders")}</Link><Link to="/plans">{t("payments.plans")}</Link><Link to="/">{t("common.home")}</Link></Space>;
  if (!sessionId || (result.error instanceof ApiError && result.error.status === 404)) return <Result status="404" title={t("payments.notFound")} extra={links} />;
  if (result.isError) return <><ErrorText error={result.error} />{links}</>;
  if (!order || ["pending", "confirming"].includes(order.status)) return <Result icon={timedOut ? undefined : <Spin />} title={t(timedOut ? "payments.timeout" : "payments.confirming")} extra={links} />;
  return <Result status={order.status === "activated" ? "success" : "warning"} title={t(`payments.status.${order.status}`)} extra={links} subTitle={order.status === "cancelled" ? t("payments.cancelledHint") : order.status === "needs_attention" ? t("payments.manual") : ["failed", "expired"].includes(order.status) ? t("payments.incomplete") : undefined}>
    <Space direction="vertical">
      <Typography.Text strong>{planName(order.plan_code ?? "", t)} · {t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</Typography.Text>
      <Typography.Text>{paymentAmount(order.amount, order.currency)}</Typography.Text>
      <Tag>{t(order.livemode ? "payments.live" : "payments.test")}</Tag>
      {order.subscription_ends_at && <Typography.Text>{t("payments.expires", { date: formatBangkokDate(order.subscription_ends_at) })}</Typography.Text>}
    </Space>
  </Result>;
}
