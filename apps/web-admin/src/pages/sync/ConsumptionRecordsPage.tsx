import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Descriptions, Drawer, Empty, Form, Input, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { ApiError } from "../../services/errors";
import { integrationApi, integrationKeys, type ConsumptionDetail, type ConsumptionFailure, type ConsumptionRecord, type ConsumptionUpdate, type ConsumptionsQuery } from "../../services/integration";

const statuses = ["PENDING", "RETRY_PENDING", "SUCCEEDED", "EXHAUSTED", "DELETED"] as const;
const notes = ["NONE", "MANUAL_CHECK_REQUIRED", "MANUAL_CHECK_COMPLETED"] as const;
const errors = ["CLIENT_PROCESSING_FAILED", "EXTERNAL_DEPENDENCY_FAILED", "INVALID_CLIENT_RESULT"] as const;

export function ConsumptionRecordsPage() {
  const t = useT();
  const client = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const [selected, setSelected] = useState<string | null>(null);
  const [changePage, setChangePage] = useState(1);
  const [error, setError] = useState<unknown>(null);
  const filters: ConsumptionsQuery = {
    app_id: search.has("appId") ? Number(search.get("appId")) : undefined,
    tenant_id: search.get("tenantId") || undefined,
    rule_code: search.get("ruleCode") || undefined,
    document_id: search.get("documentId") || undefined,
    version: search.get("version") || undefined,
    status: (search.get("status") || undefined) as ConsumptionRecord["status"] | undefined,
    first_issued_from: search.get("from") || undefined,
    first_issued_to: search.get("to") || undefined,
    page: Number(search.get("page") ?? 1), page_size: 50,
  };
  const records = useQuery({ queryKey: [...integrationKeys.consumptions, filters], queryFn: () => integrationApi.listConsumptions(filters) });
  const detail = useQuery({ queryKey: [...integrationKeys.consumption(selected ?? ""), changePage], queryFn: () => integrationApi.getConsumption(selected!, changePage), enabled: selected !== null });
  const refresh = () => Promise.all([
    client.invalidateQueries({ queryKey: integrationKeys.consumptions }),
    client.invalidateQueries({ queryKey: integrationKeys.consumptionMonitor }),
    ...(selected ? [client.invalidateQueries({ queryKey: integrationKeys.consumption(selected) })] : []),
  ]);
  const action = useSubmit(async (run: () => Promise<unknown>) => {
    setError(null);
    try { await run(); await refresh(); }
    catch (e) { setError(e); if (e instanceof ApiError && e.status === 409) await refresh(); }
  });
  const open = (id: string) => { setError(null); setChangePage(1); setSelected(id); };
  const apply = (values: Record<string, string | undefined>) => {
    const next = new URLSearchParams();
    for (const [key, value] of Object.entries(values)) if (value) next.set(key, value);
    setSearch(next);
  };
  const fields = [
    ["appId", "consumption.appId"], ["tenantId", "consumption.tenantId"], ["ruleCode", "integration.ruleCode"],
    ["documentId", "consumption.documentId"], ["version", "consumption.version"],
    ["from", "consumption.firstIssuedFrom"], ["to", "consumption.firstIssuedTo"],
  ] as const;
  return <Page name="consumptionRecords" title={t("nav.consumptionRecords")} extra={<Link to={`/sync/consumption-monitor?${search}`}>{t("nav.consumptionMonitor")}</Link>}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Typography.Paragraph>{t("consumption.boundary")}</Typography.Paragraph>
      <Form key={search.toString()} layout="inline" initialValues={Object.fromEntries(search)} onFinish={apply}>
        {fields.map(([name, label]) => <Form.Item key={name} name={name} label={t(label)}><Input aria-label={t(label)} /></Form.Item>)}
        <Form.Item name="status" label={t("sync.status")}><Select aria-label={t("sync.status")} allowClear style={{ minWidth: 150 }} options={statuses.map(value => ({ value, label: t(`consumption.status.${value}`) }))} /></Form.Item>
        <Button htmlType="submit" type="primary">{t("consumption.search")}</Button>
      </Form>
      <Typography.Text type="secondary">{t("consumption.windowNote")}</Typography.Text>
      {!selected && <ErrorText error={error} />}
      {records.isPending ? <div role="status" aria-label={t("consumption.loadingRecords")}><Spin /></div>
        : records.isError ? <ErrorText error={records.error} />
        : <Table<ConsumptionRecord> rowKey="id" dataSource={records.data.items} scroll={{ x: 1600 }}
          locale={{ emptyText: <Empty description={t("consumption.emptyRecords")} /> }}
          pagination={{ current: records.data.page, pageSize: 50, total: records.data.total, showSizeChanger: false, onChange: page => { const next = new URLSearchParams(search); next.set("page", String(page)); setSearch(next); } }} columns={[
            { title: t("consumption.appId"), render: (_, row) => <Space direction="vertical" size={0}><Link to={`/sync/apps?appId=${row.app_id}`}>{row.app_name}</Link><span>{row.app_id}</span></Space> },
            { title: t("consumption.tenantId"), render: (_, row) => <Space direction="vertical" size={0}><span>{row.tenant_name}</span><span>{row.tenant_id}</span></Space> },
            { title: t("integration.ruleCode"), render: (_, row) => <>{row.rule_name} · {row.rule_code}</> },
            { title: t("consumption.documentId"), dataIndex: "document_id", render: value => <code style={{ overflowWrap: "anywhere" }}>{value}</code> },
            { title: t("consumption.version"), dataIndex: "version", render: value => <code style={{ overflowWrap: "anywhere" }}>{value}</code> },
            { title: t("sync.status"), render: (_, row) => <Tag>{t(`consumption.status.${row.status}`)}</Tag> },
            { title: t("consumption.retry"), render: (_, row) => `${row.retry_count} / ${row.retry_limit}` },
            { title: t("consumption.note"), render: (_, row) => t(`consumption.note.${row.note_code}`) },
            { title: t("consumption.lastReported"), render: (_, row) => formatTime(row.last_reported_at) },
            { title: t("sync.actions"), render: (_, row) => <Space direction="vertical">
              <Button disabled={action.pending} onClick={() => open(row.id)}>{t("sync.details")}</Button>
              <RecordActions record={row} pending={action.pending} run={action.run} />
            </Space> },
          ]} />}
    </Space>
    {selected && <Drawer open width={1000} title={t("sync.details")} onClose={() => { if (!action.pending) setSelected(null); }} closable={!action.pending} maskClosable={!action.pending}>
      <ErrorText error={error} />
      {detail.isPending ? <Spin /> : detail.isError ? <ErrorText error={detail.error} /> : <RecordDetail key={`${selected}:${detail.data.record.revision}`} detail={detail.data} pending={action.pending} run={action.run} onPage={setChangePage} />}
    </Drawer>}
  </Page>;
}

