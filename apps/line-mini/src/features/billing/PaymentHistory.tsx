import { useQuery } from "@tanstack/react-query";

import { BrandLoading } from "../../components/BrandLoading";
import { ErrorText } from "../../components/ErrorText";
import { useT } from "../../i18n";
import { formatBangkokDate, formatBangkokDateTime } from "../../utils/format";
import { paymentAmount, payments, type PaymentOrder } from "./payments";
import { planName } from "./UsageCard";

export function PaymentDetails({ order }: { order: PaymentOrder }) {
  const t = useT();
  return (
    <>
      <p>{planName(order.plan_code ?? "", t)} · {t(order.period === "year" ? "plans.periodYear" : "plans.periodMonth")}</p>
      <p>{paymentAmount(order.amount, order.currency)} · {t(order.livemode ? "payments.live" : "payments.test")}</p>
      {order.subscription_ends_at && <p>{t("payments.expires", { date: formatBangkokDate(order.subscription_ends_at) })}</p>}
      {order.status === "needs_attention" && <p>{t("payments.manual")}</p>}
      {order.status === "cancelled" && <p>{t("payments.cancelledHint")}</p>}
    </>
  );
}

export function PaymentHistory({ tenantId }: { tenantId: number }) {
  const t = useT();
  const list = useQuery({ queryKey: ["payments", tenantId], queryFn: payments.list });
  return (
    <section aria-labelledby="payment-history" className="space-y-3">
      <h2 id="payment-history" className="section__label">{t("payments.history")}</h2>
      {list.isPending && <BrandLoading label={t("common.loading")} />}
      <ErrorText error={list.error} />
      {list.data?.length === 0 && <p>{t("payments.empty")}</p>}
      {list.data && list.data.length > 0 && (
        <ul className="space-y-2">
          {list.data.map((order) => (
            <li key={order.id} className="plan">
              <strong>{t(`payments.status.${order.status}`)}</strong>
              <time dateTime={order.created_at}>{formatBangkokDateTime(order.created_at)}</time>
              <PaymentDetails order={order} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
