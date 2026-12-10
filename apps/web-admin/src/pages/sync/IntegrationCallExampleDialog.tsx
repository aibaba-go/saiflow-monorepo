import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Empty, Form, Modal, Select, Space, Spin } from "antd";
import { useState } from "react";

import { ErrorText } from "../../components/ErrorText";
import { useT } from "../../i18n";
import { integrationApi, integrationKeys } from "../../services/integration";
import { ownerLabel } from "../../services/templates";

interface IntegrationCallExampleDialogProps {
  appId: number;
  onClose: () => void;
}

export function IntegrationCallExampleDialog({ appId, onClose }: IntegrationCallExampleDialogProps) {
  const t = useT();
  const { message } = App.useApp();
  const [selected, setSelected] = useState<string>();
  const [operation, setOperation] = useState<"query" | "retry-query" | "confirm" | "fail">("query");
  const detail = useQuery({
    queryKey: integrationKeys.app(appId),
    queryFn: () => integrationApi.getApp(appId),
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const app = detail.data;
  const grant = app?.grants.find(item => `${item.tenant_id}:${item.rule_id}` === selected) ?? app?.grants[0];
  const body = grant ? {
    ruleCode: grant.rule_code, tenantId: String(grant.tenant_id),
    ...(operation === "query" || operation === "retry-query" ? { page: 1, pageSize: 100 } : { recordId: "<recordId>", version: "<version>", attemptId: "<attemptId>" }),
    ...(operation === "fail" ? { errorCode: "CLIENT_PROCESSING_FAILED" } : {}),
  } : null;
  const request = app && body
    ? `POST /api/integration/v1/${operation}\nContent-Type: application/json\nappid: ${app.appid}\nappSecret: ${app.app_secret}\n\n${JSON.stringify(body, null, 2)}`
    : "";
  const copy = async () => {
    try { await navigator.clipboard.writeText(request); void message.success(t("integration.copied")); }
    catch { void message.error(t("integration.copyFailed")); }
  };

  return <Modal open width={800} title={t("integration.callExample")} onCancel={onClose}
    footer={<Button onClick={onClose}>{t("common.cancel")}</Button>}>
    {detail.isPending || detail.isFetching ? <div role="status" aria-label={t("integration.loadingApps")}><Spin /></div>
      : detail.isError ? <Space direction="vertical" style={{ width: "100%" }}>
        <ErrorText error={detail.error} />
        <Button onClick={() => void detail.refetch()}>{t("common.retry")}</Button>
      </Space>
        : <Space direction="vertical" size="large" style={{ width: "100%" }}>
          <Alert role="alert" type="warning" showIcon message={t("integration.exampleWarning")} />
          {!grant ? <Empty description={t("integration.noExampleGrants")} /> : <>
            <Form layout="vertical" style={{ width: "100%" }}>
              <Form.Item label={t("integration.operation")} htmlFor="integration-example-operation">
                <Select id="integration-example-operation" value={operation} onChange={setOperation} options={(["query", "retry-query", "confirm", "fail"] as const).map(value => ({ value, label: t(`integration.operation.${value}`) }))} />
              </Form.Item>
              <Form.Item label={t("integration.exampleGrant")} htmlFor="integration-example-grant">
                <Select id="integration-example-grant" value={`${grant.tenant_id}:${grant.rule_id}`} onChange={setSelected}
                  options={app!.grants.map(item => ({ value: `${item.tenant_id}:${item.rule_id}`, label: `${ownerLabel(item.tenant, t)} · ${item.tenant_id} · ${item.rule_name} · ${item.rule_code}` }))} />
              </Form.Item>
            </Form>
            <p>{t("integration.lifecycleHelp")}</p>
            <pre aria-label={t("integration.requestExample")} style={{ margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere", width: "100%" }}>{request}</pre>
            <Button onClick={() => void copy()}>{t("integration.copyExample")}</Button>
          </>}
        </Space>}
  </Modal>;
}