function RecordActions({ record, pending, run, errorCode = "CLIENT_PROCESSING_FAILED" }: { record: ConsumptionRecord; pending: boolean; run: (action: () => Promise<unknown>) => Promise<unknown>; errorCode?: ConsumptionFailure["error_code"] }) {
  const t = useT();
  if (record.status === "DELETED") return null;
  return <>
    {record.status !== "SUCCEEDED" && <ConfirmButton label={t("consumption.success")} title={t("consumption.successConfirm")} disabled={pending} onConfirm={() => run(() => integrationApi.updateConsumption(record.id, { revision: record.revision, status: "SUCCEEDED" }))} />}
    {(record.status === "PENDING" || record.status === "RETRY_PENDING") && <ConfirmButton label={t("consumption.fail")} title={t("consumption.failConfirm")} disabled={pending} onConfirm={() => run(() => integrationApi.failConsumption(record.id, { revision: record.revision, error_code: errorCode }))} />}
    <ConfirmButton label={t("sync.delete")} title={t("consumption.deleteConfirm")} danger disabled={pending} onConfirm={() => run(() => integrationApi.deleteConsumption(record.id, record.revision))} />
  </>;
}

function RecordDetail({ detail, pending, run, onPage }: { detail: ConsumptionDetail; pending: boolean; run: (action: () => Promise<unknown>) => Promise<unknown>; onPage: (page: number) => void }) {
  const t = useT();
  const record = detail.record;
  const [errorCode, setErrorCode] = useState<ConsumptionFailure["error_code"]>("CLIENT_PROCESSING_FAILED");
  return <Space direction="vertical" size="large" style={{ width: "100%" }}>
    <Typography.Paragraph>{t("consumption.boundary")}</Typography.Paragraph>
    <Descriptions bordered column={1} items={[
      { key: "record", label: t("integration.internalId"), children: record.id },
      { key: "app", label: t("consumption.appId"), children: <Link to={`/sync/apps?appId=${record.app_id}`}>{record.app_name} · {record.app_id}</Link> },
      { key: "tenant", label: t("consumption.tenantId"), children: `${record.tenant_name ?? ""} · ${record.tenant_id}` },
      { key: "rule", label: t("integration.ruleCode"), children: `${record.rule_name ?? ""} · ${record.rule_code}` },
      { key: "document", label: t("consumption.documentId"), children: <code style={{ overflowWrap: "anywhere" }}>{record.document_id}</code> },
      { key: "version", label: t("consumption.version"), children: <code style={{ overflowWrap: "anywhere" }}>{record.version}</code> },
      { key: "status", label: t("sync.status"), children: t(`consumption.status.${record.status}`) },
      { key: "retry", label: t("consumption.retry"), children: `${record.retry_count} / ${record.retry_limit}` },
      { key: "error", label: t("consumption.errorCode"), children: record.error_code ? t(`consumption.error.${record.error_code}`) : "—" },
      { key: "current", label: t("consumption.currentVersion"), children: t(detail.current_version === null ? "consumption.unavailable" : detail.current_version ? "consumption.verifiedCurrent" : "consumption.oldVersion") },
      { key: "checked", label: t("consumption.checkedAt"), children: formatTime(detail.checked_at) },
      { key: "firstIssued", label: t("consumption.firstIssued"), children: formatTime(record.first_issued_at) },
      { key: "lastIssued", label: t("consumption.lastIssued"), children: formatTime(record.last_issued_at) },
      { key: "lastReported", label: t("consumption.lastReported"), children: formatTime(record.last_reported_at) },
      { key: "updated", label: t("consumption.updated"), children: formatTime(record.updated_at) },
    ]} />
    {record.status !== "DELETED" && <>
      <Form layout="vertical" initialValues={{ note_code: record.note_code }} onFinish={(values: Pick<ConsumptionUpdate, "note_code">) => void run(() => integrationApi.updateConsumption(record.id, { revision: record.revision, note_code: values.note_code }))}>
        <Form.Item name="note_code" label={t("consumption.note")}><Select aria-label={t("consumption.note")} disabled={pending} options={notes.map(value => ({ value, label: t(`consumption.note.${value}`) }))} /></Form.Item>
        <Button htmlType="submit" loading={pending}>{t("consumption.saveNote")}</Button>
      </Form>
      {(record.status === "PENDING" || record.status === "RETRY_PENDING") && <Form layout="vertical"><Form.Item label={t("consumption.errorCode")}><Select aria-label={t("consumption.errorCode")} disabled={pending} value={errorCode} onChange={setErrorCode} options={errors.map(value => ({ value, label: t(`consumption.error.${value}`) }))} /></Form.Item></Form>}
      <Space wrap><RecordActions record={record} pending={pending} run={run} errorCode={errorCode} /></Space>
    </>}
    <Typography.Title level={4}>{t("consumption.history")}</Typography.Title>
    <Alert type={detail.chain_check.valid ? "success" : "error"} message={t(detail.chain_check.valid ? "consumption.chainValid" : "consumption.chainInvalid")} description={t("consumption.chainScope")} />
    <Table<ConsumptionDetail["changes"][number]> rowKey="id" dataSource={detail.changes} scroll={{ x: 800 }} pagination={{ current: detail.change_page, pageSize: 50, total: detail.change_total, showSizeChanger: false, onChange: onPage }} columns={[
      { title: t("integration.lastCalled"), render: (_, change) => formatTime(change.occurred_at) },
      { title: t("sync.actions"), render: (_, change) => t(`consumption.action.${change.action}`) },
      { title: t("sync.status"), render: (_, change) => `${change.before_status ? t(`consumption.status.${change.before_status}`) : "—"} → ${t(`consumption.status.${change.after_status}`)}` },
      { title: t("consumption.retry"), render: (_, change) => `${change.before_retry_count ?? "—"} → ${change.after_retry_count}` },
      { title: t("consumption.note"), render: (_, change) => t(`consumption.note.${change.after_note_code}`) },
      { title: t("consumption.errorCode"), render: (_, change) => change.error_code ? t(`consumption.error.${change.error_code}`) : "—" },
    ]} />
  </Space>;
}
