import { Alert, Button, Modal, Space } from "antd";

import { useSubmit } from "../../hooks/useSubmit";
import { useT } from "../../i18n";

export function PublishDialog({ onClose, onPublish }: { onClose: () => void; onPublish: () => Promise<void> }) {
  const t = useT();
  const submit = useSubmit(onPublish);
  return <Modal open title={t("integration.publishTitle")} onCancel={submit.pending ? undefined : onClose} footer={null} closable={!submit.pending} maskClosable={!submit.pending}>
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Alert type="info" showIcon message={t("integration.stockNote")} />
      <Alert type="warning" showIcon message={t("integration.sharedNote")} />
      <Space><Button type="primary" loading={submit.pending} onClick={() => void submit.run()}>{t("integration.publish")}</Button><Button disabled={submit.pending} onClick={onClose}>{t("common.cancel")}</Button></Space>
    </Space>
  </Modal>;
}
