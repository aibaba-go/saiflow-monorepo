import { useQuery } from "@tanstack/react-query";
import { Card, Result, Space, Spin, Tag, Typography } from "antd";

import type { BackendHealth } from "@saiflow/api-client";

import { useAdmin } from "../auth/session";
import { ErrorText } from "../components/ErrorText";
import { formatTime } from "../format";
import { useT } from "../i18n";
import { fetchBackendHealth } from "../services/health";
import { syncApi, syncKeys } from "../services/sync";

function label(health: BackendHealth | undefined, failed: boolean): string {
  if (failed) return "Backend: UNREACHABLE";
  if (!health) return "Backend: checking…";
  if (health.state === "ok") return `Backend: OK (${health.version})`;
  if (health.state === "degraded") return `Backend: DEGRADED (${health.version})`;
  return "Backend: UNREACHABLE";
}

const STATUS = { ok: "success", degraded: "warning", unreachable: "error" } as const;

export function HealthPage() {
  const t = useT();
  const admin = useAdmin();
  const sync = useQuery({ queryKey: syncKeys.overview, queryFn: syncApi.overview, enabled: !!admin.data });
  const { data, isError } = useQuery({ queryKey: ["backend-health"], queryFn: fetchBackendHealth });
  const status = isError ? "error" : data ? STATUS[data.state] : "info";
  return (
    <div className="ad-standalone">
      <div className="ad-standalone__card">
        <Result
          status={status}
          title={<Typography.Title level={2}>{"SaiFlow Admin"}</Typography.Title>}
          subTitle={<Typography.Text>{label(data, isError)}</Typography.Text>}
        />
        {admin.data && <Card title={t("sync.healthTitle")}>
          {sync.isPending ? <Spin /> : sync.isError ? <ErrorText error={sync.error} /> : <Space direction="vertical" style={{ width: "100%" }}>
            <Typography.Text>{t("sync.healthSwitch", { status: t(sync.data.enabled ? "sync.enabled" : "sync.disabled") })}</Typography.Text>
            <Typography.Text>{t("sync.healthTotal", { n: sync.data.total_records })}</Typography.Text>
            <Typography.Text type={sync.data.failed ? "danger" : undefined}>{t("sync.healthFailures", { n: sync.data.failed })}</Typography.Text>
            {sync.data.targets.map(target => <Card key={target.id} size="small" title={target.name}>
              <Space direction="vertical"><Tag>{t(target.status === "ENABLED" ? "sync.enabled" : "sync.disabled")}</Tag>
                <Typography.Text>{target.last_check ? `${t(target.last_check.ok ? "sync.connected" : "sync.failed")} · ${formatTime(target.last_check.at)}` : t("sync.notChecked")}</Typography.Text>
                {(target.last_check?.items ?? []).filter(item => !item.ok).map((item, index) => <Typography.Text key={index} type="danger">{item.detail}{item.fix ? ` · ${item.fix}` : ""}</Typography.Text>)}
              </Space>
            </Card>)}
          </Space>}
        </Card>}
      </div>
    </div>
  );
}
