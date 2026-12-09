import { Modal, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { ErrorText } from "../components/ErrorText";
import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { paymentAmount, payments, type PaymentOption } from "./payments";
import { planName } from "./UsageCard";

export function PayDialog({ option, onClose }: { option: PaymentOption; onClose(): void }) {
  const t = useT();
  const [error, setError] = useState<unknown>(null);
  const submit = useSubmit(async () => {
    setError(null);
    try {
      const result = await payments.create(option);
      window.location.assign(result.payment_url);
    } catch (err) { setError(err); }
  });
  return <Modal open title={t("payments.confirm")} okText={t("payments.continue")} cancelText={t("common.cancel")} onCancel={onClose} onOk={() => void submit.run()} okButtonProps={{ loading: submit.pending, disabled: submit.pending, autoInsertSpace: false }} cancelButtonProps={{ disabled: submit.pending, autoInsertSpace: false }} closable={!submit.pending} maskClosable={!submit.pending}>
    <Space direction="vertical">
      <Typography.Text strong>{planName(option.plan_code, t)} · {t(option.period === "month" ? "plans.periodMonth" : "plans.periodYear")}</Typography.Text>
      <Typography.Title level={3}>{paymentAmount(option.amount, option.currency)}</Typography.Title>
      <Tag color={option.livemode ? "green" : "orange"}>{t(option.livemode ? "payments.live" : "payments.test")}</Tag>
      <Typography.Paragraph>{t("payments.once")}</Typography.Paragraph>
      <ErrorText error={error} />
    </Space>
  </Modal>;
}
