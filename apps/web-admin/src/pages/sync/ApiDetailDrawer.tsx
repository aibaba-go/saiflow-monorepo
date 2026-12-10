import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Empty, Space, Spin, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { ApiError } from "../../services/errors";
import { integrationApi, integrationKeys, type IntegrationApp, type QueryConfig, type QueryConfiguration } from "../../services/integration";
import { syncApi, syncKeys, type SyncIssue, type SyncRule } from "../../services/sync";
import { ownerLabel } from "../../services/templates";
import { issueText } from "./issues";
import { QueryConfigEditor, queryExample } from "./QueryConfigEditor";

export function ApiDetailDrawer({ rule, onClose }: { rule: SyncRule; onClose: () => void }) {
  const t = useT();
  const { message } = App.useApp();
  const client = useQueryClient();
  const [tab, setTab] = useState("config");
  const [error, setError] = useState<unknown>(null);
  const [issues, setIssues] = useState<SyncIssue[]>([]);
  const [revision, setRevision] = useState(rule.revision);
  const query = useQuery({ queryKey: integrationKeys.config(rule.id), queryFn: () => integrationApi.getQueryConfig(rule.id) });
  const apps = useQuery({ queryKey: integrationKeys.apps, queryFn: integrationApi.listApps, enabled: tab === "apps" });
  const save = async (config: QueryConfig) => {
    setError(null);
    setIssues([]);
    try {
      const saved = await integrationApi.saveQueryConfig(rule.id, { revision, config });
      setRevision(value => value + 1);
      client.setQueryData(integrationKeys.config(rule.id), saved);
      await client.invalidateQueries({ queryKey: syncKeys.rules });
      void message.success(t("sync.saved"));
    } catch (e) {
      setError(e);
      if (e instanceof ApiError) {
        setIssues((e.details?.issues as SyncIssue[] | undefined) ?? []);
        if (e.status === 409) {
          try {
            const latest = await syncApi.getRule(rule.id);
            setRevision(latest.revision);
            await Promise.all([query.refetch(), client.invalidateQueries({ queryKey: syncKeys.rules })]);
          } catch (refreshError) { setError(refreshError); }
        }
      }
    }
  };
  const configContent = query.isPending ? <Spin /> : query.isError ? <ErrorText error={query.error} /> : <Configuration key={JSON.stringify(query.data)} current={query.data} rule={rule} onSave={save} />;
  return <Drawer open title={`${t("integration.details")} · ${rule.name}`} width={1000} onClose={onClose}>
    <ErrorText error={error} />
    {issues.map((issue, i) => <Alert key={i} type={issue.severity === "error" ? "error" : "warning"} showIcon message={issueText(t, issue).message} description={<><code>{issue.location}</code><p>{issue.fix}</p></>} style={{ marginBottom: 12 }} />)}
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: "config", label: t("integration.queryConfiguration"), children: configContent },
      { key: "docs", label: t("integration.documentation"), children: <CallDocumentation rule={rule} configuration={query.data} /> },
      { key: "apps", label: t("integration.authorizedApps"), children: apps.isPending ? <Spin /> : apps.isError ? <ErrorText error={apps.error} /> : <AuthorizedApps rule={rule} apps={apps.data.items} /> },
    ]} />
  </Drawer>;
}

function Configuration({ current, rule, onSave }: { current: QueryConfiguration; rule: SyncRule; onSave: (config: QueryConfig) => Promise<void> }) {
  const t = useT();
  const [draft, setDraft] = useState<QueryConfig>(() => current.config ?? { main: { table: "", mode: "DOCUMENT", identity_columns: [], job_column: null, tenant_column: null, synced_at_column: null, columns: [] }, children: [] });
  const submit = useSubmit(() => onSave(draft));
  return <Space direction="vertical" size="large" style={{ width: "100%" }}>
    {!current.config && <Alert type="info" message={t("integration.manualConfiguration")} />}
    {current.issues.map((issue, i) => <Alert key={i} type={issue.severity === "error" ? "error" : "warning"} message={issueText(t, issue).message} description={<><code>{issue.location}</code><p>{issue.fix}</p></>} />)}
    <QueryConfigEditor value={draft} tables={current.tables} onChange={setDraft} />
    <Button type="primary" loading={submit.pending} onClick={() => void submit.run()}>{t("integration.saveConfiguration")}</Button>
    <Typography.Text type="secondary">{t("integration.previewNote")}</Typography.Text>
    <pre aria-label={t("integration.preview")} style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(queryExample(draft, current.tables, rule.rule_code), null, 2)}</pre>
  </Space>;
}

