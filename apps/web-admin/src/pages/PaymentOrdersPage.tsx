import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, Modal, Select, Space, Table, Tag } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorText } from "../components/ErrorText";
import { Page } from "../components/Page";
import { formatTime, PLAN_NAMES } from "../format";
import { useSubmit } from "../hooks/useSubmit";
import { isMessageKey, useT } from "../i18n";
import { paymentAmount, paymentKeys, payments, paymentStatuses, type PaymentOrder, type PaymentStatus } from "../services/payments";

export function PaymentOrdersPage() {
  const t = useT();
  const [status, setStatus] = useState<PaymentStatus | undefined>();
  const [resolving, setResolving] = useState<PaymentOrder | null>(null);
  const [cancelled, setCancelled] = useState(false);
  const list = useQuery({ queryKey: [...paymentKeys.orders, status], queryFn: () => payments.list(status) });
  const columns: ColumnsType<PaymentOrder> = [
    { title: t("payments.billingType"), key: "type", render: (_, order) => t(order.billing_mode === "subscription" ? "payments.recurringInitial" : "payments.oneTime") },
    { title: t("payments.tenant"), key: "tenant", render: (_, order) => <>{order.tenant_id ? <Link to={`/tenants/${order.tenant_id}/billing?kind=${order.plan_code === "kinder" ? "personal" : "organization"}`}>{order.tenant_id}</Link> : "—"} / {order.applicant_user_id ?? "—"}</> },
    { title: t("payments.plan"), key: "plan", render: (_, order) => <>{PLAN_NAMES[order.plan_code ?? ""] ?? "—"} / {order.period ? t(order.period === "year" ? "period.year" : "period.month") : "—"}</> },
    { title: t("payments.amount"), key: "amount", render: (_, order) => <>{paymentAmount(order.amount, order.currency)} <Tag>{t(order.livemode ? "payments.live" : "payments.test")}</Tag></> },
    { title: t("payments.status"), key: "status", render: (_, order) => t(order.status === "cancelled" && order.cancellation_source === "customer" ? "payments.customerCancelledStatus" : `payments.status.${order.status}`) },
    { title: t("payments.reason"), key: "reason", render: (_, order) => { const key = `payments.reason.${order.reason}`; return <>{isMessageKey(key) ? t(key) : "—"}<p>{order.resolution_note}</p></>; } },
    { title: t("payments.stripe"), key: "stripe", render: (_, order) => <>{order.stripe_session_id}<p>{order.payment_intent_id}</p></> },
    { title: t("payments.times"), key: "time", render: (_, order) => <>{t("payments.created")}: {formatTime(order.created_at)}{order.paid_at && <p>{t("payments.paid")}: {formatTime(order.paid_at)}</p>}{order.activated_at && <p>{t("payments.activated")}: {formatTime(order.activated_at)}</p>}{order.resolved_at && <p>{t("payments.resolved")}: {formatTime(order.resolved_at)}</p>}{order.cancelled_at && <><p>{t("payments.cancelled")}: {formatTime(order.cancelled_at)}</p><p>{t(order.cancellation_source === "customer" ? "payments.cancelledByCustomer" : "payments.cancelledBy")}: {(order.cancellation_source === "customer" ? order.cancelled_by_user_id : order.cancelled_by_admin_id) ?? "—"}</p></>}</> },
    { title: t("col.actions"), key: "actions", render: (_, order) => <Space><Recheck order={order} /><CancelOrder order={order} onCancelled={() => setCancelled(true)} />{order.status === "needs_attention" && <Button onClick={() => setResolving(order)}>{t("payments.resolve")}</Button>}</Space> },
  ];
  return <Page name="paymentOrders" title={t("nav.payments")} extra={<Select aria-label={t("payments.status")} placeholder={t("payments.all")} allowClear value={status} onChange={setStatus} options={paymentStatuses.map((value) => ({ value, label: t(`payments.status.${value}`) }))} style={{ width: 200 }} />}>
    {cancelled && <Alert type="success" message={t("payments.cancelSuccess")} />}
    <ErrorText error={list.error} />
    <Table rowKey="id" columns={columns} dataSource={list.data ?? []} loading={list.isPending} scroll={{ x: 1400 }} pagination={{ pageSize: 20, hideOnSinglePage: true }} />
    <RecurringRecords />
    {resolving && <ResolveDialog order={resolving} onClose={() => setResolving(null)} />}
  </Page>;
}

