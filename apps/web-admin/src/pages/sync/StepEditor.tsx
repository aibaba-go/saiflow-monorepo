import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Checkbox, Input, Select, Space, Spin, Typography } from "antd";
import { useEffect, useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { useT } from "../../i18n";
import { syncApi } from "../../services/sync";
import type { SyncConfig, SyncIssue, SyncSample, SyncSources, SyncStep } from "../../services/sync";
import { FieldMappingTable } from "./FieldMappingTable";
import { issueText } from "./issues";
import { SqlStepEditor } from "./SqlStepEditor";

export type StepEditorProps = { config: SyncConfig; onChange: (config: SyncConfig) => void; targetId: number; templateId: number; issues: SyncIssue[] };

export function StepEditor({ config, onChange, targetId, templateId, issues }: StepEditorProps) {
  const t = useT();
  const [jobId, setJobId] = useState<string>();
  const [jobInput, setJobInput] = useState("");
  const [validationDraft, setValidationDraft] = useState<SyncConfig | null>(null);
  const sources = useQuery({ queryKey: ["sync", "sources", templateId], queryFn: () => syncApi.templateSources(templateId) });
  const jobs = useQuery({ queryKey: ["sync", "samples", templateId], queryFn: () => syncApi.sampleJobs(templateId) });
  const sample = useQuery({ queryKey: ["sync", "sample", templateId, jobId], queryFn: () => syncApi.sampleJob(templateId, jobId!), enabled: !!jobId, retry: false });
  useEffect(() => { const timer = window.setTimeout(() => setValidationDraft(config), 500); return () => window.clearTimeout(timer); }, [config]);
  const validation = useQuery({ queryKey: ["sync", "editor-validation", targetId, templateId, validationDraft], queryFn: () => syncApi.validateRule({ target_id: targetId, template_id: templateId, config: validationDraft! }), enabled: !!validationDraft, retry: false });
  const currentIssues = [...issues, ...(validationDraft === config ? [...(validation.data?.errors ?? []), ...(validation.data?.warnings ?? [])] : [])];
  const changeStep = (index: number, step: SyncStep) => onChange({ ...config, steps: config.steps.map((item, i) => i === index ? step : item) });
  function move(from: number, to: number) {
    if (from === to) return;
    const steps = [...config.steps];
    steps.splice(to, 0, steps.splice(from, 1)[0]!);
    onChange({ ...config, steps });
  }
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Typography.Paragraph type="secondary">{t("sync.sampleHelp")}</Typography.Paragraph>
    <Space wrap><Select aria-label={t("sync.sampleJob")} placeholder={t("sync.sampleJob")} loading={jobs.isPending} value={jobId} style={{ minWidth: 300 }} allowClear options={jobs.data?.items.map(item => ({ value: item.job_id, label: `${item.file_name} · ${item.tenant_name} · ${item.job_id}` }))} onChange={id => { setJobId(id); setJobInput(id ?? ""); }} /><Input.Search aria-label={t("sync.jobId")} placeholder={t("sync.jobId")} enterButton={t("sync.loadSample")} value={jobInput} maxLength={100} onChange={event => setJobInput(event.target.value)} onSearch={value => setJobId(value.trim() || undefined)} /></Space>
    <ErrorText error={sources.error || jobs.error || sample.error || validation.error} />
    {sample.isFetching && <Spin />}
    {config.steps.map((step, index) => <div key={step.key} draggable onDragStart={event => event.dataTransfer.setData("text/plain", step.key)} onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); const from = config.steps.findIndex(item => item.key === event.dataTransfer.getData("text/plain")); if (from >= 0) move(from, index); }}>
      <Card id={`sync-step-${step.key}`} title={t("sync.stepTitle", { n: index + 1, name: step.name || step.key, table: step.table, grain: t(step.grain.kind === "DOCUMENT" ? "sync.documentGrain" : "sync.lineGrain") })} extra={<Space><Button aria-label={t("sync.moveUp")} disabled={index === 0} onClick={() => move(index, index - 1)}>{t("sync.moveUp")}</Button><Button aria-label={t("sync.moveDown")} disabled={index === config.steps.length - 1} onClick={() => move(index, index + 1)}>{t("sync.moveDown")}</Button><Button danger disabled={config.steps.length === 1} onClick={() => onChange({ ...config, steps: config.steps.filter((_, i) => i !== index) })}>{t("sync.removeStep")}</Button></Space>}>
        <StepCard step={step} onChange={value => changeStep(index, value)} targetId={targetId} templateId={templateId} sources={sources.data} sample={sample.data} jobId={jobId} issues={currentIssues.filter(issue => issue.location.startsWith(`steps[${index}]`) || issue.location.startsWith(`steps.${step.key}`))} />
        {currentIssues.filter(issue => (issue.location.startsWith(`steps[${index}]`) || issue.location.startsWith(`steps.${step.key}`)) && (step.mode !== "SQL" || !/\.sql\.(write|delete)$/.test(issue.location))).map((issue, i) => { const text = issueText(t, issue); return <Alert key={`${issue.location}-${i}`} showIcon type={issue.severity === "warning" ? "warning" : "error"} message={text.message} description={<Space direction="vertical"><Typography.Text code>{issue.location}</Typography.Text>{text.fix && <Typography.Text>{text.fix}</Typography.Text>}</Space>} style={{ marginTop: 12 }} />; })}
      </Card>
    </div>)}
    <Button disabled={config.steps.length >= 10} onClick={() => { let n = config.steps.length + 1; while (config.steps.some(item => item.key === `step_${n}`)) n++; onChange({ ...config, steps: [...config.steps, { key: `step_${n}`, name: t("sync.newStep"), table: "", mode: "FIELDS", grain: { kind: "DOCUMENT" }, write: "REPLACE", columns: [] }] }); }}>{t("sync.addStep")}</Button>
  </Space>;
}

