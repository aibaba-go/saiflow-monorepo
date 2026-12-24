import { useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Radio, Space, Tag, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { ErrorText } from "../components/ErrorText";
import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { ApiError } from "../services/errors";
import { currentOrgId, useTenantChoice } from "../tenants/useCurrentTenant";
import { PaymentActions } from "./PaymentActions";
import { paymentAmount, payments, pendingPayment, usePaymentOrders } from "./payments";
import type { CatalogPlan } from "./planRules";
import { planName } from "./UsageCard";

type Period = "month" | "year";

export function PlanPeriodDialog({ plan, onApply, onClose }: { plan: CatalogPlan; onApply(period: Period): Promise<void>; onClose(): void }) {
  const t = useT();
  const client = useQueryClient();
  const orders = usePaymentOrders();
  const userId = useTenantChoice(s => s.userId);
  const [period, setPeriod] = useState<Period>("month");
  const [error, setError] = useState<unknown>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const existing = orders.data?.find(order => pendingPayment(order) && order.plan_code === plan.code && order.period === period);
  const conflict = error instanceof ApiError && error.code === "payment_pending_exists";
  const priced = (period === "month" ? plan.monthly_price : plan.yearly_price) !== null;
  const option = priced ? plan.payments?.find(p => p.period === period) : undefined;
  const blocked = priced && !option;
  const name = planName(plan.code, t);
  const label = t(period === "month" ? "plans.periodMonth" : "plans.periodYear");
  const submit = useSubmit(async () => {
    if (blocked || existing || conflict) return;
    setError(null);
    const org = currentOrgId();
    const current = () => mounted.current && currentOrgId() === org && useTenantChoice.getState().userId === userId;
    try {
      if (option) {
        const result = await payments.create(option);
        void client.invalidateQueries({ queryKey: ["payments"] });
        if (current()) window.location.assign(result.payment_url);
      } else {
        await onApply(period);
      }
    } catch (err) {
      if (current()) {
        setError(err);
        void client.invalidateQueries({ queryKey: ["payments"] });
      }
    }
  });
  return <Modal open title={t("plans.choosePeriod")} onCancel={onClose} onOk={() => void submit.run()}
    footer={existing || conflict ? null : undefined}
    okText={t(priced ? "payments.continue" : "plans.submitApplication")} cancelText={t("common.cancel")}
    okButtonProps={{ loading: submit.pending, disabled: blocked || submit.pending, autoInsertSpace: false }}
    cancelButtonProps={{ disabled: submit.pending, autoInsertSpace: false }} closable={!submit.pending} maskClosable={!submit.pending} keyboard={!submit.pending}>
    <Space direction="vertical" size="middle">
      <Radio.Group value={period} disabled={submit.pending} onChange={event => { setError(null); setPeriod(event.target.value as Period); }}>
        <Radio value="month">{t("plans.monthly")}</Radio><Radio value="year">{t("plans.yearly")}</Radio>
      </Radio.Group>
      {existing || conflict ? <>
        <Alert type="warning" message={t("payments.pendingExists")} />
        {existing && <><Typography.Text strong>#{existing.id} · {name} · {label}</Typography.Text><Typography.Text>{paymentAmount(existing.amount, existing.currency)} · {t(existing.livemode ? "payments.live" : "payments.test")}</Typography.Text><PaymentActions order={existing} /></>}
        <Link to="/orders">{t("payments.viewOrders")}</Link>
      </> : option ? <>
        <Typography.Text strong>{name} · {label}</Typography.Text>
        <Typography.Title level={3}>{paymentAmount(option.amount, option.currency)}</Typography.Title>
        <Tag color={option.livemode ? "green" : "orange"}>{t(option.livemode ? "payments.live" : "payments.test")}</Tag>
        <Typography.Text>{t("payments.recurring")}</Typography.Text>
      </> : blocked ? <Typography.Text type="warning">{t("payments.periodUnavailable")}</Typography.Text> : <Typography.Text strong>{t("plans.confirmTitle", { plan: name, period: label })}</Typography.Text>}
      <ErrorText error={error} />
    </Space>
  </Modal>;
}
