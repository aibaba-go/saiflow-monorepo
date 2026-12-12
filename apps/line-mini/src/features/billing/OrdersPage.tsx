import { useState } from "react";
import { Link } from "react-router-dom";

import { BrandLoading } from "../../components/BrandLoading";
import { ErrorText } from "../../components/ErrorText";
import { Alert } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { useT } from "../../i18n";
import { useSession } from "../../stores/session";
import { formatBangkokDateTime } from "../../utils/format";
import { can } from "../tenants/permissions";
import { TenantSwitcher } from "../tenants/TenantSwitcher";
import { useCurrentTenant } from "../tenants/useCurrentTenant";
import { PaymentActions } from "./PaymentActions";
import { PaymentDetails } from "./PaymentHistory";
import { PaymentReminder } from "./PaymentReminder";
import { pendingPayment, usePaymentOrders } from "./payments";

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
  const [filter, setFilter] = useState("all");
  const rows = list.data?.filter(order => filter === "all" || (filter === "closed" ? ["cancelled", "expired"].includes(order.status) : order.status === filter))
    .sort((a, b) => Number(pendingPayment(b)) - Number(pendingPayment(a)) || Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id);
  return <section className="space-y-3">
    <PaymentReminder />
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
        <PaymentDetails order={order} />
        {order.reason && <p>{t("payments.reason", { reason: order.reason })}</p>}
        {order.resolution_note && <p>{order.resolution_note}</p>}
        {order.cancelled_at && <p>{t(order.cancellation_source === "customer" ? "payments.customerCancelled" : "payments.adminCancelled")} · {formatBangkokDateTime(order.cancelled_at)}</p>}
        <PaymentActions order={order} />
      </li>)}
    </ul>
  </section>;
}
