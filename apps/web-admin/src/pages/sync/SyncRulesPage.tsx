import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Dropdown, Empty, Form, Input, Modal, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { ApiError } from "../../services/errors";
import { integrationApi } from "../../services/integration";
import { syncApi, syncKeys, type RuleQuery, type SyncRule, type SyncTarget } from "../../services/sync";
import { ownerLabel, templates } from "../../services/templates";
import { ApiDetailDrawer } from "./ApiDetailDrawer";
import { BackfillDialog } from "./BackfillDialog";
import { PublishDialog } from "./PublishDialog";
import { TenantPicker, tenantIdOf, type TenantChoice } from "./TenantPicker";

export function SyncRulesPage() {
  const t = useT();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const ruleCode = search.get("ruleCode") ?? "";
  const [filter, setFilter] = useState<RuleQuery>({});
  const rules = useQuery({ queryKey: [...syncKeys.rules, filter], queryFn: () => syncApi.listRules(filter), refetchInterval: query => query.state.data?.items.some(rule => rule.status === "DELETING") ? 5000 : false });
  const targets = useQuery({ queryKey: syncKeys.targets, queryFn: syncApi.listTargets });
  const templateList = useQuery({ queryKey: ["sync", "templates"], queryFn: () => templates.list({ scope: "all", tenantId: null, q: "" }) });
  const runtime = useQuery({ queryKey: syncKeys.runtime, queryFn: syncApi.getRuntime });
  const [error, setError] = useState<unknown>(null);
  const [copying, setCopying] = useState<SyncRule | null>(null);
  const [backfill, setBackfill] = useState<SyncRule | null>(null);
  const [versions, setVersions] = useState<number | null>(null);
  const [publishing, setPublishing] = useState<SyncRule | null>(null);
  const [details, setDetails] = useState<SyncRule | null>(null);
  const action = useSubmit(async (run: () => Promise<void>) => {
    setError(null);
    try { await run(); } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.status === 409) await queryClient.invalidateQueries({ queryKey: syncKeys.rules });
    }
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: syncKeys.rules });
  const visibleRules = (rules.data?.items ?? []).filter(row => !ruleCode || row.rule_code === ruleCode);
  const targetOptions = (targets.data?.items ?? []).map(row => ({ value: row.id, label: row.name }));
  const templateOptions = (templateList.data?.items ?? []).map(row => ({ value: row.id, label: row.name }));
  const statusLabel = (status: SyncRule["status"]) => t(status === "ACTIVE" ? "sync.active" : status === "PAUSED" ? "sync.paused" : status === "DELETING" ? "sync.deleting" : "sync.disabled");
  const remove = async (row: SyncRule) => {
    await action.run(async () => { const result = await syncApi.deleteRule(row.id, row.revision); await refresh(); void message.success(t(result.deleted ? "sync.deleted" : "sync.ruleDeleting")); });
  };
  const confirm = (title: string, run: () => Promise<void>) => modal.confirm({ title, okText: t("common.confirm"), cancelText: t("common.cancel"), onOk: run });

  return <Page name="syncRules" title={t("nav.syncRules")} extra={<Link to="/sync/rules/new"><Button type="primary">{t("sync.newRule")}</Button></Link>}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space wrap>
        <Input aria-label="ruleCode" placeholder="ruleCode" value={ruleCode} style={{ width: 190 }} allowClear onChange={event => { const next = new URLSearchParams(search); if (event.target.value) next.set("ruleCode", event.target.value); else next.delete("ruleCode"); setSearch(next, { replace: true }); }} />
        <Select aria-label={t("sync.target")} placeholder={t("sync.target")} style={{ width: 190 }} allowClear options={targetOptions} onChange={target_id => setFilter(current => ({ ...current, target_id }))} />
        <Select aria-label={t("sync.template")} placeholder={t("sync.template")} style={{ width: 190 }} allowClear options={templateOptions} onChange={template_id => setFilter(current => ({ ...current, template_id }))} />
        <Select aria-label={t("sync.status")} placeholder={t("sync.status")} style={{ width: 150 }} allowClear options={(["ACTIVE", "PAUSED", "DISABLED", "DELETING"] as const).map(value => ({ value, label: statusLabel(value) }))} onChange={status => setFilter(current => ({ ...current, status }))} />
        <Select aria-label={t("integration.apiStatus")} placeholder={t("integration.apiStatus")} style={{ width: 150 }} allowClear options={[{ value: "PUBLISHED", label: t("integration.published") }, { value: "UNPUBLISHED", label: t("integration.unpublished") }]} onChange={(api_status: RuleQuery["api_status"]) => setFilter(current => ({ ...current, api_status }))} />
      </Space>
      <ErrorText error={error} /><ErrorText error={targets.error} /><ErrorText error={templateList.error} />
      {rules.isPending ? <Spin /> : rules.isError ? <ErrorText error={rules.error} /> : visibleRules.length === 0 ? <Empty /> : <Table<SyncRule> rowKey="id" dataSource={visibleRules} scroll={{ x: 1500 }} columns={[
        { title: t("sync.name"), render: (_, row) => row.status === "DELETING" ? row.name : <Link to={`/sync/rules/${row.id}`}>{row.name}</Link> },
        { title: t("sync.target"), render: (_, row) => targets.data?.items.find(target => target.id === row.target_id)?.name ?? `#${row.target_id}` },
        { title: t("sync.template"), render: (_, row) => templateList.data?.items.find(template => template.id === row.template_id)?.name ?? `#${row.template_id}` },
        { title: t("sync.tenant"), render: (_, row) => row.tenant ? ownerLabel(row.tenant, t) : t("sync.allTenants") },
        { title: t("sync.stepsCount", { n: "" }), render: (_, row) => t("sync.stepsCount", { n: row.step_count }) },
        { title: t("sync.status"), render: (_, row) => <Tag color={row.status === "ACTIVE" ? "green" : row.status === "DELETING" ? "orange" : undefined}>{statusLabel(row.status)}</Tag> },
        { title: t("integration.apiStatus"), render: (_, row) => <Tag color={row.api_published ? "blue" : undefined}>{t(row.api_published ? "integration.published" : "integration.unpublished")}</Tag> },
        { title: t("integration.ruleCode"), render: (_, row) => row.rule_code ? <Space><code>{row.rule_code}</code>{row.status !== "DELETING" && <Button aria-label={t("integration.copyCode")} onClick={() => void navigator.clipboard.writeText(row.rule_code!).then(() => message.success(t("sync.saved")), () => message.error(t("integration.copyFailed")))}>{t("integration.copyCode")}</Button>}</Space> : "—" },
        { title: t("sync.version"), render: (_, row) => `v${row.version}` },
        { title: t("sync.lastSuccess"), render: (_, row) => formatTime(row.last_success_at) },
        { title: t("sync.lastFailure"), render: (_, row) => formatTime(row.last_failure_at) },
        { title: t("sync.failedCount"), dataIndex: "failed_count" },
        { title: t("sync.actions"), render: (_, row) => row.status === "DELETING" ? <ConfirmButton danger label={t("sync.deleteRuleAction")} title={t("sync.deleteRuleConfirm")} onConfirm={() => remove(row)} /> : <Space wrap>
          {row.api_published ? <ConfirmButton label={t("integration.unpublish")} title={t("integration.unpublishConfirm")} onConfirm={() => action.run(async () => { await integrationApi.publish(row.id, { published: false, revision: row.revision }); await refresh(); })} /> : <Button disabled={action.pending} onClick={() => setPublishing(row)}>{t("integration.publish")}</Button>}
          <Button onClick={() => setDetails(row)}>{t("integration.details")}</Button>
          <Dropdown trigger={["click"]} menu={{ items: [
            { key: "edit", label: <Link to={`/sync/rules/${row.id}`}>{t("sync.edit")}</Link> },
            ...([row.status === "ACTIVE" ? "PAUSED" : "ACTIVE", "DISABLED"] as const).filter(status => status !== row.status).map(status => ({ key: status, label: t(status === "ACTIVE" ? "sync.resume" : status === "PAUSED" ? "sync.pause" : "sync.disable"), disabled: action.pending, onClick: () => confirm(t("sync.ruleStatusConfirm"), () => action.run(async () => { await syncApi.setRuleStatus(row.id, { status, revision: row.revision }); await refresh(); })) })),
            { key: "copy", label: t("sync.copy"), onClick: () => setCopying(row) },
            { key: "backfill", label: t("sync.backfill"), disabled: runtime.isPending || runtime.isError, onClick: () => setBackfill(row) },
            { key: "versions", label: t("sync.versions"), onClick: () => setVersions(row.id) },
            { key: "delete", label: t("sync.deleteRuleAction"), danger: true, disabled: action.pending, onClick: () => confirm(t("sync.deleteRuleConfirm"), () => remove(row)) },
          ] }}><Button>{t("integration.more")}</Button></Dropdown>
        </Space> },
      ]} />}
    </Space>
    {copying && <CopyDialog rule={copying} targets={targets.data?.items ?? []} onClose={() => setCopying(null)} onDone={async () => { setCopying(null); await refresh(); }} />}
    {backfill && runtime.data && <BackfillDialog ruleId={backfill.id} maxDays={runtime.data.backfill_max_days} onClose={() => setBackfill(null)} onDone={() => { setBackfill(null); void refresh(); }} />}
    {versions !== null && <VersionsDialog id={versions} onClose={() => setVersions(null)} />}
    {publishing && <PublishDialog onClose={() => setPublishing(null)} onPublish={async () => { await action.run(async () => { await integrationApi.publish(publishing.id, { published: true, revision: publishing.revision }); await refresh(); }); setPublishing(null); }} />}
    {details && <ApiDetailDrawer rule={details} onClose={() => setDetails(null)} />}
  </Page>;
}

