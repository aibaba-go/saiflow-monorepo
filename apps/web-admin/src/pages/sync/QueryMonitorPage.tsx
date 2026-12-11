import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Descriptions, Empty, Form, Input, Progress, Select, Space, Spin, Statistic, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useT } from "../../i18n";
import { integrationApi, integrationKeys, type IntegrationLog, type LogsQuery, type MonitorQuery } from "../../services/integration";

type LogDraft = { app_id?: string; tenant_id?: string; rule_code?: string; request_id?: string; outcome?: LogsQuery["outcome"] };
const outcomes = ["success", "client_error", "auth", "rate_limited", "server_error"] as const;

export function QueryMonitorPage() {
  const t = useT();
  const [search] = useSearchParams();
  const [range, setRange] = useState<MonitorQuery>({});
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const appId = search.get("appId");
  const [filter, setFilter] = useState<LogsQuery>({ page: 1, page_size: 50, app_id: appId && /^\d+$/.test(appId) && Number.isSafeInteger(Number(appId)) && Number(appId) > 0 ? Number(appId) : undefined });
  const monitor = useQuery({ queryKey: [...integrationKeys.monitor, range], queryFn: () => integrationApi.monitor(range), refetchInterval: 15000 });
  const logs = useQuery({ queryKey: [...integrationKeys.logs, filter], queryFn: () => integrationApi.listLogs(filter) });
  const aggregateColumns = [
    { title: t("integration.total"), dataIndex: "total", key: "total" },
    { title: t("integration.success"), dataIndex: "success", key: "success" },
    { title: t("integration.rateLimited"), dataIndex: "rate_limited", key: "rate_limited" },
    { title: t("integration.p95"), dataIndex: "p95_ms", key: "p95", render: (value: number | null) => value == null ? "—" : `${value.toFixed(0)} ms` },
  ];
  const data = monitor.data;
  const integerRules = [{ validator: async (_: unknown, value?: string) => {
    if (value && (!/^\d+$/.test(value) || !Number.isSafeInteger(Number(value)) || Number(value) < 1)) throw new Error(t("sync.invalidField"));
  } }];
  return <Page name="queryMonitor" title={t("nav.queryMonitor")} extra={<Button onClick={() => { void monitor.refetch(); void logs.refetch(); }}>{t("sync.refresh")}</Button>}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Link to={`/sync/consumption-monitor?${search}`}>{t("nav.consumptionMonitor")}</Link>
      <Space wrap>
        <label>{t("integration.rangeFrom")}<Input type="datetime-local" value={from} onChange={event => setFrom(event.target.value)} /></label>
        <label>{t("integration.rangeTo")}<Input type="datetime-local" value={to} onChange={event => setTo(event.target.value)} /></label>
        <Button onClick={() => {
          const value = { from: from ? `${from}+07:00` : undefined, to: to ? `${to}+07:00` : undefined };
          setRange(value); setFilter(current => ({ ...current, created_from: value.from, created_to: value.to, page: 1 }));
        }}>{t("integration.applyRange")}</Button>
      </Space>
      <Typography.Text type="secondary">{t("integration.rangeHelp")}</Typography.Text>
      {monitor.isPending ? <div role="status" aria-label={t("integration.loadingMonitor")}><Spin /></div> : monitor.isError ? <ErrorText error={monitor.error} /> : data && <>
        <section aria-label={t("integration.overview")}><Card title={t("integration.overview")}>
          {!data.total && <Empty description={t("integration.emptyMonitor")} />}
          <Space wrap size="large">
            <Statistic title={t("integration.total")} value={data.total} />
            <Statistic title={t("integration.successRate")} value={(data.success_rate * 100).toFixed(1)} suffix="%" />
            <Statistic title={t("integration.p95")} value={data.p95_ms == null ? "—" : `${data.p95_ms.toFixed(0)} ms`} />
            <Statistic title={t("integration.rateLimited")} value={data.rate_limited} />
          </Space>
        </Card></section>
        <section aria-label={t("integration.trend")}><Card title={t("integration.trend")}>
          <Table rowKey="bucket" size="small" pagination={false} dataSource={data.trend} columns={[
            { title: t("sync.createdAt"), dataIndex: "bucket", render: (value: string) => formatTime(value) },
            { title: t("integration.total"), dataIndex: "total", render: (value: number) => <Space><span>{value}</span><Progress style={{ width: 160 }} percent={value / Math.max(1, ...data.trend.map(point => point.total)) * 100} showInfo={false} /></Space> },
            ...aggregateColumns.slice(1),
          ]} />
        </Card></section>
        <section aria-label={t("integration.nonSuccess")}><Card title={t("integration.nonSuccess")}>
          <Table rowKey="code" size="small" pagination={false} dataSource={Object.entries(data.non_success_by_code).map(([code, count]) => ({ code, count }))} columns={[{ title: t("sync.lastError"), dataIndex: "code" }, { title: t("integration.total"), dataIndex: "count" }]} />
        </Card></section>
        <section aria-label={t("integration.byApp")}><Card title={t("integration.byApp")}><Table rowKey={row => String(row.app_id)} size="small" pagination={false} dataSource={data.by_app} columns={[
          { title: t("integration.appName"), render: (_, row) => row.app_id == null ? "—" : <Link to={`/sync/apps?appId=${row.app_id}`}>{row.app_name ?? row.app_id}</Link> }, ...aggregateColumns,
        ]} /></Card></section>
        <section aria-label={t("integration.byRule")}><Card title={t("integration.byRule")}><Table rowKey={row => row.rule_code ?? "unknown"} size="small" pagination={false} dataSource={data.by_rule} columns={[
          { title: t("sync.rule"), render: (_, row) => row.rule_code == null ? "—" : <Link to={`/sync/rules?ruleCode=${encodeURIComponent(row.rule_code)}`}>{row.rule_name ?? row.rule_code}</Link> }, ...aggregateColumns,
        ]} /></Card></section>
        <section aria-label={t("integration.health")}><Card title={t("integration.health")}>
          <Alert type="info" showIcon message={t("integration.healthNote")} style={{ marginBottom: 16 }} />
          {!data.health.nodes.length ? <Empty description={t("integration.emptyNodes")} /> : <Table rowKey="replica" size="small" pagination={false} dataSource={data.health.nodes} columns={[
            { title: t("integration.replica"), dataIndex: "replica" },
            { title: t("sync.status"), render: (_, row) => <Tag color={row.alive ? "green" : "red"}>{t(row.alive ? "integration.alive" : "integration.notAlive")}</Tag> },
            { title: t("integration.heartbeat"), render: (_, row) => formatTime(row.heartbeat_at) },
            { title: t("sync.version"), dataIndex: "version" },
            { title: t("integration.businessDb"), render: (_, row) => t(row.db_ok ? "integration.reachable" : "integration.unreachable") },
          ]} />}
          <Table rowKey="id" size="small" pagination={false} dataSource={data.health.targets} columns={[
            { title: t("sync.target"), dataIndex: "name" },
            { title: t("sync.status"), render: (_, row) => t(row.status === "ENABLED" ? "sync.enabled" : "sync.disabled") },
            { title: t("integration.reachable"), render: (_, row) => <Tag color={row.reachable == null ? undefined : row.reachable ? "green" : "red"}>{t(row.reachable == null ? "integration.unknown" : row.reachable ? "integration.reachable" : "integration.unreachable")}</Tag> },
            { title: t("sync.lastCheck"), render: (_, row) => formatTime(row.checked_at) },
          ]} />
          <Descriptions style={{ marginTop: 16 }} items={[
            { key: "backlog", label: t("integration.backlog"), children: data.health.backlog.count },
            { key: "oldest", label: t("integration.oldestAge"), children: data.health.backlog.oldest_age_seconds == null ? "—" : `${data.health.backlog.oldest_age_seconds} s` },
            { key: "oldestAt", label: t("sync.createdAt"), children: formatTime(data.health.backlog.oldest_at) },
          ]} />
        </Card></section>
      </>}
      <section key="call-logs" aria-label={t("integration.callLogs")}><Card title={t("integration.callLogs")}>
        <Form<LogDraft> layout="inline" initialValues={{ app_id: filter.app_id ? String(filter.app_id) : "" }} onFinish={values => setFilter(current => ({ ...current, page: 1, app_id: values.app_id ? Number(values.app_id) : undefined, tenant_id: values.tenant_id ? Number(values.tenant_id) : undefined, rule_code: values.rule_code || undefined, request_id: values.request_id || undefined, outcome: values.outcome }))}>
          <Form.Item name="app_id" label="App ID" rules={integerRules}><Input inputMode="numeric" style={{ width: 100 }} /></Form.Item>
          <Form.Item name="tenant_id" label={t("sync.tenantId")} rules={integerRules}><Input inputMode="numeric" style={{ width: 100 }} /></Form.Item>
          <Form.Item name="rule_code" label="ruleCode"><Input maxLength={100} /></Form.Item>
          <Form.Item name="outcome" label={t("integration.outcome")}><Select style={{ width: 210 }} allowClear options={outcomes.map(value => ({ value, label: t(`integration.outcome.${value}`) }))} /></Form.Item>
          <Form.Item name="request_id" label="requestId"><Input maxLength={100} /></Form.Item>
          <Form.Item><Button htmlType="submit">{t("integration.searchLogs")}</Button></Form.Item>
        </Form>
        {logs.isPending ? <div role="status" aria-label={t("integration.loadingLogs")}><Spin /></div> : logs.isError ? <ErrorText error={logs.error} /> : !logs.data.total ? <Empty description={t("integration.emptyLogs")} /> : <Table<IntegrationLog> style={{ marginTop: 16 }} rowKey="id" dataSource={logs.data.items} scroll={{ x: 1800 }} pagination={{ current: filter.page, pageSize: filter.page_size, total: logs.data.total, showSizeChanger: true, pageSizeOptions: [20, 50, 100], onChange: (page, page_size) => setFilter(current => ({ ...current, page, page_size })) }} columns={[
          { title: "requestId", dataIndex: "request_id" },
          { title: t("integration.operation"), render: (_, row) => t(`integration.operation.${row.operation === "retry_query" ? "retry-query" : row.operation}`) },
          { title: t("sync.createdAt"), render: (_, row) => formatTime(row.created_at) },
          { title: t("integration.appName"), render: (_, row) => row.app_id == null ? "—" : <Link to={`/sync/apps?appId=${row.app_id}`}>{row.app_name ?? row.app_id}</Link> },
          { title: t("sync.tenantId"), dataIndex: "tenant_id" },
          { title: "ruleCode", render: (_, row) => row.rule_code == null ? "—" : <Link to={`/sync/rules?ruleCode=${encodeURIComponent(row.rule_code)}`}>{row.rule_code}</Link> },
          { title: t("integration.replica"), dataIndex: "replica" },
          { title: "from", render: (_, row) => formatTime(row.time_from) },
          { title: "page / pageSize", render: (_, row) => row.page == null ? "—" : `${row.page} / ${row.page_size}` },
          { title: t("integration.itemCount"), dataIndex: "item_count" },
          { title: t("sync.duration"), render: (_, row) => `${row.duration_ms} ms` },
          { title: "HTTP", dataIndex: "status_code" },
          { title: t("sync.lastError"), dataIndex: "error_code" },
        ]} />}
      </Card></section>
    </Space>
  </Page>;
}
