import { useQuery } from "@tanstack/react-query";
import { Modal, Spin, Typography } from "antd";

import { ErrorText } from "../../components/ErrorText";
import { useT } from "../../i18n";
import { syncApi } from "../../services/sync";

export function DdlDialog({ templateId, onClose }: { templateId: number; onClose: () => void }) {
  const t = useT();
  const query = useQuery({ queryKey: ["sync", "ddl", templateId], queryFn: () => syncApi.ddlSuggestion(templateId) });
  return <Modal open title={t("sync.ddl")} onCancel={onClose} footer={null} width={850}>
    <Typography.Paragraph>{t("sync.ddlNote")}</Typography.Paragraph>
    {query.isPending ? <Spin /> : query.isError ? <ErrorText error={query.error} /> : <Typography.Paragraph copyable={{ text: query.data.sql }}><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{query.data.sql}</pre></Typography.Paragraph>}
  </Modal>;
}
