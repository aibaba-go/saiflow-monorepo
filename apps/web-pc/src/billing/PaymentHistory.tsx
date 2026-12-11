import { useQuery } from "@tanstack/react-query";
import { Card, Table, Tag } from "antd";
import type { ColumnsType } from "antd/es/table";

import { ErrorText } from "../components/ErrorText";
import { formatBangkokDate, formatBangkokDateTime } from "../format";
import { useT } from "../i18n";
import { useTenant } from "../tenants/useTenant";
import { paymentAmount, payments, type PaymentOrder } from "./payments";
import { planName } from "./UsageCard";

export function PaymentHistory() {
  const t = useT();
  const { tenant } = useTenant();
  const list = useQuery({ queryKey: ["payments", tenant?.tenant_id], queryFn: payments.list, enabled: !!tenant });
  const columns: ColumnsType<PaymentOrder> = [
    { title: t("payments.created"), key: "created", render: (_, order) => formatBangkokDateTime(order.created_at) },
    { title: t("payments.plan"), key: "plan", render: (_, order) => `${planName(order.plan_code ?? "", t)} · ${t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}` },
    { title: t("payments.amount"), key: "amount", render: (_, order) => <>{paymentAmount(order.amount, order.currency)} <Tag>{t(order.livemode ? "payments.live" : "payments.test")}</Tag></> },
    { title: t("payments.status"), key: "status", render: (_, order) => <>{t(`payments.status.${order.status}`)}{order.status === "needs_attention" && <p>{t("payments.manual")}</p>}{order.status === "cancelled" && <p>{t("payments.cancelledHint")}</p>}{order.subscription_ends_at && <p>{t("payments.expires", { date: formatBangkokDate(order.subscription_ends_at) })}</p>}</> },
  ];
  return <Card title={t("payments.history")}><ErrorText error={list.error} /><Table rowKey="id" columns={columns} dataSource={list.data ?? []} loading={list.isPending} scroll={{ x: true }} pagination={{ pageSize: 10, hideOnSinglePage: true }} /></Card>;
}
