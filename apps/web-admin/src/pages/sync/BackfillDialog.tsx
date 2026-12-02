import { App, Button, Form, Input, Modal, Space, Typography } from "antd";
import { useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { syncApi } from "../../services/sync";

type Dates = { date_from: string; date_to: string };

export function BackfillDialog({ ruleId, maxDays, onDone, onClose }: { ruleId: number; maxDays: number; onDone: () => void; onClose: () => void }) {
  const t = useT();
  const { message } = App.useApp();
  const [form] = Form.useForm<Dates>();
  const [error, setError] = useState<unknown>(null);
  const submit = useSubmit(async () => {
    const body = await form.validateFields();
    setError(null);
    try { const result = await syncApi.backfill(ruleId, body); void message.success(t("sync.registered", { n: result.registered })); onDone(); }
    catch (e) { setError(e); }
  });
  return <Modal open title={t("sync.backfill")} onCancel={onClose} footer={null}>
    <Typography.Paragraph>{t("sync.backfillHelp", { maxDays })}</Typography.Paragraph>
    <Form form={form} layout="vertical">
      <Form.Item name="date_from" label={t("sync.startDate")} htmlFor="backfill-from" rules={[{ required: true, message: t("field.required") }]}><Input id="backfill-from" type="date" /></Form.Item>
      <Form.Item name="date_to" label={t("sync.endDate")} htmlFor="backfill-to" dependencies={["date_from"]} rules={[{ required: true, message: t("field.required") }, { validator: async (_, value: string) => { if (value && value < form.getFieldValue("date_from")) throw new Error(t("sync.dateOrder")); } }]}><Input id="backfill-to" type="date" /></Form.Item>
      <ErrorText error={error} />
      <Space><Button type="primary" aria-label={t("sync.registerBackfill")} loading={submit.pending} onClick={() => void submit.run().catch(() => {})}>{t("sync.registerBackfill")}</Button><Button onClick={onClose}>{t("common.cancel")}</Button></Space>
    </Form>
  </Modal>;
}
