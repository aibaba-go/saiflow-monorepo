import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Card, Form, Input, Space, Spin, Switch } from "antd";
import { useState } from "react";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { useT } from "../../i18n";
import { hasField } from "../../services/errors";
import { syncApi, syncKeys, type SyncRuntime } from "../../services/sync";

const FIELDS = [
  ["poll_seconds", 1, 60, 5], ["max_retries", 0, 20, 8],
  ["retry_first_seconds", 5, 600, 10], ["retry_max_seconds", 60, 86400, 7200],
  ["job_timeout_seconds", 5, 120, 30], ["statement_timeout_seconds", 1, 60, 10],
  ["backfill_max_days", 1, 366, 31], ["backfill_max_jobs", 1, 100000, 10000],
] as const;
type NumericField = typeof FIELDS[number][0];
type Draft = Record<NumericField, string>;

export function SyncSettingsPage() {
  const t = useT();
  const current = useQuery({ queryKey: syncKeys.runtime, queryFn: syncApi.getRuntime });
  return <Page name="syncSettings" title={t("nav.syncSettings")}>
    {current.isPending ? <Spin /> : current.isError ? <ErrorText error={current.error} /> : <RuntimeForm key={JSON.stringify(current.data)} current={current.data} />}
  </Page>;
}

function RuntimeForm({ current }: { current: SyncRuntime }) {
  const t = useT();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [form] = Form.useForm<Draft>();
  const [text, setText] = useState<Draft>(() => Object.fromEntries(FIELDS.map(([field]) => [field, String(current[field])])) as Draft);
  const [enabled, setEnabled] = useState(current.enabled);
  const [error, setError] = useState<unknown>(null);
  async function save() {
    await form.validateFields();
    setError(null);
    const body = { ...current, enabled, ...Object.fromEntries(FIELDS.map(([field]) => [field, Number(text[field])])) };
    try {
      const saved = await syncApi.saveRuntime(body);
      queryClient.setQueryData(syncKeys.runtime, saved);
      void message.success(t("sync.saved"));
    } catch (e) { setError(e); }
  }
  function restore() {
    const defaults = Object.fromEntries(FIELDS.map(([field, , , value]) => [field, String(value)])) as Draft;
    setText(defaults);
    form.setFieldsValue(defaults);
    setEnabled(true);
    setError(null);
  }
  return <Card style={{ maxWidth: 720 }}>
    <Form<Draft> form={form} initialValues={text} layout="vertical" onValuesChange={(_, values: Draft) => setText(values)}>
      <Form.Item label={t("sync.runtime.enabled")} htmlFor="sync-runtime-enabled" extra={t("sync.runtime.enabledHelp")}>
        <Switch id="sync-runtime-enabled" checked={enabled} onChange={setEnabled} />
      </Form.Item>
      {FIELDS.map(([field, min, max]) => <Form.Item key={field} name={field} label={t(`sync.runtime.${field}`)} htmlFor={`sync-runtime-${field}`} extra={t(`sync.runtime.${field}Help`)}
        validateStatus={hasField(error, field) ? "error" : undefined} help={hasField(error, field) ? t("sync.invalidField") : undefined}
        rules={[{ required: true, message: t("field.required") }, { validator: async (_: unknown, value: string) => {
          if (!/^\d+$/.test(value) || Number(value) < min || Number(value) > max) throw new Error(t("sync.invalidField"));
        } }]}>
        <Input id={`sync-runtime-${field}`} inputMode="numeric" maxLength={6} />
      </Form.Item>)}
      <Space direction="vertical" style={{ width: "100%" }}>
        <ErrorText error={error} />
        <Space wrap>
          <ConfirmButton type="primary" label={t("common.save")} title={t("sync.confirmRuntime")} onConfirm={save} />
          <Button onClick={restore}>{t("sync.restoreDefaults")}</Button>
        </Space>
      </Space>
    </Form>
  </Card>;
}
