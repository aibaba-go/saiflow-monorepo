import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Empty, Form, Input, Modal, Radio, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { ApiError, hasField } from "../../services/errors";
import { integrationApi, integrationKeys, type AppUpdate, type IntegrationApp } from "../../services/integration";
import { syncApi, syncKeys } from "../../services/sync";
import { ownerLabel, type Owner } from "../../services/templates";
import { OwnerSelect } from "../TemplatesPage";
import { IntegrationCallExampleDialog } from "./IntegrationCallExampleDialog";

type Draft = { name: string; description: string; rate_per_minute: string; max_concurrency: string; retry_limit: string; grants: { owner: Owner | null; rule_id?: number }[] };

export function IntegrationAppsPage() {
  const t = useT();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [search] = useSearchParams();
  const apps = useQuery({ queryKey: integrationKeys.apps, queryFn: integrationApi.listApps });
  const [editing, setEditing] = useState<{ app?: IntegrationApp } | null>(null);
  const [rotating, setRotating] = useState<IntegrationApp | null>(null);
  const [exampleAppId, setExampleAppId] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: integrationKeys.apps });
  const conflict = async (e: unknown) => { setError(e); await refresh(); };
  const action = useSubmit(async (run: () => Promise<void>) => {
    setError(null);
    try { await run(); }
    catch (e) { setError(e); if (e instanceof ApiError && e.status === 409) await refresh(); }
  });
  const copy = async (value: string) => {
    try { await navigator.clipboard.writeText(value); void message.success(t("integration.copied")); }
    catch { void message.error(t("integration.copyFailed")); }
  };

  return <Page name="integrationApps" title={t("nav.integrationApps")} extra={<Button type="primary" onClick={() => { setError(null); setEditing({}); }}>{t("integration.newApp")}</Button>}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <ErrorText error={error} />
      {apps.isPending ? <div role="status" aria-label={t("integration.loadingApps")}><Spin /></div>
        : apps.isError ? <ErrorText error={apps.error} />
        : !apps.data.items.length ? <Empty description={t("integration.emptyApps")} />
        : <Table<IntegrationApp> rowKey="id" dataSource={apps.data.items} scroll={{ x: 1400 }}
          rowClassName={row => search.get("appId") === String(row.id) ? "ant-table-row-selected" : ""} columns={[
            { title: t("integration.internalId"), dataIndex: "id" },
            { title: t("integration.appName"), render: (_, row) => <Space direction="vertical" size={0}><strong>{row.name}</strong><span>{row.description}</span></Space> },
            { title: "appid / appSecret", render: (_, row) => <Space direction="vertical" style={{ maxWidth: 340 }}>
              <Typography.Text code style={{ overflowWrap: "anywhere", whiteSpace: "normal" }}>{row.appid}</Typography.Text>
              <Button onClick={() => void copy(row.appid)}>{t("integration.copyAppid")}</Button>
              <Typography.Text code style={{ overflowWrap: "anywhere", whiteSpace: "normal" }}>{row.app_secret}</Typography.Text>
              <Button onClick={() => void copy(row.app_secret)}>{t("integration.copySecret")}</Button>
            </Space> },
            { title: t("sync.status"), render: (_, row) => <Tag color={row.enabled ? "green" : undefined}>{t(row.enabled ? "sync.enabled" : "sync.disabled")}</Tag> },
            { title: t("integration.grants"), render: (_, row) => <Space direction="vertical">{row.grants.map(grant => <span key={`${grant.tenant_id}:${grant.rule_id}`}>
              {ownerLabel(grant.tenant, t)} · {grant.rule_name} · {grant.rule_code}
            </span>)}</Space> },
            { title: t("integration.rate"), dataIndex: "rate_per_minute" },
            { title: t("integration.concurrency"), dataIndex: "max_concurrency" },
            { title: t("integration.retryLimit"), dataIndex: "retry_limit" },
            { title: t("integration.lastCalled"), render: (_, row) => formatTime(row.last_called_at) },
            { title: t("sync.actions"), render: (_, row) => <Space direction="vertical">
              <Button onClick={() => setExampleAppId(row.id)}>{t("integration.callExample")}</Button>
              <Button disabled={action.pending} onClick={() => void action.run(async () => { setEditing({ app: await integrationApi.getApp(row.id) }); })}>{t("sync.edit")}</Button>
              <Button disabled={action.pending} onClick={() => { setError(null); setRotating(row); }}>{t("integration.rotate")}</Button>
              <ConfirmButton label={t(row.enabled ? "sync.disable" : "sync.enable")} title={t("integration.appStatusConfirm")} disabled={action.pending}
                onConfirm={() => action.run(async () => { await integrationApi.setAppStatus(row.id, { enabled: !row.enabled, revision: row.revision }); await refresh(); })} />
              <Link to={`/sync/monitor?appId=${row.id}`}>{t("integration.callLogs")}</Link>
              <Link to={`/sync/consumptions?appId=${row.id}`}>{t("nav.consumptionRecords")}</Link>
              <Link to={`/sync/consumption-monitor?appId=${row.id}`}>{t("nav.consumptionMonitor")}</Link>
            </Space> },
          ]} />}
    </Space>
    {editing && <AppEditor app={editing.app} onClose={() => setEditing(null)} onSaved={refresh} onConflict={conflict} />}
    {rotating && <RotateDialog app={rotating} onClose={() => setRotating(null)} onSaved={refresh} onConflict={conflict} />}
    {exampleAppId !== null && <IntegrationCallExampleDialog key={exampleAppId} appId={exampleAppId} onClose={() => setExampleAppId(null)} />}
  </Page>;
}

