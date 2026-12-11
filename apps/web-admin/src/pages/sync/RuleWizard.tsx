import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Form, Input, Radio, Select, Space, Spin, Steps, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { syncApi, syncKeys, type SyncConfig, type SyncIssue, type SyncRule, type SyncSources, type SyncTarget } from "../../services/sync";
import { templates, type TemplateSummary } from "../../services/templates";
import { DdlDialog } from "./DdlDialog";
import { DryRunPanel } from "./DryRunPanel";
import { StepEditor } from "./StepEditor";
import { TenantPicker, tenantIdOf, type TenantChoice } from "./TenantPicker";

type Preset = "HEADER" | "HEADER_LINES" | "LINES" | "BLANK";
const PRESETS: Preset[] = ["HEADER", "HEADER_LINES", "LINES", "BLANK"];

export function RuleWizard({ ruleId }: { ruleId?: number }) {
  const t = useT();
  const targets = useQuery({ queryKey: syncKeys.targets, queryFn: syncApi.listTargets });
  const templateList = useQuery({ queryKey: ["sync", "templates"], queryFn: () => templates.list({ scope: "all", tenantId: null, q: "" }) });
  const rule = useQuery({ queryKey: [...syncKeys.rules, ruleId], queryFn: () => syncApi.getRule(ruleId!), enabled: ruleId !== undefined });
  if (targets.isPending || templateList.isPending || (ruleId !== undefined && rule.isPending)) return <Spin />;
  if (targets.isError || templateList.isError || rule.isError) return <ErrorText error={targets.error ?? templateList.error ?? rule.error} />;
  if (ruleId === undefined && !targets.data.items.some(target => target.status === "ENABLED")) return <Page name="syncRule" title={t("sync.newRule")}><Alert type="warning" message={t("err.sync_no_target")} /><Link to="/sync/targets">{t("sync.addTarget")}</Link></Page>;
  return <Wizard key={ruleId ?? "new"} targets={targets.data.items} templates={templateList.data.items} initial={rule.data} />;
}

export function SyncRulePage() {
  const { id } = useParams();
  return <RuleWizard ruleId={id === undefined ? undefined : Number(id)} />;
}

