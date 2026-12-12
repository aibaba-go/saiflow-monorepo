import { Alert, Space } from "antd";
import { Link } from "react-router-dom";

import { ErrorText } from "../components/ErrorText";
import { formatBangkokDateTime } from "../format";
import { useT } from "../i18n";
import { PaymentActions } from "./PaymentActions";
import { paymentAmount, pendingPayment, usePaymentOrders } from "./payments";
import { planName } from "./UsageCard";

export function PaymentReminder() {
  const t = useT();
  const list = usePaymentOrders();
  const pending = list.data?.filter(pendingPayment) ?? [];
  const order = pending.length === 1 ? pending[0] : undefined;
  return <Space direction="vertical" style={{ width: "100%" }}>
    {list.isError && <ErrorText error={list.error} />}
    {pending.length > 0 && <Alert type="warning" showIcon message={t("payments.pendingCount", { n: pending.length })} description={<Space direction="vertical">
      {order && <><strong>#{order.id} · {planName(order.plan_code ?? "", t)} · {t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</strong><span>{paymentAmount(order.amount, order.currency)} · {t(order.livemode ? "payments.live" : "payments.test")}</span><span>{t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}</span><PaymentActions key={order.id} order={order} /></>}
      <Link to="/orders">{t("payments.viewOrders")}</Link>
    </Space>} />}
    {pending.length === 0 && <Link to="/orders">{t("payments.viewOrders")}</Link>}
  </Space>;
}