function AppEditor({ app, onClose, onSaved, onConflict }: { app?: IntegrationApp; onClose: () => void; onSaved: () => Promise<unknown>; onConflict: (error: unknown) => Promise<void> }) {
  const t = useT();
  const { message } = App.useApp();
  const [form] = Form.useForm<Draft>();
  const [error, setError] = useState<unknown>(null);
  const rules = useQuery({ queryKey: syncKeys.rules, queryFn: () => syncApi.listRules() });
  const initial: Draft = { name: app?.name ?? "", description: app?.description ?? "", rate_per_minute: String(app?.rate_per_minute ?? 60), max_concurrency: String(app?.max_concurrency ?? 2), retry_limit: String(app?.retry_limit ?? 3), grants: app?.grants.map(g => ({ owner: g.tenant, rule_id: g.rule_id })) ?? [] };
  const options = new Map((rules.data?.items ?? []).filter(r => r.rule_code && r.status !== "DELETING" && r.api_published).map(r => [r.id, { value: r.id, label: `${r.name} · ${r.rule_code}` }]));
  for (const grant of app?.grants ?? []) if (!options.has(grant.rule_id)) options.set(grant.rule_id, { value: grant.rule_id, label: `${grant.rule_name} · ${grant.rule_code} · ${t("integration.unpublished")}` });
  const save = useSubmit(async (values: Draft) => {
    setError(null);
    const body: Omit<AppUpdate, "revision"> = { name: values.name, description: values.description, rate_per_minute: Number(values.rate_per_minute), max_concurrency: Number(values.max_concurrency), retry_limit: Number(values.retry_limit), grants: values.grants.map(g => ({ tenant_id: g.owner!.tenant_id, rule_id: g.rule_id! })) };
    try {
      if (app) await integrationApi.updateApp(app.id, { ...body, revision: app.revision });
      else await integrationApi.createApp({ ...body, enabled: true });
      await onSaved(); onClose(); void message.success(t("sync.saved"));
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.status === 409) { await onConflict(e); onClose(); }
    }
  });
  const integerRules = (max: number, min = 1) => [{ required: true, message: t("field.required") }, { validator: async (_: unknown, value: string) => {
    if (!/^\d+$/.test(value) || Number(value) < min || Number(value) > max) throw new Error(`${min}–${max}`);
  } }];
  return <Modal open width={760} title={t(app ? "sync.edit" : "integration.newApp")} footer={null} onCancel={onClose} closable={!save.pending} maskClosable={!save.pending}>
    <Form<Draft> form={form} initialValues={initial} layout="vertical" onFinish={values => void save.run(values)}>
      <Form.Item name="name" label={t("integration.appName")} rules={[{ required: true, whitespace: true, message: t("field.required") }]} validateStatus={hasField(error, "name") ? "error" : undefined}><Input maxLength={100} /></Form.Item>
      <Form.Item name="description" label={t("sync.description")}><Input.TextArea maxLength={1000} /></Form.Item>
      <Form.Item name="rate_per_minute" label={t("integration.rate")} rules={integerRules(100000)} validateStatus={hasField(error, "rate_per_minute") ? "error" : undefined}><Input inputMode="numeric" /></Form.Item>
      <Form.Item name="max_concurrency" label={t("integration.concurrency")} rules={integerRules(100)} validateStatus={hasField(error, "max_concurrency") ? "error" : undefined}><Input inputMode="numeric" /></Form.Item>
      <Form.Item name="retry_limit" label={t("integration.retryLimit")} extra={t("integration.retryLimitHelp")} rules={integerRules(100, 0)} validateStatus={hasField(error, "retry_limit") ? "error" : undefined}><Input inputMode="numeric" /></Form.Item>
      <ErrorText error={rules.error} />
      <Form.List name="grants" rules={[{ validator: async (_, grants: Draft["grants"]) => {
        const pairs = grants.map(g => `${g.owner?.tenant_id}:${g.rule_id}`);
        if (new Set(pairs).size !== pairs.length) throw new Error(t("err.integration_app_invalid"));
      } }]}>{(fields, { add, remove }, meta) => <Space direction="vertical" style={{ width: "100%" }}>
        {fields.map(field => <section role="group" aria-label={t("integration.grantPair", { n: field.name + 1 })} key={field.key} style={{ border: "1px solid #d9d9d9", padding: 16, borderRadius: 8 }}>
          <Form.Item name={[field.name, "owner"]} label={t("sync.tenant")} htmlFor={`grant-tenant-${field.key}`} rules={[{ required: true, message: t("field.required") }]}>
            <OwnerSelect id={`grant-tenant-${field.key}`} value={null} onChange={() => {}} />
          </Form.Item>
          <Form.Item name={[field.name, "rule_id"]} label={t("integration.publishedRule")} htmlFor={`grant-rule-${field.key}`} rules={[{ required: true, message: t("field.required") }]}>
            <Select id={`grant-rule-${field.key}`} loading={rules.isPending} options={[...options.values()]} showSearch optionFilterProp="label" />
          </Form.Item>
          <Button onClick={() => remove(field.name)} disabled={save.pending}>{t("integration.removeGrant")}</Button>
        </section>)}
        <Form.ErrorList errors={meta.errors} />
        <Button onClick={() => add({ owner: null })} disabled={save.pending}>{t("integration.addGrant")}</Button>
      </Space>}</Form.List>
      <ErrorText error={error} />
      <Space style={{ marginTop: 24 }}><Button type="primary" htmlType="submit" loading={save.pending}>{t("integration.saveApp")}</Button><Button disabled={save.pending} onClick={onClose}>{t("common.cancel")}</Button></Space>
    </Form>
  </Modal>;
}

