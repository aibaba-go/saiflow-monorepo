import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Empty, Form, Input, Modal, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { useState } from "react";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { useSubmit } from "../../hooks/useSubmit";
import { isMessageKey, useT, type MessageKey } from "../../i18n";
import { ApiError, hasField } from "../../services/errors";
import { syncApi, syncKeys, type SyncCheck, type SyncTarget, type SyncTargetInput } from "../../services/sync";

type Draft = Omit<SyncTargetInput, "port"> & { port: string };
const blank: Draft = { name: "", description: "", host: "", port: "5432", database: "", schema: "public", username: "", password: "", reader_username: "", reader_password: "", ssl_mode: "disable" };

export function SyncTargetsPage() {
  const t = useT();
  const queryClient = useQueryClient();
  const targets = useQuery({ queryKey: syncKeys.targets, queryFn: syncApi.listTargets });
  const [editing, setEditing] = useState<{ draft: Draft; target?: SyncTarget } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const action = useSubmit(async (run: () => Promise<void>) => {
    setError(null);
    try { await run(); } catch (e) { setError(e); }
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: syncKeys.targets });
  const referenced = error instanceof ApiError && ["sync_target_in_use", "sync_target_location_in_use"].includes(error.code)
    ? error.details?.rules as { id: number; name: string }[] | undefined : undefined;

  return (
    <Page name="syncTargets" title={t("nav.syncTargets")} extra={<Space wrap>
      <Button onClick={() => setEditing({ draft: { ...blank } })}>{t("sync.addTarget")}</Button>
      <Button type="primary" loading={action.pending} onClick={() => void action.run(async () => {
        const defaults = await syncApi.targetDefaults();
        setEditing({ draft: { ...blank, ...defaults, port: String(defaults.port) } });
      })}>{t("sync.addDefault")}</Button>
    </Space>}>
      <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <ErrorText error={error} />
        {referenced && <ul>{referenced.map(rule => <li key={rule.id}>{rule.name}</li>)}</ul>}
        {targets.isPending ? <Spin /> : targets.isError ? <ErrorText error={targets.error} /> : targets.data.items.length === 0 ? (
          <Empty description={<Space direction="vertical">
            <span>{t("sync.emptyTargets")}</span>
            <a href="https://github.com/aibaba-go/saiflow-monorepo/blob/develop/docs/deployment/README.md" target="_blank" rel="noopener noreferrer">{t("sync.deployment")}</a>
          </Space>} />
        ) : <Table<SyncTarget> rowKey="id" dataSource={targets.data.items} scroll={{ x: 950 }} columns={[
          { title: t("sync.name"), dataIndex: "name", render: (name: string, row) => <Space direction="vertical" size={0}><strong>{name}</strong><Typography.Text type="secondary">{row.description}</Typography.Text></Space> },
          { title: t("sync.database"), render: (_, row) => <span>{row.host}:{row.port}/{row.database} · {row.schema}</span> },
          { title: t("sync.username"), dataIndex: "username" },
          { title: t("sync.status"), render: (_, row) => <Tag color={row.status === "ENABLED" ? "green" : undefined}>{t(row.status === "ENABLED" ? "sync.enabled" : "sync.disabled")}</Tag> },
          { title: t("sync.rulesCount"), dataIndex: "rule_count" },
          { title: t("sync.lastCheck"), render: (_, row) => row.last_check ? <Tag color={row.last_check.ok ? "green" : "red"}>{t(row.last_check.ok ? "sync.passed" : "sync.failed")}</Tag> : "—" },
          { title: t("sync.actions"), render: (_, row) => <Space wrap>
            <Button disabled={action.pending} onClick={() => void action.run(async () => {
              const target = await syncApi.getTarget(row.id);
              setEditing({ target, draft: { ...blank, ...target, port: String(target.port), password: "", reader_username: target.reader_username ?? "", reader_password: "" } });
            })}>{t("sync.edit")}</Button>
            <ConfirmButton label={t(row.status === "ENABLED" ? "sync.disable" : "sync.enable")} title={t("sync.statusConfirm")} onConfirm={async () => {
              await action.run(async () => { await syncApi.setTargetStatus(row.id, { status: row.status === "ENABLED" ? "DISABLED" : "ENABLED", revision: row.revision }); await refresh(); });
            }} />
            <ConfirmButton danger label={t("sync.delete")} title={t("sync.deleteTargetConfirm")} description={t("sync.deleteTargetNote")} onConfirm={async () => {
              await action.run(async () => { await syncApi.deleteTarget(row.id); await refresh(); });
            }} />
          </Space> },
        ]} />}
      </Space>
      {editing && <TargetForm initial={editing.draft} target={editing.target} onClose={() => setEditing(null)} onSaved={async () => { setEditing(null); await refresh(); }} />}
    </Page>
  );
}

