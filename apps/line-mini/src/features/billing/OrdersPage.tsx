import { useState } from "react";
import { Link } from "react-router-dom";

import { BrandLoading } from "../../components/BrandLoading";
import { ErrorText } from "../../components/ErrorText";
import { Alert } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { useT } from "../../i18n";
import { useSession } from "../../stores/session";
import { formatBangkokDate, formatBangkokDateTime } from "../../utils/format";
import { can } from "../tenants/permissions";
import { TenantSwitcher } from "../tenants/TenantSwitcher";
import { useCurrentTenant } from "../tenants/useCurrentTenant";
import { PaymentActions } from "./PaymentActions";
import { PaymentDetails } from "./PaymentHistory";
import { PaymentReminder } from "./PaymentReminder";
import { RecurringSubscriptionSection } from "./RecurringSubscriptionCard";
import { paymentAmount, pendingPayment, usePaymentOrders, usePaymentInvoices, useRecurringBilling } from "./payments";

export function OrdersPage() {
  const t = useT();
  const { tenant } = useCurrentTenant();
  const me = useSession(s => s.me);
  return <main className="page">
    <h1 className="page__title">{t("payments.orders")}</h1>
    <TenantSwitcher />
    {me?.kind === "user" && can(tenant, "plan_apply") ? <Orders key={`${me.user_id}:${tenant?.tenant_id}`} /> : <Alert>{t("payments.forbidden")}</Alert>}
    <nav className="flex flex-wrap gap-4"><Link className="back-home" to="/plans">{t("payments.plans")}</Link><Link className="back-home" to="/my">{t("my.title")}</Link></nav>
  </main>;
}

function Orders() {
  const t = useT();
  const list = usePaymentOrders();
  const recurring = useRecurringBilling();
  const invoices = usePaymentInvoices();
  const initialInvoices = new Set(list.data?.map(order => order.invoice_id).filter(id => id != null));
  const [filter, setFilter] = useState("all");
  const rows = list.data?.filter(order => filter === "all" || (filter === "closed" ? ["cancelled", "expired"].includes(order.status) : order.status === filter))
    .sort((a, b) => Number(pendingPayment(b)) - Number(pendingPayment(a)) || Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id);
  return <section className="space-y-3">
    <PaymentReminder />
    <RecurringSubscriptionSection billing={recurring.data} />
    <ErrorText error={recurring.error} />
    <div role="group" aria-label={t("payments.orders")} className="flex flex-wrap gap-2">
      {(["all", "pending", "confirming", "activated", "closed"] as const).map(value => <Button key={value} aria-pressed={filter === value} onClick={() => setFilter(value)}>{t(value === "all" ? "payments.all" : value === "closed" ? "payments.closed" : `payments.status.${value}`)}</Button>)}
    </div>
    <Button loading={list.isFetching} onClick={() => void list.refetch()}>{t("payments.reload")}</Button>
    {list.isPending && <BrandLoading label={t("common.loading")} />}
    <ErrorText error={list.error} />
    {rows?.length === 0 && !list.isError && <p>{t("payments.empty")}</p>}
    <ul className="space-y-3">
      {rows?.map(order => <li key={order.id} className={`plan space-y-2 ${pendingPayment(order) ? "border-warning bg-warning-soft" : ""}`}>
        <header className="flex flex-wrap justify-between gap-2"><strong>#{order.id}</strong><strong>{t(`payments.status.${order.status}`)}</strong></header>
        <time dateTime={order.created_at}>{formatBangkokDateTime(order.created_at)}</time>
        {pendingPayment(order) && <p>{t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}</p>}
        <p>{t(order.billing_mode === "subscription" ? "payments.recurringInitial" : "payments.oneTime")}</p>
        <PaymentDetails order={order} />
        {order.reason && <p>{t("payments.reason", { reason: order.reason })}</p>}
        {order.resolution_note && <p>{order.resolution_note}</p>}
        {order.cancelled_at && <p>{t(order.cancellation_source === "customer" ? "payments.customerCancelled" : "payments.adminCancelled")} · {formatBangkokDateTime(order.cancelled_at)}</p>}
        <PaymentActions order={order} />
      </li>)}
    </ul>
    <section data-testid="payment-invoices" className="space-y-3">
      <h2 className="section__label">{t("payments.invoices")}</h2>
      <ErrorText error={invoices.error} />
      {list.isSuccess && invoices.data?.filter(invoice => !initialInvoices.has(invoice.id)).map(invoice => <article key={invoice.id} className="plan min-w-0 space-y-2 break-words">
        <strong>#{invoice.id} · {invoice.status}</strong>
        <p>{invoice.billing_reason}</p>
        <p>{paymentAmount(invoice.total, invoice.currency)} · {t(invoice.livemode ? "payments.live" : "payments.test")}</p>
        <p>{t("payments.paidAmount", { amount: paymentAmount(invoice.amount_paid, invoice.currency) })}</p>
        {invoice.period_start && invoice.period_end && <p>{t("payments.servicePeriod")} · {formatBangkokDate(invoice.period_start)} – {formatBangkokDate(invoice.period_end)}</p>}
        {invoice.needs_attention && <p>{invoice.reason ?? t("payments.manual")}</p>}
      </article>)}
    </section>
  </section>;
}
