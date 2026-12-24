import { Button, Card, Radio, Space, Table, Tag } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState } from "react";

import { ErrorText } from "../components/ErrorText";
import { formatBangkokDate, formatBangkokDateTime } from "../format";
import { useT } from "../i18n";
import { PaymentActions } from "./PaymentActions";
import { paymentAmount, pendingPayment, usePaymentOrders, usePaymentInvoices, type PaymentOrder, type StripeInvoice } from "./payments";
import { planName } from "./UsageCard";

export function PaymentHistory() {
  const t = useT();
  const list = usePaymentOrders();
  const invoices = usePaymentInvoices();
  const initialInvoices = new Set(list.data?.map(order => order.invoice_id).filter(id => id != null));
  const [filter, setFilter] = useState("all");
  const rows = list.data?.filter(order => filter === "all" || (filter === "closed" ? ["cancelled", "expired"].includes(order.status) : order.status === filter));
  const columns: ColumnsType<PaymentOrder> = [
    { title: t("payments.orderId"), key: "id", render: (_, order) => <strong>#{order.id}</strong> },
    { title: t("payments.billingType"), key: "type", render: (_, order) => t(order.billing_mode === "subscription" ? "payments.recurringInitial" : "payments.oneTime") },
    { title: t("payments.created"), key: "created", render: (_, order) => <>{formatBangkokDateTime(order.created_at)}{pendingPayment(order) && <p>{t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}</p>}</> },
    { title: t("payments.plan"), key: "plan", render: (_, order) => `${planName(order.plan_code ?? "", t)} · ${t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}` },
    { title: t("payments.amount"), key: "amount", render: (_, order) => <><span>{paymentAmount(order.amount, order.currency)}</span> <Tag color={order.livemode ? "green" : "orange"}>{t(order.livemode ? "payments.live" : "payments.test")}</Tag></> },
    { title: t("payments.status"), key: "status", render: (_, order) => <><Tag color={order.status === "pending" ? "gold" : order.status === "activated" ? "green" : undefined}>{t(`payments.status.${order.status}`)}</Tag>{order.reason && <p>{t("payments.reason", { reason: order.reason })}</p>}{order.resolution_note && <p>{order.resolution_note}</p>}{order.status === "needs_attention" && <p>{t("payments.manual")}</p>}{order.cancelled_at && <p>{formatBangkokDateTime(order.cancelled_at)} · {t(order.cancellation_source === "customer" ? "payments.customerCancelled" : "payments.adminCancelled")}</p>}{order.subscription_ends_at && <p>{t("payments.expires", { date: formatBangkokDate(order.subscription_ends_at) })}</p>}</> },
    { title: t("payments.actions"), key: "actions", render: (_, order) => <PaymentActions key={order.id} order={order} /> },
  ];
  const invoiceColumns: ColumnsType<StripeInvoice> = [
    { title: t("payments.orderId"), key: "id", render: (_, invoice) => `#${invoice.id}` },
    { title: t("payments.status"), key: "status", render: (_, invoice) => <>{invoice.status} · {invoice.billing_reason}{invoice.needs_attention && <p>{invoice.reason ?? t("payments.manual")}</p>}</> },
    { title: t("payments.amount"), key: "amount", render: (_, invoice) => <>{paymentAmount(invoice.total, invoice.currency)} · {t(invoice.livemode ? "payments.live" : "payments.test")}<p>{t("payments.paidAmount", { amount: paymentAmount(invoice.amount_paid, invoice.currency) })}</p></> },
    { title: t("payments.servicePeriod"), key: "period", render: (_, invoice) => invoice.period_start && invoice.period_end ? `${formatBangkokDate(invoice.period_start)} – ${formatBangkokDate(invoice.period_end)}` : "—" },
  ];
  return <><Card title={t("payments.history")}>
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Radio.Group value={filter} onChange={event => setFilter(event.target.value)} optionType="button" options={[
          { value: "all", label: t("payments.all") }, { value: "pending", label: t("payments.status.pending") },
          { value: "confirming", label: t("payments.status.confirming") }, { value: "activated", label: t("payments.status.activated") },
          { value: "closed", label: t("payments.closed") },
        ]} />
        <Button onClick={() => void list.refetch()} loading={list.isFetching}>{t("payments.reload")}</Button>
      </Space>
      <ErrorText error={list.error} />
      <Table rowKey="id" columns={columns} dataSource={rows ?? []} loading={list.isPending && list.fetchStatus !== "idle"} rowClassName={order => pendingPayment(order) ? "payment-order-pending" : ""} scroll={{ x: 1100 }} locale={{ emptyText: list.isError ? t("payments.loadFailed") : t("payments.empty") }} pagination={{ pageSize: 10, hideOnSinglePage: true }} />
    </Space>
  </Card>
    <Card title={t("payments.invoices")} data-testid="payment-invoices">
      <ErrorText error={invoices.error} />
      <Table rowKey="id" columns={invoiceColumns} dataSource={list.isSuccess ? invoices.data?.filter(invoice => !initialInvoices.has(invoice.id)) ?? [] : []} loading={invoices.isPending && invoices.fetchStatus !== "idle"} scroll={{ x: 650 }} pagination={{ pageSize: 10, hideOnSinglePage: true }} />
    </Card>
  </>;
}