function RecurringRecords() {
  const t = useT();
  const client = useQueryClient();
  const subscriptions = useQuery({ queryKey: paymentKeys.subscriptions, queryFn: () => payments.subscriptions() });
  const invoices = useQuery({ queryKey: paymentKeys.invoices, queryFn: () => payments.invoices() });
  const [error, setError] = useState<unknown>(null);
  const submit = useSubmit(async (id: number) => {
    setError(null);
    try {
      await payments.recheckSubscription(id);
      await Promise.all([paymentKeys.subscriptions, paymentKeys.invoices, paymentKeys.orders].map(queryKey => client.invalidateQueries({ queryKey })));
    } catch (cause) { setError(cause); }
  });
  return <Space direction="vertical" size="large" style={{ width: "100%", marginTop: 24 }}>
    <Card title={t("payments.subscriptions")}>
      <ErrorText error={subscriptions.error ?? error} />
      <Table rowKey="id" dataSource={subscriptions.data ?? []} loading={subscriptions.isPending} scroll={{ x: 1200 }} pagination={{ pageSize: 20, hideOnSinglePage: true }} columns={[
        { title: t("payments.tenant"), key: "tenant", render: (_, value) => <Link to={`/tenants/${value.tenant_id}/billing?kind=${value.plan_code === "kinder" ? "personal" : "organization"}`}>{value.tenant_id}</Link> },
        { title: t("payments.initialOrder"), dataIndex: "initial_order_id" },
        { title: t("payments.plan"), key: "plan", render: (_, value) => `${PLAN_NAMES[value.plan_code] ?? value.plan_code} / ${t(value.period === "year" ? "period.year" : "period.month")}` },
        { title: t("payments.stripe"), key: "stripe", render: (_, value) => <>{value.stripe_subscription_id}<p>{value.stripe_customer_id}</p><p>{value.stripe_price_id}</p></> },
        { title: t("payments.status"), key: "status", render: (_, value) => <>{value.stripe_status}{value.cancel_at_period_end && <p>{t("payments.cancelScheduled")}</p>}{value.needs_attention && <p>{value.reason} · {t("payments.status.needs_attention")}</p>}</> },
        { title: t("payments.paidThrough"), dataIndex: "paid_through", render: formatTime },
        { title: t("payments.nextCharge"), key: "next", render: (_, value) => value.next_charge_at ? formatTime(value.next_charge_at) : t("payments.noNextCharge") },
        { title: t("col.actions"), key: "actions", render: (_, value) => <Button loading={submit.pending} disabled={submit.pending} onClick={() => void submit.run(value.id)}>{t("payments.recheck")}</Button> },
      ]} />
    </Card>
    <Card title={t("payments.invoices")}>
      <ErrorText error={invoices.error} />
      <Table rowKey="id" dataSource={invoices.data ?? []} loading={invoices.isPending} scroll={{ x: 1000 }} pagination={{ pageSize: 20, hideOnSinglePage: true }} columns={[
        { title: t("payments.stripe"), dataIndex: "stripe_invoice_id" },
        { title: t("payments.subscriptions"), dataIndex: "recurring_subscription_id" },
        { title: t("payments.status"), key: "status", render: (_, value) => <>{value.status}<p>{value.billing_reason}</p>{value.needs_attention && <p>{value.reason}</p>}</> },
        { title: t("payments.amount"), key: "amount", render: (_, value) => <>{paymentAmount(value.total ?? 0, value.currency ?? "thb")}<p>{t("payments.paid")}: {paymentAmount(value.amount_paid ?? 0, value.currency ?? "thb")}</p><Tag>{t(value.livemode ? "payments.live" : "payments.test")}</Tag></> },
        { title: t("payments.servicePeriod"), key: "period", render: (_, value) => <>{formatTime(value.period_start)} — {formatTime(value.period_end)}</> },
      ]} />
    </Card>
  </Space>;
}

function Recheck({ order }: { order: PaymentOrder }) {
  const t = useT();
  const client = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const submit = useSubmit(async () => {
    setError(null);
    try { await payments.recheck(order.id); await client.invalidateQueries({ queryKey: paymentKeys.orders }); }
    catch (err) { setError(err); }
  });
  return <><Button loading={submit.pending} disabled={order.status === "resolved" || submit.pending} onClick={() => void submit.run()}>{t("payments.recheck")}</Button><ErrorText error={error} /></>;
}

function CancelOrder({ order, onCancelled }: { order: PaymentOrder; onCancelled(): void }) {
  const t = useT();
  const client = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const disabled = !!(order.paid_at || order.subscription_id || order.activated_at || order.cancelled_at) || ["activated", "resolved", "cancelled"].includes(order.status);
  const cancel = async () => {
    setError(null);
    try {
      await payments.cancel(order.id);
      onCancelled();
      await client.invalidateQueries({ queryKey: paymentKeys.orders });
    } catch (err) { setError(err); }
  };
  return <><ConfirmButton danger label={t("payments.cancel")} title={t("payments.confirmCancel")} description={t("payments.cancelDescription")} disabled={disabled} onConfirm={cancel} /><ErrorText error={error} /></>;
}

function ResolveDialog({ order, onClose }: { order: PaymentOrder; onClose(): void }) {
  const t = useT();
  const client = useQueryClient();
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const save = async () => {
    if (!note.trim()) { setMissing(true); return; }
    setError(null);
    try { await payments.resolve(order.id, note.trim()); await client.invalidateQueries({ queryKey: paymentKeys.orders }); onClose(); }
    catch (err) { setError(err); }
  };
  return <Modal open title={t("payments.resolve")} onCancel={onClose} footer={<Space><Button onClick={onClose}>{t("common.cancel")}</Button><ConfirmButton type="primary" label={t("common.save")} title={t("payments.confirmResolve")} onConfirm={save} /></Space>}>
    <Form layout="vertical"><Form.Item label={t("payments.note")} htmlFor="payment-note" validateStatus={missing ? "error" : undefined} help={missing ? t("payments.noteRequired") : undefined}><Input.TextArea id="payment-note" value={note} maxLength={2000} onChange={(e) => { setNote(e.target.value); setMissing(false); }} /></Form.Item><ErrorText error={error} /></Form>
  </Modal>;
}