function CopyDialog({ rule, targets, onClose, onDone }: { rule: SyncRule; targets: SyncTarget[]; onClose: () => void; onDone: () => Promise<void> }) {
  const t = useT();
  const { message } = App.useApp();
  const [form] = Form.useForm<{ name: string; target_id: number; tenant: TenantChoice }>();
  const [error, setError] = useState<unknown>(null);
  const submit = useSubmit(async () => {
    const { tenant, ...body } = await form.validateFields();
    setError(null);
    try { await syncApi.copyRule(rule.id, { ...body, tenant_id: tenantIdOf(tenant) }); await onDone(); void message.success(t("sync.saved")); }
    catch (e) { setError(e); }
  });
  return <Modal open title={t("sync.copy")} onCancel={onClose} footer={null}>
    <Form form={form} layout="vertical" initialValues={{ name: t("sync.copyName", { name: rule.name }), target_id: rule.target_id, tenant: { all: rule.tenant_id === null, owner: rule.tenant } }}>
      <Form.Item name="name" label={t("sync.name")} htmlFor="copy-name" rules={[{ required: true, whitespace: true, message: t("field.required") }]}><Input id="copy-name" maxLength={100} /></Form.Item>
      <Form.Item name="target_id" label={t("sync.target")} htmlFor="copy-target" rules={[{ required: true, message: t("field.required") }]}><Select id="copy-target" options={targets.filter(target => target.status === "ENABLED").map(target => ({ value: target.id, label: target.name }))} /></Form.Item>
      <Form.Item name="tenant" label={t("sync.tenant")} htmlFor="copy-tenant" rules={[{ validator: (_, value: TenantChoice) => tenantIdOf(value) === undefined ? Promise.reject(new Error(t("sync.tenantRequired"))) : Promise.resolve() }]}><TenantPicker id="copy-tenant" /></Form.Item>
      <ErrorText error={error} />
      <Space><Button type="primary" aria-label={t("sync.createCopy")} loading={submit.pending} onClick={() => void submit.run().catch(() => {})}>{t("sync.createCopy")}</Button><Button onClick={onClose}>{t("common.cancel")}</Button></Space>
    </Form>
  </Modal>;
}

function VersionsDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const t = useT();
  const query = useQuery({ queryKey: [...syncKeys.rules, id, "versions"], queryFn: () => syncApi.ruleVersions(id) });
  return <Modal open title={t("sync.versions")} onCancel={onClose} footer={null} width={800}>
    <Typography.Paragraph>{t("sync.versionReadOnly")}</Typography.Paragraph>
    {query.isPending ? <Spin /> : query.isError ? <ErrorText error={query.error} /> : query.data.items.map(version => <section key={version.version}>
      <Typography.Title level={5}>v{version.version}</Typography.Title><Typography.Text type="secondary">{formatTime(version.created_at)} · #{version.created_by_admin_id}</Typography.Text><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(version.config, null, 2)}</pre>
    </section>)}
  </Modal>;
}
