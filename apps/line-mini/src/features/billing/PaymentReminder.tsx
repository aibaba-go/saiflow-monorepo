import { Link } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Alert } from "../../components/ui/alert";
import { useT } from "../../i18n";
import { formatBangkokDateTime } from "../../utils/format";
import { PaymentActions } from "./PaymentActions";
import { PaymentDetails } from "./PaymentHistory";
import { pendingPayment, usePaymentOrders } from "./payments";

export function PaymentReminder() {
  const t = useT();
  const orders = usePaymentOrders();
  const pending = orders.data?.filter(pendingPayment) ?? [];
  const order = pending.length === 1 ? pending[0] : undefined;
  return <section className="space-y-2">
    <ErrorText error={orders.error} />
    {pending.length > 0 && <Alert tone="warning">{t("payments.pendingCount", { n: pending.length })}</Alert>}
    {order && <div className="plan space-y-2"><strong>#{order.id}</strong><PaymentDetails order={order} /><p>{t("payments.deadline", { date: formatBangkokDateTime(order.payment_deadline) })}</p><PaymentActions order={order} /></div>}
    <Link className="back-home" to="/orders">{t("payments.viewOrders")}</Link>
  </section>;
}
