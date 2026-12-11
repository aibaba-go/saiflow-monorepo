import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Empty, Form, Input, Space, Spin, Statistic, Table, Typography } from "antd";
import { Link, useSearchParams } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { Page } from "../../components/Page";
import { formatTime } from "../../format";
import { useT } from "../../i18n";
import { integrationApi, integrationKeys, type ConsumptionMonitorQuery, type ConsumptionRecord } from "../../services/integration";

export function ConsumptionMonitorPage() {
  const t = useT();
  const [search, setSearch] = useSearchParams();
  const filters: ConsumptionMonitorQuery = {
    app_id: search.has("appId") ? Number(search.get("appId")) : undefined,
    tenant_id: search.get("tenantId") || undefined,
    rule_code: search.get("ruleCode") || undefined,
    from: search.get("from") || undefined,
    to: search.get("to") || undefined,
  };
  const monitor = useQuery({ queryKey: [...integrationKeys.consumptionMonitor, filters], queryFn: () => integrationApi.consumptionMonitor(filters) });
  const context = new URLSearchParams();
  for (const name of ["appId", "tenantId", "ruleCode", "from", "to"]) if (search.get(name)) context.set(name, search.get(name)!);
  const exhausted = new URLSearchParams(context); exhausted.set("status", "EXHAUSTED");
  const fields = [["appId", "consumption.appId"], ["tenantId", "consumption.tenantId"], ["ruleCode", "integration.ruleCode"], ["from", "consumption.firstIssuedFrom"], ["to", "consumption.firstIssuedTo"]] as const;
  const data = monitor.data;
  return <Page name="consumptionMonitor" title={t("nav.consumptionMonitor")} extra={<Button onClick={() => void monitor.refetch()}>{t("sync.refresh")}</Button>}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Typography.Paragraph>{t("consumption.observationNote")}</Typography.Paragraph>
      <Form key={search.toString()} layout="inline" initialValues={Object.fromEntries(search)} onFinish={(values: Record<string, string | undefined>) => {
        const next = new URLSearchParams();
        for (const [name, value] of Object.entries(values)) if (value) next.set(name, value);
        setSearch(next);
      }}>
        {fields.map(([name, label]) => <Form.Item key={name} name={name} label={t(label)}><Input aria-label={t(label)} /></Form.Item>)}
        <Button type="primary" htmlType="submit">{t("consumption.search")}</Button>
      </Form>
      <Typography.Text type="secondary">{t("consumption.windowNote")}</Typography.Text>
      <Space wrap>
        <Link to={`/sync/consumptions?${context}`}>{t("nav.consumptionRecords")}</Link>
        <Link to={`/sync/consumptions?${exhausted}`}>{t("consumption.exhaustedRecords")}</Link>
        {filters.app_id != null && <Link to={`/sync/apps?appId=${filters.app_id}`}>{t("consumption.appLink", { id: filters.app_id })}</Link>}
        <Link to={`/sync/monitor?${context}`}>{t("nav.queryMonitor")}</Link>
      </Space>
      {monitor.isPending ? <div role="status" aria-label={t("consumption.loadingMonitor")}><Spin /></div>
        : monitor.isError ? <ErrorText error={monitor.error} />
        : data && <section aria-label={t("consumption.overview")}><Card title={t("consumption.overview")}>
          {!data.observed_total && <Empty description={t("consumption.emptyMonitor")} />}
          <Space wrap size="large">
            <Statistic title={t("consumption.observed")} value={data.observed_total} />
            <Statistic title={t("consumption.observedRetry")} value={data.observed_retry_count} />
            <Statistic title={t("consumption.currentRetry")} value={data.current_retry_count ?? "—"} />
            <Statistic title={t("consumption.exhausted")} value={data.exhausted_count} />
          </Space>
          {data.verification === "unavailable" && <Alert type="warning" message={t("consumption.unavailable")} style={{ marginTop: 16 }} />}
          {data.checked_at !== null && <Typography.Paragraph>{t("consumption.checkedAt")} · {formatTime(data.checked_at)}</Typography.Paragraph>}
          <Table<{ status: ConsumptionRecord["status"]; count: number }> rowKey="status" pagination={false} dataSource={Object.entries(data.by_status).map(([status, count]) => ({ status: status as ConsumptionRecord["status"], count }))} columns={[
            { title: t("sync.status"), render: (_, row) => t(`consumption.status.${row.status}`) },
            { title: t("consumption.observed"), dataIndex: "count" },
          ]} />
        </Card></section>}
    </Space>
  </Page>;
}
