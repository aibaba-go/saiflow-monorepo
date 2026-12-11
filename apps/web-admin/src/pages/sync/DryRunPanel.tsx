import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Descriptions, Input, Select, Space, Table, Typography } from "antd";
import { useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { syncApi, type SyncConfig, type SyncDryRun } from "../../services/sync";

export type DryRunPanelProps = { draft: SyncConfig; targetId: number; templateId: number; onLocate: (location: string) => void; onSuccess?: () => void };

export function DryRunPanel({ draft, targetId, templateId, onLocate, onSuccess }: DryRunPanelProps) {
  const t = useT();
  const [jobId, setJobId] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<{ fingerprint: string; data: SyncDryRun } | null>(null);
  const jobs = useQuery({ queryKey: ["sync", "sample-jobs", templateId], queryFn: () => syncApi.sampleJobs(templateId) });
  const fingerprint = JSON.stringify({ targetId, templateId, draft, jobId: jobId.trim() });
  const data = result?.fingerprint === fingerprint ? result.data : undefined;
  const run = useSubmit(async () => {
    setError(null); setResult(null);
    try {
      const response = await syncApi.dryRun({ target_id: targetId, template_id: templateId, config: draft, job_id: jobId.trim() });
      setResult({ fingerprint, data: response });
      if (response.ok) onSuccess?.();
    } catch (e) { setError(e); }
  });
  const errorStep = data?.error ? draft.steps.findIndex(step => step.key === data.error!.step) : -1;
  return <Space direction="vertical" size="middle" style={{ width: "100%" }}>
    <Alert type="info" showIcon message={t("sync.dryRunNote")} />
    <Space wrap>
      <Select aria-label={t("sync.sampleJob")} placeholder={t("sync.sampleJob")} style={{ width: 300 }} loading={jobs.isPending} value={jobId || undefined} disabled={run.pending} onChange={setJobId} options={(jobs.data?.items ?? []).map(job => ({ value: job.job_id, label: `${job.file_name} · ${job.job_id}`, title: `${job.tenant_name} · ${formatTime(job.official_at)}` }))} />
      <Input aria-label={t("sync.jobId")} placeholder={t("sync.jobId")} maxLength={100} value={jobId} disabled={run.pending} onChange={event => setJobId(event.target.value)} />
      <Button type="primary" aria-label={t("sync.runDryRun")} loading={run.pending} disabled={!jobId.trim()} onClick={() => { void run.run(); }}>{t("sync.runDryRun")}</Button>
    </Space>
    <ErrorText error={jobs.error} /><ErrorText error={error} />
    {data && <>
      <Alert showIcon type={data.ok ? "success" : "error"} message={t(data.ok ? "sync.dryRunSucceeded" : "sync.dryRunFailed")} />
      {data.steps.map((step, index) => <Card key={step.key} size="small" title={t("sync.stepNumber", { n: index + 1, name: draft.steps.find(item => item.key === step.key)?.name ?? step.key })}>
        <Space direction="vertical" style={{ width: "100%" }}>
          <Typography.Text strong>{t("sync.affectedRows", { written: step.written, deleted: step.deleted })}</Typography.Text>
          {step.rows && <ResultRows rows={step.rows} />}
          {step.sql && <Typography.Paragraph code style={{ whiteSpace: "pre-wrap" }}>{step.sql}</Typography.Paragraph>}
          {step.params && <><Typography.Text strong>{t("sync.sqlParams")}</Typography.Text><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(step.params, null, 2)}</pre></>}
          {step.views?.map(view => <div key={view.name}><Typography.Text strong>{view.name}</Typography.Text><ResultRows rows={view.rows} columns={view.columns.map(column => ({ title: `${column.name} · ${column.type}`, name: column.name }))} /></div>)}
        </Space>
      </Card>)}
      {data.error && <Card size="small" title={t("sync.lastError")}><Descriptions column={1} size="small" items={[
        { key: "step", label: t("sync.errorStep"), children: data.error.step },
        { key: "column", label: t("sync.targetColumn"), children: data.error.column ?? "—" },
        { key: "row", label: t("sync.rowNumber"), children: data.error.row_no ?? "—" },
        { key: "state", label: "SQLSTATE", children: data.error.sqlstate ?? "—" },
        { key: "message", label: t("sync.lastError"), children: data.error.message },
      ]} /><Button disabled={errorStep < 0} onClick={() => onLocate(`steps[${errorStep}]`)}>{t("sync.jumpToError")}</Button></Card>}
    </>}
  </Space>;
}

function ResultRows({ rows, columns }: { rows: Record<string, unknown>[]; columns?: { title: string; name: string }[] }) {
  const definitions = columns ?? [...new Set(rows.flatMap(row => Object.keys(row)))].map(name => ({ title: name, name }));
  return <Table size="small" pagination={false} scroll={{ x: true }} rowKey="__index" dataSource={rows.map((row, index) => ({ ...row, __index: index }))} columns={definitions.map(column => ({ title: column.title, render: (_, row) => { const value = row[column.name]; return value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value); } }))} />;
}
