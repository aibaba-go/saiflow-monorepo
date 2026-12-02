import { useQuery } from "@tanstack/react-query";
import { Button, Cascader, Checkbox, Dropdown, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography } from "antd";
import { useEffect, useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { useT } from "../../i18n";
import { syncApi } from "../../services/sync";
import type { SyncColumnMap, SyncSample, SyncSource, SyncSources, SyncStep, SyncTable, SyncTransform } from "../../services/sync";

const operations: SyncTransform["op"][] = ["trim", "upper", "lower", "replace", "left", "prefix", "suffix", "map", "number", "round", "date"];
const display = (value: unknown): string => value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);

export type FieldMappingTableProps = { step: SyncStep; table: SyncTable; sources: SyncSources; sample?: SyncSample; onChange: (step: SyncStep) => void; templateId: number; jobId?: string };

export function FieldMappingTable({ step, table, sources, sample, onChange, templateId, jobId }: FieldMappingTableProps) {
  const t = useT();
  const [onlyMapped, setOnlyMapped] = useState(false);
  const [editing, setEditing] = useState<{ column: string; index: number } | null>(null);
  const [request, setRequest] = useState<Parameters<typeof syncApi.previewRule>[0] | null>(null);
  const fingerprint = JSON.stringify({ step, table });
  useEffect(() => {
    const timer = window.setTimeout(() => setRequest(jobId ? { template_id: templateId, job_id: jobId, step_key: step.key, config: { revoke: "DELETE", steps: [step] }, table_columns: table } : null), 300);
    return () => window.clearTimeout(timer);
  }, [step, table, templateId, jobId]);
  const preview = useQuery({ queryKey: ["sync", "mapping-preview", request], queryFn: () => syncApi.previewRule(request!), enabled: !!request, retry: false });
  const currentPreview = !!request && request.job_id === jobId && JSON.stringify({ step: (request.config as { steps: SyncStep[] }).steps[0], table: request.table_columns }) === fingerprint;
  const cells = currentPreview ? preview.data?.steps.find(item => item.key === step.key)?.rows[0] ?? [] : [];
  const detail = step.grain.kind === "LINE" ? sources.tables.find(item => item.path === step.grain.table) : undefined;
  const raw = (source: SyncSource): unknown => {
    if (source.kind === "field") return sample?.values[source.path!];
    if (source.kind === "sys") return sample?.sys[source.name!];
    if (source.kind === "const") return source.value;
    if (source.kind === "row") return (sample?.values[step.grain.table!] as Record<string, unknown>[] | undefined)?.[0]?.[source.path!];
    return undefined;
  };
  const update = (column: string, patch: Partial<SyncColumnMap>) => {
    const existing = step.columns.find(item => item.column === column);
    const mapping = { column, source: { kind: "const", value: "" } as SyncSource, ...existing, ...patch };
    onChange({ ...step, columns: existing ? step.columns.map(item => item.column === column ? mapping : item) : [...step.columns, mapping] });
  };
  const sourceOptions = [
    { value: "field", label: t("sync.sourceField"), children: sources.fields.map(field => ({ value: field.path, label: `${field.name} · ${field.path} · ${display(sample?.values[field.path])}` })) },
    ...(step.grain.kind === "LINE" ? [{ value: "row", label: t("sync.sourceRow"), children: (detail?.columns ?? []).map(field => ({ value: field.key, label: `${field.name} · ${field.key} · ${display(raw({ kind: "row", path: field.key }))}` })) }] : []),
    { value: "sys", label: t("sync.sourceSys"), children: sources.sys.map(variable => ({ value: variable.name, label: `${variable.name} · ${display(sample?.sys[variable.name])}` })) },
    { value: "const", label: t("sync.sourceConst") },
    { value: "concat", label: t("sync.sourceConcat") },
  ];
  const sourceValue = (source: SyncSource) => source.kind === "field" || source.kind === "row" ? [source.kind, source.path!] : source.kind === "sys" ? [source.kind, source.name!] : [source.kind];
  const sourceFrom = (value: (string | number)[]): SyncSource => {
    const kind = value[0] as SyncSource["kind"];
    if (kind === "field" || kind === "row") return { kind, path: String(value[1]) };
    if (kind === "sys") return { kind, name: String(value[1]) };
    if (kind === "concat") return { kind, parts: [{ kind: "const", value: "" }], skip_empty: true };
    return { kind: "const", value: "" };
  };
  function sourceInput(source: SyncSource, change: (source: SyncSource) => void, label: string, part?: number) {
    return <Space direction="vertical" style={{ width: "100%" }}>
      <Cascader aria-label={label} allowClear={false} value={sourceValue(source)} options={part ? sourceOptions.filter(item => item.value !== "concat") : sourceOptions} onChange={value => change(sourceFrom(value))} style={{ width: "100%" }} />
      {source.kind === "const" && <Input aria-label={part ? t("sync.constantPart", { n: part }) : t("sync.constantValue")} value={source.value == null ? "" : String(source.value)} onChange={event => change({ ...source, value: event.target.value })} />}
      {source.kind === "concat" && <>
        {(source.parts ?? []).map((item, index) => <div key={index}>{sourceInput(item, updated => change({ ...source, parts: source.parts!.map((existing, i) => i === index ? updated : existing) }), t("sync.concatPart", { n: index + 1 }), index + 1)}<Button size="small" onClick={() => change({ ...source, parts: source.parts!.filter((_, i) => i !== index) })}>{t("sync.removePart")}</Button></div>)}
        <Button size="small" onClick={() => change({ ...source, parts: [...(source.parts ?? []), { kind: "const", value: "" }] })}>{t("sync.addPart")}</Button>
        <Checkbox checked={source.skip_empty !== false} onChange={event => change({ ...source, skip_empty: event.target.checked })}>{t("sync.skipEmptyParts")}</Checkbox>
      </>}
    </Space>;
  }
  function autoMatch() {
    const columns = [...step.columns];
    for (const column of table.columns) {
      if (columns.some(item => item.column === column.name)) continue;
      let source: SyncSource | undefined;
      const link = table.columns.find(item => ["saiflow_job_id", "job_id"].includes(item.name))?.name;
      if (column.name === link) source = { kind: "sys", name: "job_id" };
      else if (["tenant_id", "official_at"].includes(column.name)) source = { kind: "sys", name: column.name };
      else if (step.grain.kind === "LINE" && column.name === "row_no") source = { kind: "sys", name: "row_no" };
      else if (detail?.columns.some(item => item.key === column.name)) source = { kind: "row", path: column.name };
      else {
        const matches = sources.fields.filter(item => item.key === column.name || `${item.group}_${item.key}` === column.name);
        if (matches.length === 1) source = { kind: "field", path: matches[0]!.path };
      }
      if (source) columns.push({ column: column.name, source });
    }
    onChange({ ...step, columns });
  }
  const transform = editing ? step.columns.find(item => item.column === editing.column)?.transforms?.[editing.index] : undefined;
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Space><Button onClick={autoMatch}>{t("sync.autoMatch")}</Button><Checkbox checked={onlyMapped} onChange={event => setOnlyMapped(event.target.checked)}>{t("sync.onlyMapped")}</Checkbox></Space>
    <ErrorText error={preview.error} />
    <Table size="small" pagination={false} rowKey="name" scroll={{ x: 1400 }} dataSource={table.columns.filter(column => !onlyMapped || step.columns.some(item => item.column === column.name))} columns={[
      { title: t("sync.targetColumn"), width: 180, render: (_, column) => <Space direction="vertical"><Typography.Text strong>{column.name}</Typography.Text><Typography.Text type="secondary">{column.data_type}{column.precision ? `(${column.precision},${column.scale ?? 0})` : ""}</Typography.Text>{!column.nullable && !column.has_default && !step.columns.some(item => item.column === column.name) && <Typography.Text type="danger">{t("sync.requiredUnmapped")}</Typography.Text>}</Space> },
      { title: t("sync.source"), width: 300, render: (_, column) => {
        const mapping = step.columns.find(item => item.column === column.name);
        if (column.name === step.link_column || column.name === step.row_no_column) return <Tag>{`sys.${column.name === step.link_column ? "job_id" : "row_no"}`}</Tag>;
        return <Space direction="vertical" style={{ width: "100%" }}>{mapping ? sourceInput(mapping.source, source => update(column.name, { source }), `${t("sync.source")} ${column.name}`) : <Cascader aria-label={`${t("sync.source")} ${column.name}`} options={sourceOptions} placeholder={t("sync.chooseFieldSource")} onChange={value => update(column.name, { source: sourceFrom(value) })} />}{mapping && <Button size="small" onClick={() => onChange({ ...step, columns: step.columns.filter(item => item.column !== column.name) })}>{t("sync.unmap")}</Button>}</Space>;
      } },
      { title: t("sync.rawValue"), width: 170, render: (_, column) => { const source = step.columns.find(item => item.column === column.name)?.source; return display(source ? raw(source) : undefined); } },
      { title: t("sync.transforms"), width: 260, render: (_, column) => {
        const mapping = step.columns.find(item => item.column === column.name);
        if (!mapping || column.name === step.link_column || column.name === step.row_no_column) return "—";
        const transforms = mapping.transforms ?? [];
        return <Space wrap>{transforms.map((item, index) => <Space key={index} size={0}><Tag closable onClose={event => { event.preventDefault(); update(column.name, { transforms: transforms.filter((_, i) => i !== index) }); }} onClick={() => setEditing({ column: column.name, index })}>{t(`sync.transform.${item.op}` as "sync.transform.trim")}</Tag><Button size="small" aria-label={t("sync.moveUp")} disabled={index === 0} onClick={() => { const next = [...transforms]; [next[index - 1], next[index]] = [next[index]!, next[index - 1]!]; update(column.name, { transforms: next }); }}>↑</Button><Button size="small" aria-label={t("sync.moveDown")} disabled={index === transforms.length - 1} onClick={() => { const next = [...transforms]; [next[index], next[index + 1]] = [next[index + 1]!, next[index]!]; update(column.name, { transforms: next }); }}>↓</Button></Space>)}<Dropdown trigger={["click"]} menu={{ items: operations.map(op => ({ key: op, label: (op === "number" && /numeric|decimal|integer|int|float|double|real/.test(column.data_type) ? `${t("sync.recommended")} · ` : "") + t(`sync.transformHelp.${op}` as "sync.transformHelp.trim") })), onClick: ({ key }) => { const op = key as SyncTransform["op"]; const next: SyncTransform = op === "left" ? { op, n: 1 } : op === "round" ? { op, places: 2 } : op === "date" ? { op, order: "DMY" } : { op }; update(column.name, { transforms: [...transforms, next] }); if (!["trim", "upper", "lower", "number"].includes(op)) setEditing({ column: column.name, index: transforms.length }); } }}><Button size="small">{t("sync.addTransform")}</Button></Dropdown></Space>;
      } },
      { title: t("sync.previewValue"), width: 170, render: (_, column) => { const cell = cells.find(item => item.column === column.name); return cell?.error ? <Typography.Text type="danger">{cell.error}</Typography.Text> : display(cell?.value); } },
      { title: t("sync.defaultValue"), width: 140, render: (_, column) => { const mapping = step.columns.find(item => item.column === column.name); return <Input disabled={!mapping || column.name === step.link_column || column.name === step.row_no_column} aria-label={`${t("sync.defaultValue")} ${column.name}`} value={mapping?.default == null ? "" : String(mapping.default)} onChange={event => update(column.name, { default: event.target.value || null })} />; } },
      { title: t("sync.onError"), width: 150, render: (_, column) => { const mapping = step.columns.find(item => item.column === column.name); return <Select disabled={!mapping || column.name === step.link_column || column.name === step.row_no_column} aria-label={`${t("sync.onError")} ${column.name}`} value={mapping?.on_error ?? "FAIL"} options={[{ value: "FAIL", label: t("sync.failJob") }, { value: "NULL", label: t("sync.useNull") }]} onChange={on_error => update(column.name, { on_error })} />; } },
    ]} />
    {editing && transform && <Modal open title={t(`sync.transform.${transform.op}` as "sync.transform.trim")} footer={null} onCancel={() => setEditing(null)}><TransformSettings transform={transform} onChange={value => { const mapping = step.columns.find(item => item.column === editing.column)!; update(editing.column, { transforms: mapping.transforms!.map((item, index) => index === editing.index ? value : item) }); }} /></Modal>}
  </Space>;
}