function StepCard({ step, onChange, targetId, templateId, sources, sample, jobId, issues }: { step: SyncStep; onChange: (step: SyncStep) => void; targetId: number; templateId: number; sources?: SyncSources; sample?: SyncSample; jobId?: string; issues: SyncIssue[] }) {
  const t = useT();
  const tables = useQuery({ queryKey: ["sync", "tables", targetId], queryFn: () => syncApi.listTables(targetId) });
  const table = useQuery({ queryKey: ["sync", "table", targetId, step.table], queryFn: () => syncApi.getTable(targetId, step.table), enabled: !!step.table });
  const sql = step.sql ?? { write: "", delete: "", delete_before_write: true, on_type_error: "FAIL" as const };
  function bindColumn(kind: "link_column" | "row_no_column", column?: string) {
    const name = kind === "link_column" ? "job_id" : "row_no";
    const other = kind === "link_column" ? step.row_no_column : step.link_column;
    if (column && column === other) return;
    const columns = step.columns.filter(item => item.column !== step[kind] && item.column !== column);
    if (column) columns.push({ column, source: { kind: "sys", name } });
    onChange({ ...step, [kind]: column ?? null, columns });
  }
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Space wrap>
      <Input aria-label={t("sync.stepName")} placeholder={t("sync.stepName")} value={step.name ?? ""} onChange={event => onChange({ ...step, name: event.target.value })} />
      <Select aria-label={t("sync.targetTable")} placeholder={t("sync.targetTable")} style={{ minWidth: 220 }} value={step.table || undefined} options={tables.data?.items.map(item => ({ value: item.name, label: item.name }))} onChange={value => onChange({ ...step, table: value, columns: [], link_column: null, row_no_column: null })} />
      <Select aria-label={t("sync.stepMode")} value={step.mode} options={[{ value: "FIELDS", label: t("sync.fieldsMode") }, { value: "SQL", label: t("sync.sqlMode") }]} onChange={mode => onChange({ ...step, mode, ...(mode === "SQL" ? { sql } : {}) })} />
      <Select aria-label={t("sync.grain")} value={step.grain.kind} options={[{ value: "DOCUMENT", label: t("sync.documentGrain") }, { value: "LINE", label: t("sync.lineGrain") }]} onChange={kind => onChange({ ...step, grain: { kind, ...(kind === "LINE" ? { skip_empty_rows: true } : {}) }, row_no_column: null, columns: step.columns.filter(item => item.column !== step.row_no_column) })} />
    </Space>
    {step.grain.kind === "LINE" && <Space wrap><Select aria-label={t("sync.detailTable")} placeholder={t("sync.detailTable")} value={step.grain.table} options={sources?.tables.map(item => ({ value: item.path, label: `${item.name} · ${item.path}` }))} onChange={value => onChange({ ...step, grain: { ...step.grain, table: value }, columns: step.columns.filter(item => item.source.kind !== "row") })} /><Checkbox checked={step.grain.skip_empty_rows !== false} onChange={event => onChange({ ...step, grain: { ...step.grain, skip_empty_rows: event.target.checked } })}>{t("sync.skipEmptyRows")}</Checkbox><Select allowClear aria-label={t("sync.requireColumn")} placeholder={t("sync.requireColumn")} value={step.grain.require_column} options={sources?.tables.find(item => item.path === step.grain.table)?.columns.map(item => ({ value: item.key, label: `${item.name} · ${item.key}` }))} onChange={value => onChange({ ...step, grain: { ...step.grain, require_column: value ?? null } })} /></Space>}
    <Space wrap><Typography.Text>{t("sync.linkColumn")}</Typography.Text><Select allowClear aria-label={t("sync.linkColumn")} value={step.link_column} style={{ minWidth: 200 }} options={table.data?.columns.filter(item => item.name !== step.row_no_column).map(item => ({ value: item.name, label: item.name }))} onChange={value => bindColumn("link_column", value)} />{step.grain.kind === "LINE" && <><Typography.Text>{t("sync.rowNoColumn")}</Typography.Text><Select allowClear aria-label={t("sync.rowNoColumn")} value={step.row_no_column} options={table.data?.columns.filter(item => item.name !== step.link_column).map(item => ({ value: item.name, label: item.name }))} onChange={value => bindColumn("row_no_column", value)} /></>}{step.mode === "FIELDS" && <Select aria-label={t("sync.writeMode")} value={step.write ?? "REPLACE"} options={[{ value: "REPLACE", label: t("sync.replaceWrite") }, { value: "UPSERT", label: t("sync.upsertWrite") }]} onChange={write => onChange({ ...step, write })} />}</Space>
    <Typography.Paragraph type="secondary">{t("sync.linkHelp")}</Typography.Paragraph>
    <ErrorText error={tables.error || table.error} />
    {table.isFetching && <Spin />}
    {step.mode === "FIELDS" && sources && table.data && <FieldMappingTable step={step} table={table.data} sources={sources} sample={sample} templateId={templateId} jobId={jobId} onChange={onChange} />}
    {step.mode === "SQL" && sources && <SqlStepEditor step={step} views={sources.views} sample={sample} onChange={onChange} issues={issues} targetId={targetId} templateId={templateId} />}
  </Space>;
}
