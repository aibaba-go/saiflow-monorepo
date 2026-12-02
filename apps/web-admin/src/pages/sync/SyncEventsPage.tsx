import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Descriptions, Drawer, Empty, Input, InputNumber, Modal, Progress, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { useEffect, useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";
import { syncApi, syncKeys, type EventQuery, type SyncEvent } from "../../services/sync";

const statuses = ["PENDING", "RETRYING", "SUCCEEDED", "FAILED"] as const;
type DeleteFilter = { target_id?: number; rule_id?: number; status: "SUCCEEDED" | "FAILED" | "FINISHED"; before: string };
type Selection = { ids: number[] } | { filter: DeleteFilter };
type Preview = { records: number; jobs: number; targets: { id: number; name: string; jobs: number }[] };
type Option = { value: number; label: string };

export function SyncEventsPage() {
  const t = useT();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<EventQuery>({ page: 1, page_size: 50 });
  const [selected, setSelected] = useState<number[]>([]);
  const [detail, setDetail] = useState<SyncEvent | null>(null);
  const [deletion, setDeletion] = useState<Selection | null>(null);
  const [progress, setProgress] = useState<number[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const events = useQuery({ queryKey: [...syncKeys.events, filter], queryFn: () => syncApi.listEvents(filter) });
  const targets = useQuery({ queryKey: syncKeys.targets, queryFn: syncApi.listTargets });
  const rules = useQuery({ queryKey: syncKeys.rules, queryFn: () => syncApi.listRules() });
  const targetOptions = (targets.data?.items ?? []).map(row => ({ value: row.id, label: row.name }));
  const ruleOptions = (rules.data?.items ?? []).map(row => ({ value: row.id, label: row.name }));
  const refresh = () => queryClient.invalidateQueries({ queryKey: syncKeys.events });
  const changeFilter = (patch: Partial<EventQuery>) => { setSelected([]); setFilter(current => ({ ...current, ...patch, page: 1 })); };
  const retry = useSubmit(async (ids: number[], purge = false) => {
    setError(null);
    try {
      const result = await syncApi.retryEvents({ ids });
      if (purge && result.event_ids.length) setProgress(result.event_ids);
      setSelected([]); await refresh();
    } catch (e) { setError(e); }
  });
  return <Page name="syncEvents" title={t("nav.syncEvents")}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space wrap>
        <Select aria-label={t("sync.target")} placeholder={t("sync.target")} style={{ width: 180 }} allowClear options={targetOptions} onChange={target_id => changeFilter({ target_id })} />
        <Select aria-label={t("sync.rule")} placeholder={t("sync.rule")} style={{ width: 180 }} allowClear options={ruleOptions} onChange={rule_id => changeFilter({ rule_id })} />
        <Select aria-label={t("sync.status")} placeholder={t("sync.status")} style={{ width: 150 }} allowClear options={statuses.map(status => ({ value: status, label: t(`sync.eventStatus.${status}` as "sync.eventStatus.PENDING") }))} onChange={status => changeFilter({ status })} />
        <Input aria-label={t("sync.jobId")} placeholder={t("sync.jobId")} maxLength={100} allowClear onChange={event => changeFilter({ job_id: event.target.value || undefined })} />
        <InputNumber aria-label={t("sync.tenantId")} placeholder={t("sync.tenantId")} min={1} max={Number.MAX_SAFE_INTEGER} precision={0} onChange={value => changeFilter({ tenant_id: value ?? undefined })} />
        <label>{t("sync.createdFrom")}<Input type="datetime-local" aria-label={t("sync.createdFrom")} onChange={event => changeFilter({ created_from: event.target.value ? `${event.target.value}+07:00` : undefined })} /></label>
        <label>{t("sync.createdTo")}<Input type="datetime-local" aria-label={t("sync.createdTo")} onChange={event => changeFilter({ created_to: event.target.value ? `${event.target.value}+07:00` : undefined })} /></label>
      </Space>
      <Typography.Text type="secondary">{t("sync.eventsTimeHelp")}</Typography.Text>
      <Space wrap>
        <Button disabled={!selected.length} loading={retry.pending} onClick={() => { void retry.run(selected); }}>{t("sync.retrySelected")}</Button>
        <Button danger disabled={!selected.length} onClick={() => setDeletion({ ids: selected })}>{t("sync.deleteSelected")}</Button>
        <Button danger onClick={() => setDeletion({ filter: { target_id: filter.target_id ?? undefined, rule_id: filter.rule_id ?? undefined, status: filter.status === "FAILED" || filter.status === "SUCCEEDED" ? filter.status : "FINISHED", before: "" } })}>{t("sync.deleteByCondition")}</Button>
        <Button onClick={() => { void refresh(); }}>{t("sync.refresh")}</Button>
      </Space>
      <ErrorText error={error} /><ErrorText error={targets.error} /><ErrorText error={rules.error} />
      {events.isPending ? <Spin /> : events.isError ? <ErrorText error={events.error} /> : <>
        {events.data.total === 0 && <Empty />}
        <Table<SyncEvent> rowKey="id" dataSource={events.data.items} scroll={{ x: 1700 }} rowSelection={{ selectedRowKeys: selected, preserveSelectedRowKeys: true, onChange: keys => setSelected(keys.map(Number)), getCheckboxProps: row => ({ disabled: selected.length >= 500 && !selected.includes(row.id) }) }} pagination={{ current: filter.page ?? 1, pageSize: filter.page_size ?? 50, total: events.data.total, showSizeChanger: true, pageSizeOptions: [20, 50, 100], onChange: (page, page_size) => setFilter(current => ({ ...current, page, page_size })) }} columns={[
          { title: "ID", dataIndex: "id" },
          { title: t("sync.jobId"), dataIndex: "job_id" },
          { title: t("sync.target"), dataIndex: "target_name" },
          { title: t("sync.rule"), dataIndex: "rule_name" },
          { title: t("sync.tenant"), dataIndex: "tenant_name" },
          { title: t("sync.version"), render: (_, row) => row.rule_version == null ? "—" : `v${row.rule_version}` },
          { title: t("sync.status"), render: (_, row) => <Tag color={row.status === "FAILED" ? "red" : row.status === "SUCCEEDED" ? "green" : undefined}>{t(`sync.eventStatus.${row.status}` as "sync.eventStatus.PENDING")}</Tag> },
          { title: t("sync.eventAction"), render: (_, row) => row.action ?? "—" },
          { title: t("sync.createdAt"), render: (_, row) => formatTime(row.created_at) },
          { title: t("sync.lastError"), render: (_, row) => row.last_error?.message ?? "—" },
          { title: t("sync.actions"), render: (_, row) => <Space><Button onClick={() => setDetail(row)}>{t("sync.details")}</Button>{row.status === "FAILED" && <Button loading={retry.pending} onClick={() => { void retry.run([row.id], row.action === "PURGE"); }}>{t(row.action === "PURGE" ? "sync.retryDeletion" : "sync.retry")}</Button>}</Space> },
        ]} />
      </>}
    </Space>
    <Drawer open={!!detail} width={620} title={t("sync.eventDetails")} onClose={() => setDetail(null)}>
      {detail && <Space direction="vertical" style={{ width: "100%" }}>
        <Descriptions column={1} items={[
          { key: "id", label: "ID", children: detail.id }, { key: "job", label: t("sync.jobId"), children: detail.job_id },
          { key: "rule", label: t("sync.rule"), children: `${detail.rule_name} · v${detail.rule_version ?? "—"}` },
          { key: "target", label: t("sync.target"), children: detail.target_name }, { key: "tenant", label: t("sync.tenant"), children: detail.tenant_name },
          { key: "action", label: t("sync.eventAction"), children: detail.action }, { key: "trigger", label: t("sync.trigger"), children: detail.trigger },
          { key: "attempts", label: t("sync.attempts"), children: detail.attempts }, { key: "next", label: t("sync.nextAttempt"), children: formatTime(detail.next_attempt_at) },
          { key: "duration", label: t("sync.duration"), children: detail.duration_ms == null ? "—" : `${detail.duration_ms} ms` },
          { key: "finished", label: t("sync.finishedAt"), children: formatTime(detail.finished_at) }, { key: "note", label: t("sync.note"), children: detail.note ?? "—" },
        ]} />
        <Typography.Text strong>{t("sync.stepRows")}</Typography.Text><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(detail.step_rows ?? {}, null, 2)}</pre>
        {detail.last_error && <Descriptions column={1} items={[
          { key: "step", label: t("sync.errorStep"), children: detail.last_error.step }, { key: "column", label: t("sync.targetColumn"), children: detail.last_error.column ?? "—" },
          { key: "row", label: t("sync.rowNumber"), children: detail.last_error.row_no ?? "—" }, { key: "state", label: "SQLSTATE", children: detail.last_error.sqlstate ?? "—" },
          { key: "message", label: t("sync.lastError"), children: detail.last_error.message },
        ]} />}
      </Space>}
    </Drawer>
    {deletion && <DeleteDialog initial={deletion} targets={targetOptions} rules={ruleOptions} onClose={() => setDeletion(null)} onRegistered={ids => { setDeletion(null); setSelected([]); setProgress(ids); void refresh(); }} />}
    {progress && <DeleteProgress initialIds={progress} onClose={() => setProgress(null)} />}
  </Page>;
}

function DeleteDialog({ initial, targets, rules, onClose, onRegistered }: { initial: Selection; targets: Option[]; rules: Option[]; onClose: () => void; onRegistered: (ids: number[]) => void }) {
  const t = useT();
  const [selection, setSelection] = useState(initial);
  const [preview, setPreview] = useState<{ selection: Selection; data: Preview } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const validPreview = preview && JSON.stringify(preview.selection) === JSON.stringify(selection) ? preview : null;
  const action = useSubmit(async (confirm: boolean) => {
    setError(null);
    try {
      const response = await syncApi.deleteEvents({ ...(confirm ? validPreview!.selection : selection), preview: !confirm });
      if ("purge_event_ids" in response) onRegistered(response.purge_event_ids);
      else setPreview({ selection, data: response });
    } catch (e) { setError(e); }
  });
  const filter = "filter" in selection ? selection.filter : null;
  const changeFilter = (patch: Partial<DeleteFilter>) => setSelection({ filter: { ...filter!, ...patch } });
  return <Modal open width={650} title={t(filter ? "sync.deleteByCondition" : "sync.deleteSelected")} onCancel={onClose} closable={!action.pending} maskClosable={!action.pending} footer={<Space>
    <Button disabled={action.pending} onClick={onClose}>{t("sync.cancel")}</Button>
    {validPreview ? <Button danger aria-label={t("sync.confirmDeletion")} loading={action.pending} disabled={!validPreview.data.jobs} onClick={() => { void action.run(true); }}>{t("sync.confirmDeletion")}</Button> : <Button aria-label={t("sync.previewDeletion")} loading={action.pending} disabled={!!filter && !filter.before} onClick={() => { void action.run(false); }}>{t("sync.previewDeletion")}</Button>}
  </Space>}>
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph>{t("sync.deletePairHelp")}</Typography.Paragraph>
      {filter && <><Space wrap>
        <Select aria-label={t("sync.deleteTarget")} placeholder={t("sync.target")} value={filter.target_id} style={{ width: 180 }} disabled={action.pending} allowClear options={targets} onChange={target_id => changeFilter({ target_id })} />
        <Select aria-label={t("sync.deleteRule")} placeholder={t("sync.rule")} value={filter.rule_id} style={{ width: 180 }} disabled={action.pending} allowClear options={rules} onChange={rule_id => changeFilter({ rule_id })} />
        <Select aria-label={t("sync.deletionStatus")} value={filter.status} style={{ width: 180 }} disabled={action.pending} options={[{ value: "FINISHED", label: t("sync.finished") }, { value: "SUCCEEDED", label: t("sync.eventStatus.SUCCEEDED") }, { value: "FAILED", label: t("sync.failed") }]} onChange={status => changeFilter({ status })} />
      </Space><label>{t("sync.beforeDate")}<Input type="date" aria-label={t("sync.beforeDate")} value={filter.before} disabled={action.pending} onChange={event => changeFilter({ before: event.target.value })} /></label><Typography.Text type="secondary">{t("sync.beforeDateHelp")}</Typography.Text></>}
      <ErrorText error={error} />
      {validPreview && <><Typography.Paragraph strong>{t("sync.deleteImpact", { records: validPreview.data.records, jobs: validPreview.data.jobs })}</Typography.Paragraph>{validPreview.data.targets.map(target => <Typography.Text key={target.id}>{t("sync.deleteTargetImpact", { name: target.name, jobs: target.jobs })}</Typography.Text>)}<Alert showIcon type="warning" message={t("sync.deletePreservesResults")} /></>}
    </Space>
  </Modal>;
}

function DeleteProgress({ initialIds, onClose }: { initialIds: number[]; onClose: () => void }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [ids, setIds] = useState(initialIds);
  const [error, setError] = useState<unknown>(null);
  const progress = useQuery({ queryKey: ["sync", "purge-progress", ids], queryFn: async () => {
    const rows: SyncEvent[] = [];
    for (let index = 0; index < ids.length; index += 100) {
      const response = await syncApi.listEvents({ ids: ids.slice(index, index + 100), page_size: 100 });
      rows.push(...response.items);
    }
    // Successful PURGE removes its own event; only an exact, successful ID lookup proves absence.
    return { completed: ids.length - rows.length + rows.filter(row => row.status === "SUCCEEDED").length, failed: rows.filter(row => row.status === "FAILED"), pending: rows.filter(row => row.status === "PENDING" || row.status === "RETRYING").length };
  }, retry: false, refetchInterval: query => query.state.error || (query.state.data && (query.state.data.failed.length || !query.state.data.pending)) ? false : 2000 });
  const data = progress.data;
  const complete = !progress.isError && data?.completed === ids.length;
  useEffect(() => { if (complete) { void queryClient.invalidateQueries({ queryKey: syncKeys.events }); void queryClient.invalidateQueries({ queryKey: syncKeys.overview }); } }, [complete, queryClient]);
  const retry = useSubmit(async () => {
    setError(null);
    try {
      const failed = data!.failed.map(row => row.id);
      const response = await syncApi.retryEvents({ ids: failed });
      if (response.event_ids.length) setIds([...ids.filter(id => !failed.includes(id)), ...response.event_ids]);
      else await progress.refetch();
    } catch (e) { setError(e); }
  });
  const running = progress.isPending || (!progress.isError && !!data?.pending && !data.failed.length);
  return <Modal open width={700} title={t("sync.deletionProgress")} onCancel={onClose} closable={!running && !retry.pending} maskClosable={false} footer={<Button disabled={running || retry.pending} onClick={onClose}>{t("sync.close")}</Button>}>
    <Space direction="vertical" style={{ width: "100%" }}>
      {progress.isPending && <Spin />}
      <ErrorText error={progress.error} /><ErrorText error={error} />
      {progress.isError && <Button onClick={() => { void progress.refetch(); }}>{t("sync.refreshProgress")}</Button>}
      {!progress.isError && data && <><Alert showIcon type={complete ? "success" : data.failed.length ? "error" : "info"} message={t(complete ? "sync.deletionCompleted" : data.failed.length ? "sync.deletionFailed" : "sync.deletingData")} /><Progress percent={ids.length ? Math.floor(data.completed * 100 / ids.length) : 100} status={data.failed.length ? "exception" : complete ? "success" : "active"} /><Typography.Text>{t("sync.deletionCounts", { completed: data.completed, total: ids.length, failed: data.failed.length })}</Typography.Text>
        {!!data.failed.length && <><Table<SyncEvent> size="small" rowKey="id" pagination={false} dataSource={data.failed} columns={[{ title: t("sync.jobId"), dataIndex: "job_id" }, { title: t("sync.rule"), dataIndex: "rule_name" }, { title: t("sync.lastError"), render: (_, row) => row.last_error?.message ?? "—" }]} /><Button aria-label={t("sync.retryDeletion")} loading={retry.pending} onClick={() => { void retry.run(); }}>{t("sync.retryDeletion")}</Button></>}
      </>}
    </Space>
  </Modal>;
}
