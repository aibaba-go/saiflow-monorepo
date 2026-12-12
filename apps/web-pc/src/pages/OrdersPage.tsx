import { Alert, Space } from "antd";
import { Link } from "react-router-dom";

import { useMe } from "../auth/session";
import { PaymentHistory } from "../billing/PaymentHistory";
import { PaymentReminder } from "../billing/PaymentReminder";
import { Page } from "../components/Page";
import { useT } from "../i18n";
import { can } from "../tenants/permissions";
import { useTenant } from "../tenants/useTenant";

export function OrdersPage() {
  const t = useT();
  const { tenant } = useTenant();
  const me = useMe();
  return <Page name="orders" title={t("payments.orders")}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Link to="/plans">{t("payments.plans")}</Link>
      {can(tenant, "plan_apply") ? <Space key={`${me.data?.user_id}:${tenant?.tenant_id}`} direction="vertical" size="large" style={{ width: "100%" }}><PaymentReminder /><PaymentHistory /></Space> : <Alert type="warning" message={t("payments.forbidden")} />}
    </Space>
  </Page>;
}