function Wizard({ targets, templates: templateList, initial }: { targets: SyncTarget[]; templates: TemplateSummary[]; initial?: SyncRule }) {
  const t = useT();
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [current, setCurrent] = useState(initial ? 2 : 0);
  const [targetId, setTargetId] = useState<number | undefined>(initial?.target_id);
  const [templateId, setTemplateId] = useState<number | undefined>(initial?.template_id);
  const [preset, setPreset] = useState<Preset>("HEADER");
  const [mode, setMode] = useState<"FIELDS" | "SQL">("FIELDS");
  const [headerTable, setHeaderTable] = useState<string>();
  const [linesTable, setLinesTable] = useState<string>();
  const [detailTable, setDetailTable] = useState<string>();
  const [config, setConfig] = useState<SyncConfig>((initial?.config as SyncConfig | undefined) ?? { revoke: "DELETE", steps: [] });
  const [tested, setTested] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [issues, setIssues] = useState<SyncIssue[]>([]);
  const [ddl, setDdl] = useState(false);
  const [form] = Form.useForm<{ name: string; description: string; tenant: TenantChoice }>();
  const sources = useQuery({ queryKey: ["sync", "sources", templateId], queryFn: () => syncApi.templateSources(templateId!), enabled: templateId !== undefined });
  const tables = useQuery({ queryKey: ["sync", "tables", targetId], queryFn: () => syncApi.listTables(targetId!), enabled: targetId !== undefined });
  const fingerprint = JSON.stringify({ targetId, templateId, config });
  const validation = useQuery({ queryKey: ["sync", "validate-checklist", targetId, templateId, config], queryFn: () => syncApi.validateRule({ target_id: targetId!, template_id: templateId!, config }), enabled: current === 4 && targetId !== undefined && templateId !== undefined });
  const next = useSubmit(async () => {
    setError(null);
    if (current === 1) {
      try {
        const result = await syncApi.presets({ target_id: targetId!, template_id: templateId!, preset, mode, step_tables: preset === "HEADER_LINES" ? [headerTable!, linesTable!] : preset === "HEADER" ? [headerTable!] : preset === "LINES" ? [linesTable!] : [], detail_table: detailTable ?? null });
        setConfig(result.config as SyncConfig);
      } catch (e) { setError(e); return; }
    }
    setCurrent(current + 1);
  });
  const save = useSubmit(async (status: "ACTIVE" | "PAUSED") => {
    const { tenant, ...values } = await form.validateFields();
    setError(null);
    try {
      await syncApi.saveRule(initial?.id, { ...values, target_id: targetId!, template_id: templateId!, tenant_id: tenantIdOf(tenant), config, status, ...(initial ? { revision: initial.revision } : {}) });
      void message.success(t("sync.saved")); navigate("/sync/rules");
    } catch (e) { setError(e); }
  });
  const ready = current === 0 ? targetId !== undefined && templateId !== undefined : current !== 1 || preset === "BLANK" || ((preset === "LINES" || Boolean(headerTable)) && (preset === "HEADER" || (Boolean(linesTable) && Boolean(detailTable))));
  const availableTables = (tables.data?.items ?? []).map(table => ({ value: table.name, label: table.name }));
  const report = validation.data;
  const checks = [
    ["sync.checkConnection", Boolean(targets.find(target => target.id === targetId)?.last_check?.ok)],
    ["sync.checkTables", Boolean(report) && !report!.errors.some(issue => issue.code === "sync_table_missing") && config.steps.length > 0],
    ["sync.checkRequired", Boolean(report) && ![...report!.errors, ...report!.warnings].some(issue => issue.code === "sync_not_null_unmapped")],
    ["sync.checkDryRun", tested === fingerprint],
  ] as const;

  return <Page name="syncRule" title={initial?.name ?? t("sync.newRule")}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Steps current={current} items={["sync.chooseSource", "sync.choosePreset", "sync.configureSteps", "sync.previewTest", "sync.saveChecklist"].map(key => ({ title: t(key as "sync.chooseSource") }))} />
      <ErrorText error={error} />
      {current === 0 && <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <Form layout="vertical">
          <Form.Item label={t("sync.target")}><Select aria-label={t("sync.target")} value={targetId} disabled={Boolean(initial)} options={targets.filter(target => target.status === "ENABLED" || target.id === initial?.target_id).map(target => ({ value: target.id, label: target.name }))} onChange={value => { setTargetId(value); setConfig({ revoke: config.revoke, steps: [] }); setHeaderTable(undefined); setLinesTable(undefined); }} /></Form.Item>
          <Form.Item label={t("sync.template")}><Select aria-label={t("sync.template")} value={templateId} options={templateList.filter(template => template.current_version).map(template => ({ value: template.id, label: template.name }))} onChange={value => { setTemplateId(value); setDetailTable(undefined); setConfig({ revoke: config.revoke, steps: [] }); }} /></Form.Item>
        </Form>
        {sources.isFetching ? <Spin /> : sources.isError ? <ErrorText error={sources.error} /> : sources.data && <SourceSummary sources={sources.data} />}
        <Button disabled={templateId === undefined} onClick={() => setDdl(true)}>{t("sync.ddl")}</Button>
      </Space>}
      {current === 1 && <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <Space wrap>{PRESETS.map(kind => <Card key={kind} style={{ width: 230, borderColor: preset === kind ? "#1677ff" : undefined }}><Button aria-pressed={preset === kind} onClick={() => setPreset(kind)}>{t(`sync.preset.${kind}`)}</Button><Typography.Paragraph style={{ marginTop: 12 }}>{t(`sync.presetHelp.${kind}`)}</Typography.Paragraph></Card>)}</Space>
        <Radio.Group value={mode} onChange={event => setMode(event.target.value)} options={[{ value: "FIELDS", label: t("sync.fieldsMode") }, { value: "SQL", label: t("sync.sqlMode") }]} />
        <ErrorText error={tables.error} />
        {preset !== "BLANK" && <Form layout="vertical">
          {preset !== "LINES" && <Form.Item label={t("sync.headerTarget")}><Select aria-label={t("sync.headerTarget")} value={headerTable} options={availableTables} onChange={setHeaderTable} /></Form.Item>}
          {preset !== "HEADER" && <><Form.Item label={t("sync.linesTarget")}><Select aria-label={t("sync.linesTarget")} value={linesTable} options={availableTables} onChange={setLinesTable} /></Form.Item><Form.Item label={t("sync.detailTable")}><Select aria-label={t("sync.detailTable")} value={detailTable} options={(sources.data?.tables ?? []).map(table => ({ value: table.path, label: `${table.name} · ${table.path}` }))} onChange={setDetailTable} /></Form.Item></>}
        </Form>}
      </Space>}
      {current === 2 && targetId !== undefined && templateId !== undefined && <><StepEditor config={config} onChange={setConfig} targetId={targetId} templateId={templateId} issues={issues} /><Form layout="vertical"><Form.Item label={t("sync.revoke")} extra={t("sync.revokeHelp")}><Select aria-label={t("sync.revoke")} value={config.revoke} options={[{ value: "DELETE", label: t("sync.revokeDelete") }, { value: "KEEP", label: t("sync.revokeKeep") }]} onChange={revoke => setConfig({ ...config, revoke })} /></Form.Item></Form></>}
      {current === 3 && targetId !== undefined && templateId !== undefined && <DryRunPanel draft={config} targetId={targetId} templateId={templateId} onLocate={location => { setIssues([{ code: "sync_dry_run", location, message: location, fix: null, params: {}, line: null, column: null, severity: "error" }]); setCurrent(2); }} onSuccess={() => setTested(fingerprint)} />}
      {current === 4 && <>
        <Alert type="info" message={t("sync.checklistNote")} />
        {checks.map(([key, ok]) => <Alert key={key} type={ok ? "success" : "warning"} message={t("sync.checklistItem", { name: t(key), result: t(ok ? "sync.completed" : "sync.notCompleted") })} />)}
        <ErrorText error={validation.error} />
        <Form form={form} layout="vertical" initialValues={{ name: initial?.name ?? "", description: initial?.description ?? "", tenant: { all: initial?.tenant_id == null, owner: initial?.tenant ?? null } }}>
          <Form.Item label={t("sync.name")} name="name" htmlFor="rule-name" rules={[{ required: true, whitespace: true, message: t("field.required") }]}><Input id="rule-name" maxLength={100} /></Form.Item>
          <Form.Item label={t("sync.description")} name="description" htmlFor="rule-description"><Input.TextArea id="rule-description" maxLength={1000} /></Form.Item>
          <Form.Item name="tenant" label={t("sync.tenant")} htmlFor="rule-tenant" rules={[{ validator: (_, value: TenantChoice) => tenantIdOf(value) === undefined ? Promise.reject(new Error(t("sync.tenantRequired"))) : Promise.resolve() }]}><TenantPicker id="rule-tenant" /></Form.Item>
        </Form>
      </>}
      <Space wrap>
        {current > 0 && <Button disabled={next.pending || save.pending} onClick={() => setCurrent(current - 1)}>{t("sync.previous")}</Button>}
        {current < 4 ? <Button type="primary" aria-label={t("sync.next")} loading={next.pending} disabled={!ready} onClick={() => void next.run()}>{t("sync.next")}</Button> : <><Button type="primary" loading={save.pending} onClick={() => void save.run("ACTIVE").catch(() => {})}>{t("sync.saveActive")}</Button><Button loading={save.pending} onClick={() => void save.run("PAUSED").catch(() => {})}>{t("sync.savePaused")}</Button></>}
      </Space>
    </Space>
    {ddl && templateId !== undefined && <DdlDialog templateId={templateId} onClose={() => setDdl(false)} />}
  </Page>;
}

function SourceSummary({ sources }: { sources: SyncSources }) {
  return <Space direction="vertical">{sources.fields.map(field => <Typography.Text key={field.path}>{field.name} · {field.path}</Typography.Text>)}{sources.tables.map(table => <Card key={table.path} title={`${table.name} · ${table.path}`}>{table.columns.map(column => <Typography.Text key={column.path} style={{ display: "block" }}>{column.name} · {column.key}</Typography.Text>)}</Card>)}</Space>;
}
