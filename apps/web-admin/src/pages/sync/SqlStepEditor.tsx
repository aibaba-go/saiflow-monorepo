import { PostgreSQL, sql as sqlLanguage } from "@codemirror/lang-sql";
import CodeMirror, { Decoration, EditorView } from "@uiw/react-codemirror";
import { Alert, Button, Card, Col, Dropdown, Modal, Row, Select, Space, Switch, Table, Typography } from "antd";
import { useRef, useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { syncApi } from "../../services/sync";
import type { SyncIssue, SyncSample, SyncSources, SyncStep } from "../../services/sync";
import { issueText } from "./issues";

export type SqlStepEditorProps = { step: SyncStep; views: SyncSources["views"]; sample?: SyncSample; onChange: (step: SyncStep) => void; issues: SyncIssue[]; targetId: number; templateId: number };
type SqlField = "write" | "delete";
const quote = (identifier: string) => `"${identifier.replaceAll('"', '""')}"`;

export function SqlStepEditor({ step, views, sample, onChange, issues, targetId, templateId }: SqlStepEditorProps) {
  const t = useT();
  const editors = useRef<Partial<Record<SqlField, EditorView>>>({});
  const active = useRef<SqlField>("write");
  const [sampleView, setSampleView] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const sql = step.sql ?? { write: "", delete: "", delete_before_write: true, on_type_error: "FAIL" as const };
  const generate = useSubmit(async () => {
    setError(null);
    try {
      const example = await syncApi.sqlExample({ target_id: targetId, template_id: templateId, table: step.table, detail_table: step.grain.kind === "LINE" ? step.grain.table ?? null : null });
      onChange({ ...step, sql: { ...sql, write: example.write, delete: example.delete } });
    } catch (e) { setError(e); }
  });
  function insert(text: string, field = active.current) {
    const editor = editors.current[field];
    if (!editor) return;
    const { from, to } = editor.state.selection.main;
    editor.dispatch({ changes: { from, to, insert: text }, selection: { anchor: from + text.length } });
    editor.focus();
  }
  function editor(field: SqlField) {
    const fieldIssues = issues.filter(issue => issue.location.endsWith(`.sql.${field}`));
    return <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text strong>{t(field === "write" ? "sync.writeSql" : "sync.deleteSql")}</Typography.Text>
      <CodeMirror value={sql[field]} height={field === "write" ? "240px" : "150px"} basicSetup={{ lineNumbers: true, foldGutter: false }} onCreateEditor={view => { editors.current[field] = view; }} onFocus={() => { active.current = field; }} onChange={value => onChange({ ...step, sql: { ...sql, [field]: value } })} extensions={[
        sqlLanguage({ dialect: PostgreSQL, schema: Object.fromEntries(views.map(view => [view.name, view.columns.map(column => column.name)])) }),
        EditorView.contentAttributes.of({ "aria-label": t(field === "write" ? "sync.writeSql" : "sync.deleteSql"), "aria-invalid": String(fieldIssues.some(issue => issue.severity === "error")) }),
        EditorView.theme({ ".sync-sql-error-line": { backgroundColor: "#fff1f0" }, ".sync-sql-error": { textDecoration: "underline wavy #ff4d4f" } }),
        EditorView.decorations.compute(["doc"], state => {
          const ranges = fieldIssues.filter(issue => issue.line && issue.line <= state.doc.lines).flatMap(issue => {
            const line = state.doc.line(issue.line!);
            const from = Math.min(line.to, line.from + Math.max(0, (issue.column ?? 1) - 1));
            return [Decoration.line({ class: "sync-sql-error-line" }).range(line.from), ...(from < line.to ? [Decoration.mark({ class: "sync-sql-error" }).range(from, from + 1)] : [])];
          });
          return Decoration.set(ranges, true);
        }),
      ]} />
      {fieldIssues.map((issue, index) => { const text = issueText(t, issue); return <Alert key={index} showIcon type={issue.severity === "warning" ? "warning" : "error"} message={text.message} description={<Space direction="vertical">{issue.line && <Typography.Text>{t("sync.sqlPosition", { line: issue.line, column: issue.column ?? 1 })}</Typography.Text>}{text.fix && <Typography.Text>{text.fix}</Typography.Text>}</Space>} />; })}
    </Space>;
  }
  const documentView = views.find(view => view.columns.some(column => column.source === "sys.job_id") && !view.columns.some(column => column.source === "sys.row_no"));
  const lineView = step.grain.kind === "LINE" ? views.find(view => view.name === `src_${step.grain.table?.replaceAll(".", "__")}`) : undefined;
  const documentJob = documentView?.columns.find(column => column.source === "sys.job_id");
  const lineJob = lineView?.columns.find(column => column.source === "sys.job_id");
  const lineRow = lineView?.columns.find(column => column.source === "sys.row_no");
  const link = step.link_column ? quote(step.link_column) : null;
  const target = quote(step.table);
  const header = link && documentView && documentJob ? `INSERT INTO ${target} (${link}) SELECT ${quote(documentJob.name)} FROM ${quote(documentView.name)}` : null;
  const snippets = {
    header,
    lines: link && step.row_no_column && lineView && lineJob && lineRow ? `INSERT INTO ${target} (${link}, ${quote(step.row_no_column)}) SELECT ${quote(lineJob.name)}, ${quote(lineRow.name)} FROM ${quote(lineView.name)}` : null,
    upsert: header ? `${header} ON CONFLICT (${link}) DO UPDATE SET ${link} = EXCLUDED.${link}` : null,
    delete: link ? `DELETE FROM ${target} WHERE ${link} = :sys.job_id` : null,
  };
  const shownView = sample?.views.find(view => view.name === sampleView);
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Space wrap><Button aria-label={t("sync.generateSql")} loading={generate.pending} disabled={!step.table} onClick={() => { void generate.run(); }}>{t("sync.generateSql")}</Button><Dropdown trigger={["click"]} menu={{ items: (["header", "lines", "upsert", "delete"] as const).map(key => ({ key, label: t(`sync.snippet.${key}` as "sync.snippet.header"), disabled: !step.table || !snippets[key] })), onClick: ({ key }) => { const snippet = snippets[key as keyof typeof snippets]; if (snippet) insert(snippet, key === "delete" ? "delete" : "write"); } }}><Button>{t("sync.sqlSnippets")}</Button></Dropdown></Space>
    <ErrorText error={error} />
    <Typography.Paragraph type="secondary">{t("sync.sqlHelp")}</Typography.Paragraph>
    <Row gutter={[16, 16]} style={{ width: "100%" }}>
      <Col xs={24} lg={8}><Space direction="vertical" style={{ width: "100%" }}>{views.map(view => <Card size="small" key={view.name} title={view.name} extra={<Button size="small" onClick={() => setSampleView(view.name)}>{t("sync.viewSample")}</Button>}><Space direction="vertical" style={{ width: "100%" }}>{view.columns.map((column, columnIndex) => <div key={column.name}><Button type="link" style={{ padding: 0 }} onMouseDown={event => event.preventDefault()} onClick={() => insert(`${view.name}.${column.name}`)}>{column.name}</Button><Typography.Text type="secondary"> · {column.type} · {String(sample?.views.find(item => item.name === view.name)?.rows[0]?.[columnIndex] ?? "—")}</Typography.Text></div>)}</Space></Card>)}</Space></Col>
      <Col xs={24} lg={16}><Space direction="vertical" style={{ width: "100%" }}>{editor("write")}{editor("delete")}</Space></Col>
    </Row>
    <Space><Switch aria-label={t("sync.deleteBeforeWrite")} checked={sql.delete_before_write} onChange={value => onChange({ ...step, sql: { ...sql, delete_before_write: value } })} /><Typography.Text>{t("sync.deleteBeforeWrite")}</Typography.Text></Space>
    <Typography.Paragraph type="secondary">{t(sql.delete_before_write ? "sync.deleteBeforeWriteOn" : "sync.deleteBeforeWriteOff")}</Typography.Paragraph>
    <Space><Typography.Text>{t("sync.sqlTypeError")}</Typography.Text><Select aria-label={t("sync.sqlTypeError")} value={sql.on_type_error} options={[{ value: "FAIL", label: t("sync.failJob") }, { value: "NULL", label: t("sync.useNull") }]} onChange={value => onChange({ ...step, sql: { ...sql, on_type_error: value } })} /></Space>
    {sampleView && <Modal open width={800} title={sampleView} footer={null} onCancel={() => setSampleView(null)}><Table size="small" pagination={false} scroll={{ x: true }} dataSource={(shownView?.rows ?? []).map((row, index) => ({ ...Object.fromEntries((shownView?.columns ?? []).map((column, columnIndex) => [column.name, row[columnIndex]])), __index: index }))} rowKey="__index" columns={(shownView?.columns ?? []).map(column => ({ title: `${column.name} · ${column.type}`, render: (_, row) => { const value = row[column.name]; return value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value); } }))} /></Modal>}
  </Space>;
}