function CallDocumentation({ rule, configuration }: { rule: SyncRule; configuration?: QueryConfiguration }) {
  const t = useT();
  const { message } = App.useApp();
  const body = { ruleCode: rule.rule_code ?? "<ruleCode>", tenantId: rule.tenant_id === null ? "<tenantId>" : String(rule.tenant_id), page: 1, pageSize: 100 };
  const request = (params: Record<string, unknown>, operation = "query") => `POST /api/integration/v1/${operation}\nContent-Type: application/json\nappid: <appid>\nappSecret: <appSecret>\n\n${JSON.stringify(params, null, 2)}`;
  const result = { ruleCode: body.ruleCode, tenantId: body.tenantId, recordId: "<recordId>", version: "<version>", attemptId: "<attemptId>" };
  const examples: [string, string][] = [
    [t("integration.docsStock"), request(body)],
    [t("integration.docsFrom"), request({ ...body, from: "2026-12-01 00:00:00" })],
    [t("integration.docsTimestamp"), request({ ...body, timestemp: 1796058000000 })],
    [t("integration.operation.retry-query"), request(body, "retry-query")],
    [t("integration.operation.confirm"), request(result, "confirm")],
    [t("integration.operation.fail"), request({ ...result, errorCode: "CLIENT_PROCESSING_FAILED" }, "fail")],
  ];
  return <section aria-label={t("integration.documentation")}>
    <Typography.Paragraph>{t("integration.lifecycleHelp")}</Typography.Paragraph>
    <Typography.Paragraph>{t("integration.docsTime")}</Typography.Paragraph>
    <Typography.Paragraph>{t("integration.docsTypes")}</Typography.Paragraph>
    {examples.map(([title, text]) => <section key={title}>
      <Typography.Title level={5}>{title}</Typography.Title>
      <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{text}</pre>
      <Button aria-label={`${t("integration.copyExample")} · ${title}`} onClick={() => void navigator.clipboard.writeText(text).then(() => message.success(t("sync.saved")), () => message.error(t("integration.copyFailed")))}>{t("integration.copyExample")}</Button>
    </section>)}
    {configuration?.config && <><Typography.Title level={5}>{t("integration.docsResponse")}</Typography.Title><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(queryExample(configuration.config, configuration.tables, rule.rule_code), null, 2)}</pre></>}
  </section>;
}

function AuthorizedApps({ rule, apps }: { rule: SyncRule; apps: IntegrationApp[] }) {
  const t = useT();
  const authorized = apps.filter(app => app.grants.some(grant => grant.rule_id === rule.id));
  return authorized.length === 0 ? <Empty description={t("integration.noAuthorizedApps")} /> : <Table<IntegrationApp> rowKey="id" dataSource={authorized} columns={[
    { title: t("integration.appName"), render: (_, app) => <Link to={`/sync/apps?appId=${app.id}`}>{app.name}</Link> },
    { title: "appid", dataIndex: "appid" },
    { title: t("sync.status"), render: (_, app) => <Tag>{t(app.enabled ? "sync.enabled" : "sync.disabled")}</Tag> },
    { title: t("integration.grants"), render: (_, app) => app.grants.filter(grant => grant.rule_id === rule.id).map(grant => ownerLabel(grant.tenant, t)).join(", ") },
    { title: t("sync.lastSuccess"), render: (_, app) => formatTime(app.last_called_at) },
  ]} />;
}
