import { Modal, Radio, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { ErrorText } from "../components/ErrorText";
import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { currentOrgId } from "../tenants/useCurrentTenant";
import { paymentAmount, payments } from "./payments";
import type { CatalogPlan } from "./planRules";
import { planName } from "./UsageCard";

type Period = "month" | "year";

export function PlanPeriodDialog({ plan, onApply, onClose }: { plan: CatalogPlan; onApply(period: Period): Promise<void>; onClose(): void }) {
  const t = useT();
  const [period, setPeriod] = useState<Period>("month");
  const [error, setError] = useState<unknown>(null);
  const priced = (period === "month" ? plan.monthly_price : plan.yearly_price) !== null;
  const option = priced ? plan.payments?.find((p) => p.period === period) : undefined;
  const blocked = priced && !option;
  const name = planName(plan.code, t);
  const label = t(period === "month" ? "plans.periodMonth" : "plans.periodYear");
  const submit = useSubmit(async () => {
    if (blocked) return;
    setError(null);
    const org = currentOrgId();
    try {
      if (option) {
        const result = await payments.create(option);
        if (currentOrgId() === org) window.location.assign(result.payment_url);
      } else {
        await onApply(period);
      }
    } catch (err) {
      setError(err);
    }
  });
  return (
    <Modal
      open title={t("plans.choosePeriod")} onCancel={onClose} onOk={() => void submit.run()}
      okText={t(priced ? "payments.continue" : "plans.submitApplication")} cancelText={t("common.cancel")}
      okButtonProps={{ loading: submit.pending, disabled: blocked || submit.pending, autoInsertSpace: false }}
      cancelButtonProps={{ disabled: submit.pending, autoInsertSpace: false }}
      closable={!submit.pending} maskClosable={!submit.pending} keyboard={!submit.pending}
    >
      <Space direction="vertical" size="middle">
        <Radio.Group value={period} disabled={submit.pending} onChange={(event) => { setError(null); setPeriod(event.target.value as Period); }}>
          <Radio value="month">{t("plans.monthly")}</Radio>
          <Radio value="year">{t("plans.yearly")}</Radio>
        </Radio.Group>
        {option ? (
          <>
            <Typography.Text strong>{name} · {label}</Typography.Text>
            <Typography.Title level={3}>{paymentAmount(option.amount, option.currency)}</Typography.Title>
            <Tag color={option.livemode ? "green" : "orange"}>{t(option.livemode ? "payments.live" : "payments.test")}</Tag>
            <Typography.Text>{t("payments.once")}</Typography.Text>
          </>
        ) : blocked ? (
          <Typography.Text type="warning">{t("payments.periodUnavailable")}</Typography.Text>
        ) : (
          <Typography.Text strong>{t("plans.confirmTitle", { plan: name, period: label })}</Typography.Text>
        )}
        <ErrorText error={error} />
      </Space>
    </Modal>
  );
}
