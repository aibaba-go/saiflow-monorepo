import { Button, Card, Checkbox, Form, Input, Select, Space, Table, Typography } from "antd";

import { useT } from "../../i18n";
import type { ChildSpec, OutputColumn, QueryConfig, QueryConfiguration } from "../../services/integration";
import type { SyncTable } from "../../services/sync";

type Tables = QueryConfiguration["tables"];

function sampleValue(column: SyncTable["columns"][number] | undefined): unknown {
  const type = column?.data_type ?? "text";
  if (/numeric|decimal|money/.test(type)) return column?.scale === 0 ? "1234" : `1234.${"50".padEnd(column?.scale ?? 2, "0").slice(0, column?.scale ?? 2)}`;
  if (/bool/.test(type)) return true;
  if (/bigint/.test(type)) return "9007199254740993";
  if (/int|real|double/.test(type)) return 1;
  if (/timestamp/.test(type)) return "2026-12-01T00:00:00+07:00";
  if (type === "date") return "2026-12-01";
  if (/json/.test(type)) return { sample: true };
  return "sample";
}

export function queryExample(config: QueryConfig, tables: Tables, ruleCode: string | null) {
  const row = (table: string, columns: OutputColumn[]) => Object.fromEntries(columns.filter(column => !column.hidden).map(column => [column.name, sampleValue(tables[table]?.columns.find(info => info.name === column.column))]));
  const item = config.main.mode === "DOCUMENT" ? row(config.main.table, config.main.columns) : {};
  for (const child of config.children ?? []) {
    const sample = row(child.table, child.columns);
    item[child.name] = child.shape === "array" ? [sample] : sample;
  }
  return { requestId: "req_example", ruleCode: ruleCode ?? "<ruleCode>", page: 1, pageSize: 100, hasMore: false, items: [item], processing: [{ recordId: "<recordId>", documentId: "<documentId>", version: "<version>", attemptId: "<attemptId>", attemptNumber: 0, retryCount: 0, retryLimit: 3 }] };
}

function Outputs({ table, value, onChange }: { table?: SyncTable; value: OutputColumn[]; onChange: (value: OutputColumn[]) => void }) {
  const t = useT();
  return <>
    <Form.Item label={t("integration.outputColumns")}>
      <Select aria-label={t("integration.outputColumns")} mode="multiple" value={value.map(column => column.column)} options={(table?.columns ?? []).map(column => ({ value: column.name, label: `${column.name} · ${column.data_type}` }))} onChange={(names: string[]) => onChange(names.map(name => value.find(column => column.column === name) ?? { column: name, name, hidden: false }))} />
    </Form.Item>
    <Table<OutputColumn> rowKey="column" pagination={false} size="small" dataSource={value} columns={[
      { title: t("integration.outputColumns"), dataIndex: "column" },
      { title: t("integration.alias"), render: (_, column, i) => <Input aria-label={`${t("integration.alias")} ${column.column}`} maxLength={100} value={column.name} onChange={event => onChange(value.map((item, index) => index === i ? { ...item, name: event.target.value } : item))} /> },
      { title: t("integration.hide", { name: "" }), render: (_, column, i) => <Checkbox aria-label={t("integration.hide", { name: column.column })} checked={column.hidden} onChange={event => onChange(value.map((item, index) => index === i ? { ...item, hidden: event.target.checked } : item))} /> },
    ]} />
  </>;
}