function TargetForm({ initial, target, onClose, onSaved }: { initial: Draft; target?: SyncTarget; onClose: () => void; onSaved: () => Promise<void> }) {
  const t = useT();
  const { message } = App.useApp();
  const [form] = Form.useForm<Draft>();
  const [draft, setDraft] = useState(initial);
  const [report, setReport] = useState<SyncCheck | null>(null);
  const [tested, setTested] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const fingerprint = JSON.stringify(draft);
  const locationLocked = !!target?.rule_count;
  const input = (): SyncTargetInput => {
    const { name, description, host, port, database, schema, username, password, reader_username, reader_password, ssl_mode } = draft;
    return { name, description, host, port: Number(port), database, schema, username, password, reader_username: reader_username || null, reader_password: reader_password ?? null, ssl_mode, ...(target ? { id: target.id, revision: target.revision } : {}) };
  };
  const test = useSubmit(async () => {
    await form.validateFields();
    setError(null);
    setReport(null);
    setTested(null);
    try {
      const result = await syncApi.testTarget(input());
      setReport(result);
      if (result.ok) setTested(fingerprint);
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.code === "sync_target_check_failed") setReport(e.details as SyncCheck);
    }
  });
  const save = useSubmit(async () => {
    await form.validateFields();
    setError(null);
    try { await syncApi.saveTarget(target?.id, input()); await onSaved(); void message.success(t("sync.saved")); }
    catch (e) { setError(e); setTested(null); }
  });
  const textField = (name: "name" | "description" | "host" | "port" | "database" | "schema" | "username" | "password" | "reader_username" | "reader_password") => {
    const passwordField = name === "password" || name === "reader_password";
    const configured = name === "reader_password" ? target?.reader_configured : target?.password_configured;
    const required = !["description", "reader_username", "reader_password"].includes(name) && (name !== "password" || !configured);
    const rules = name === "port" ? [{ required: true, message: t("field.required") }, { validator: async (_: unknown, value: string) => {
      if (!/^\d+$/.test(value) || Number(value) < 1 || Number(value) > 65535) throw new Error(t("sync.portHelp"));
    } }] : [{ required, whitespace: !passwordField, message: t("field.required") }];
    return <Form.Item key={name} name={name} label={t(`sync.${name}`)} htmlFor={`sync-${name}`} extra={t(`sync.${name}Help`)} rules={rules}
      validateStatus={hasField(error, name) ? "error" : undefined} help={hasField(error, name) ? t("sync.invalidField") : undefined}>
      {passwordField ? <Input.Password id={`sync-${name}`} autoComplete="new-password" placeholder={configured ? t("sync.passwordSet") : undefined} />
        : <Input id={`sync-${name}`} disabled={locationLocked && ["host", "port", "database", "schema"].includes(name)} inputMode={name === "port" ? "numeric" : undefined} maxLength={name === "description" ? 1000 : name === "host" ? 253 : name === "name" ? 100 : name === "port" ? 5 : 63} />}
    </Form.Item>;
  };

  return <Modal open title={t(target ? "sync.editTarget" : "sync.addTarget")} onCancel={onClose} footer={null} width={720}>
    <Form<Draft> form={form} initialValues={initial} layout="vertical" onValuesChange={(_, values: Draft) => setDraft(values)}>
      {locationLocked && <Alert type="info" showIcon message={t("sync.targetLocationLocked")} style={{ marginBottom: 16 }} />}
      {(["name", "description", "host", "port", "database", "schema", "username", "password", "reader_username", "reader_password"] as const).map(textField)}
      <Form.Item name="ssl_mode" label={t("sync.ssl")} htmlFor="sync-ssl" extra={t("sync.sslHelp")}><Select id="sync-ssl" options={["disable", "require", "verify-full"].map(value => ({ value, label: value }))} /></Form.Item>
      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        <Alert type="info" showIcon message={t("sync.testBeforeSave")} />
        <ErrorText error={error} />
        {report && <div>{(report.items ?? []).map(item => {
          const key = `sync.check.${item.code}`;
          return <div key={item.code} style={{ marginBottom: 12 }}>
            <Tag color={item.skipped ? undefined : item.ok ? "green" : "red"}>{t(item.skipped ? "sync.skipped" : item.ok ? "sync.passed" : "sync.failed")}</Tag>
            <strong>{isMessageKey(key) ? t(key as MessageKey) : item.code}</strong>
            <div>{item.detail}</div>
            {item.fix && <Typography.Paragraph code copyable>{item.fix}</Typography.Paragraph>}
          </div>;
        })}</div>}
        {tested && tested !== fingerprint && <Alert type="warning" message={t("sync.retest")} />}
        <Space wrap>
          <Button aria-label={t("sync.test")} loading={test.pending} disabled={save.pending} onClick={() => void test.run().catch(() => {})}>{t("sync.test")}</Button>
          <Button type="primary" loading={save.pending} disabled={!report?.ok || tested !== fingerprint || test.pending} onClick={() => void save.run().catch(() => {})}>{t("common.save")}</Button>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
        </Space>
      </Space>
    </Form>
  </Modal>;
}