function RotateDialog({ app, onClose, onSaved, onConflict }: { app: IntegrationApp; onClose: () => void; onSaved: () => Promise<unknown>; onConflict: (error: unknown) => Promise<void> }) {
  const t = useT();
  const [chosen, setChosen] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const save = useSubmit(async (values: { expiry?: string }) => {
    setError(null);
    try { await integrationApi.rotateSecret(app.id, { previous_expires_at: chosen ? values.expiry! : null, revision: app.revision }); await onSaved(); onClose(); }
    catch (e) { setError(e); if (e instanceof ApiError && e.status === 409) { await onConflict(e); onClose(); } }
  });
  return <Modal open title={t("integration.rotate")} footer={null} onCancel={onClose} closable={!save.pending} maskClosable={!save.pending}>
    <Alert type="warning" showIcon message={t("integration.rotateNote")} style={{ marginBottom: 16 }} />
    <Radio.Group value={chosen} onChange={event => setChosen(event.target.value)}><Space direction="vertical"><Radio value={false}>{t("integration.expireNow")}</Radio><Radio value={true}>{t("integration.expireAt")}</Radio></Space></Radio.Group>
    <Form layout="vertical" onFinish={values => void save.run(values)} style={{ marginTop: 16 }}>
      {chosen && <Form.Item name="expiry" label={t("integration.previousExpires")} extra={t("integration.expiryHelp")} validateStatus={hasField(error, "previous_expires_at") ? "error" : undefined} rules={[{ required: true, message: t("field.required") }, { validator: async (_, value: string) => {
        if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value) || !Number.isFinite(Date.parse(value))) throw new Error(t("integration.expiryHelp"));
      } }]}><Input /></Form.Item>}
      <ErrorText error={error} />
      <Space><Button type="primary" htmlType="submit" loading={save.pending}>{t("integration.rotate")}</Button><Button disabled={save.pending} onClick={onClose}>{t("common.cancel")}</Button></Space>
    </Form>
  </Modal>;
}
