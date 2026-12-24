import { useQueryClient } from "@tanstack/react-query";
import { Button, Form, Input, Modal, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { useT } from "../i18n";
import { paymentAmount, paymentKeys, payments, type PaymentLink } from "../services/payments";
import { ConfirmButton } from "./ConfirmButton";
import { ErrorText } from "./ErrorText";
import { fieldErrorText, formLevel } from "./FieldError";

export function PaymentLinkDialog({ code, period, link, onClose }: { code: string; period: "month" | "year"; link?: PaymentLink; onClose(): void }) {
  const t = useT();
  const client = useQueryClient();
  const [url, setUrl] = useState(link?.url ?? "");
  const [error, setError] = useState<unknown>(null);
  const field = fieldErrorText(error, "url", t);
  const save = async () => {
    setError(null);
    try {
      await payments.configure(code, period, url.trim() || null);
      await client.invalidateQueries({ queryKey: paymentKeys.links });
      onClose();
    } catch (err) { setError(err); }
  };
  return <Modal open title={t("payments.edit", { plan: code, period: t(`period.${period}`) })} onCancel={onClose} footer={<Space><Button onClick={onClose}>{t("common.cancel")}</Button><ConfirmButton type="primary" label={t("common.save")} title={t("payments.confirmSave")} onConfirm={save} /></Space>}>
    <Form layout="vertical">
      <Form.Item label={t("payments.url")} htmlFor="payment-link-url" extra={t("payments.clearHint")} validateStatus={field ? "error" : undefined} help={field}>
        <Input id="payment-link-url" value={url} onChange={(e) => setUrl(e.target.value)} />
      </Form.Item>
      {link && <><Typography.Text>{paymentAmount(link.amount, link.currency)}</Typography.Text> <Tag>{t(link.livemode ? "payments.live" : "payments.test")}</Tag><Typography.Paragraph>{link.stripe_price_id} · {t(link.interval === "year" ? "period.year" : "period.month")}</Typography.Paragraph></>}
      <ErrorText error={formLevel(error)} />
    </Form>
  </Modal>;
}