export function QueryConfigEditor({ value, tables, onChange }: { value: QueryConfig; tables: Tables; onChange: (value: QueryConfig) => void }) {
  const t = useT();
  const main = value.main;
  const tableOptions = Object.keys(tables).map(name => ({ label: name, value: name }));
  const columns = (table: string) => (tables[table]?.columns ?? []).map(column => ({ value: column.name, label: `${column.name} · ${column.data_type}` }));
  const children = value.children ?? [];
  const updateMain = (patch: Partial<QueryConfig["main"]>) => onChange({ ...value, main: { ...main, ...patch } });
  const updateChild = (index: number, patch: Partial<ChildSpec>) => onChange({ ...value, children: children.map((child, i) => i === index ? { ...child, ...patch } : child) });
  const selectMainColumn = (field: "job_column" | "tenant_column" | "synced_at_column", label: string) => <Form.Item label={label}>
    <Select aria-label={label} allowClear value={main[field] ?? undefined} options={columns(main.table)} onChange={column => updateMain({ [field]: column ?? null })} />
  </Form.Item>;
  return <Form layout="vertical">
    <Card size="small" title={t("integration.queryConfiguration")}>
      <Form.Item label={t("integration.mainTable")}><Select aria-label={t("integration.mainTable")} value={main.table || undefined} options={tableOptions} onChange={table => updateMain({ table, identity_columns: [], job_column: null, tenant_column: null, synced_at_column: null, columns: [] })} /></Form.Item>
      <Form.Item label={t("integration.mode")}><Select aria-label={t("integration.mode")} value={main.mode} options={[{ value: "DOCUMENT", label: t("integration.document") }, { value: "LINE_GROUP", label: t("integration.lineGroup") }]} onChange={mode => updateMain({ mode, ...(mode === "LINE_GROUP" ? { columns: [] } : {}) })} /></Form.Item>
      <Form.Item label={t("integration.identity")}><Select aria-label={t("integration.identity")} mode="multiple" value={main.identity_columns} options={columns(main.table)} onChange={identity_columns => updateMain({ identity_columns })} /></Form.Item>
      {selectMainColumn("job_column", t("integration.jobColumn"))}
      {selectMainColumn("tenant_column", t("integration.tenantColumn"))}
      {selectMainColumn("synced_at_column", t("integration.timeColumn"))}
      {main.mode === "DOCUMENT" && <Outputs table={tables[main.table]} value={main.columns} onChange={columns => updateMain({ columns })} />}
    </Card>
    <Typography.Title level={5}>{t("integration.children")}</Typography.Title>
    <Space direction="vertical" style={{ width: "100%" }}>
      {children.map((child, index) => <Card key={index} size="small" title={`${t("integration.childTable")} ${index + 1}`} extra={<Button danger onClick={() => onChange({ ...value, children: children.filter((_, i) => i !== index) })}>{t("integration.removeChild")}</Button>}>
        <Form.Item label={t("integration.childTable")}><Select aria-label={t("integration.childTable")} value={child.table || undefined} options={tableOptions} onChange={table => updateChild(index, { table, link_column: "", tenant_column: null, order_columns: [], columns: [] })} /></Form.Item>
        <Form.Item label={t("integration.nestedName")}><Input aria-label={t("integration.nestedName")} maxLength={100} value={child.name} onChange={event => updateChild(index, { name: event.target.value })} /></Form.Item>
        <Form.Item label={t("integration.shape")}><Select aria-label={t("integration.shape")} value={child.shape} options={[{ value: "array", label: t("integration.array") }, { value: "object", label: t("integration.object") }]} onChange={shape => updateChild(index, { shape })} /></Form.Item>
        <Form.Item label={t("integration.linkColumn")}><Select aria-label={t("integration.linkColumn")} value={child.link_column || undefined} options={columns(child.table)} onChange={link_column => updateChild(index, { link_column })} /></Form.Item>
        <Form.Item label={t("integration.parentColumn")}><Select aria-label={t("integration.parentColumn")} value={child.parent_column || undefined} options={columns(main.table)} onChange={parent_column => updateChild(index, { parent_column })} /></Form.Item>
        <Form.Item label={t("integration.tenantColumn")}><Select aria-label={t("integration.tenantColumn")} allowClear value={child.tenant_column ?? undefined} options={columns(child.table)} onChange={tenant_column => updateChild(index, { tenant_column: tenant_column ?? null })} /></Form.Item>
        <Form.Item label={t("integration.orderColumns")}><Select aria-label={t("integration.orderColumns")} mode="multiple" value={child.order_columns ?? []} options={columns(child.table)} onChange={order_columns => updateChild(index, { order_columns })} /></Form.Item>
        <Outputs table={tables[child.table]} value={child.columns} onChange={columns => updateChild(index, { columns })} />
      </Card>)}
      <Button disabled={children.length >= 10} onClick={() => onChange({ ...value, children: [...children, { table: "", name: `lines${children.length + 1}`, shape: "array", link_column: "", parent_column: main.identity_columns[0] ?? "", tenant_column: null, order_columns: [], columns: [] }] })}>{t("integration.addChild")}</Button>
    </Space>
  </Form>;
}