function TransformSettings({ transform, onChange }: { transform: SyncTransform; onChange: (transform: SyncTransform) => void }) {
  const t = useT();
  const [mapText, setMapText] = useState(JSON.stringify(transform.values ?? {}, null, 2));
  const [invalidMap, setInvalidMap] = useState(false);
  const [fallbackText, setFallbackText] = useState(JSON.stringify(typeof transform.else === "object" ? transform.else.value : null));
  const [invalidFallback, setInvalidFallback] = useState(false);
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Typography.Paragraph>{t(`sync.transformHelp.${transform.op}` as "sync.transformHelp.trim")}</Typography.Paragraph>
    {transform.op === "replace" && <><Input aria-label={t("sync.findText")} placeholder={t("sync.findText")} value={transform.find ?? ""} onChange={event => onChange({ ...transform, find: event.target.value })} /><Input aria-label={t("sync.replaceWith")} placeholder={t("sync.replaceWith")} value={transform.with ?? ""} onChange={event => onChange({ ...transform, with: event.target.value })} /></>}
    {["prefix", "suffix"].includes(transform.op) && <Input aria-label={t("sync.transformText")} value={transform.text ?? ""} onChange={event => onChange({ ...transform, text: event.target.value })} />}
    {transform.op === "left" && <InputNumber aria-label={t("sync.characterCount")} min={1} max={1000} precision={0} value={transform.n ?? 1} onChange={value => onChange({ ...transform, n: value ?? 1 })} />}
    {transform.op === "round" && <InputNumber aria-label={t("sync.decimalPlaces")} min={0} max={6} precision={0} value={transform.places ?? 2} onChange={value => onChange({ ...transform, places: value ?? 2 })} />}
    {transform.op === "date" && <Select aria-label={t("sync.dateFormatOrder")} value={transform.order ?? "DMY"} options={["DMY", "MDY", "YMD"].map(value => ({ value, label: value }))} onChange={order => onChange({ ...transform, order })} />}
    {transform.op === "map" && <><Input.TextArea aria-label={t("sync.valueMap")} rows={6} value={mapText} status={invalidMap ? "error" : undefined} onChange={event => { setMapText(event.target.value); try { const values: unknown = JSON.parse(event.target.value); if (!values || typeof values !== "object" || Array.isArray(values) || Object.keys(values).length > 200) throw new Error(); setInvalidMap(false); onChange({ ...transform, values: values as Record<string, unknown> }); } catch { setInvalidMap(true); } }} /><Typography.Text type={invalidMap ? "danger" : "secondary"}>{t("sync.valueMapHelp")}</Typography.Text><Select aria-label={t("sync.mapFallback")} value={typeof transform.else === "object" ? "custom" : transform.else ?? "keep"} options={[{ value: "keep", label: t("sync.keepOriginal") }, { value: "null", label: t("sync.useNull") }, { value: "custom", label: t("sync.fixedFallback") }]} onChange={(value: "keep" | "null" | "custom") => { setInvalidFallback(false); setFallbackText("null"); onChange({ ...transform, else: value === "custom" ? { value: null } : value }); }} />{typeof transform.else === "object" && <><Input aria-label={t("sync.fallbackJson")} value={fallbackText} status={invalidFallback ? "error" : undefined} onChange={event => { setFallbackText(event.target.value); try { const value: unknown = JSON.parse(event.target.value); setInvalidFallback(false); onChange({ ...transform, else: { value } }); } catch { setInvalidFallback(true); } }} /><Typography.Text type={invalidFallback ? "danger" : "secondary"}>{t("sync.fallbackJsonHelp")}</Typography.Text></>}</>}
  </Space>;
}
