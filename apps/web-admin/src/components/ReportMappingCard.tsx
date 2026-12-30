import { ReportMappingForm } from "@saiflow/ui/report-mapping";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Card, Spin } from "antd";
import { useState } from "react";

import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { ApiError } from "../services/errors";
import { templates } from "../services/templates";
import { useLanguage } from "../stores/language";
import { ErrorText } from "./ErrorText";

/** What a system template means for the invoice and receipt dashboards (FR-REPORT-040). The
 * mapping of an organization's own template is shown read-only: the organization decides. */
export function ReportMappingCard({ templateId, versionId, tenantTemplate }: { templateId: number; versionId: number | undefined; tenantTemplate: boolean }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [error, setError] = useState<unknown>(null);
  const key = ["report-mapping", templateId, versionId];
  const query = useQuery({ queryKey: key, queryFn: () => templates.reportMapping(templateId) });
  const save = useSubmit(async (doc_type: "INVOICE" | "RECEIPT" | "NONE", fields: Record<string, string>) => {
    setError(null);
    try {
      const out = await templates.saveReportMapping(templateId, { revision: query.data!.revision, doc_type, fields });
      queryClient.setQueryData(key, out);
      void message.success(t("map.saved", { n: Object.values(out.documents ?? {}).reduce((a, b) => a + b, 0) }));
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.code === "revision_conflict") void query.refetch();
    }
  });
  const problems = error instanceof ApiError ? (error.details?.problems as { field: string; code: string }[] | undefined) : undefined;
  return (
    <Card title={t("map.title")}>
      {tenantTemplate && <Alert type="info" showIcon message={t("map.tenantNote")} style={{ marginBottom: 12 }} />}
      <ErrorText error={query.error ?? error} />
      {query.isPending ? <Spin /> : query.data && (
        <ReportMappingForm
          key={`${versionId}/${query.data.revision}`}
          mapping={query.data}
          lang={lang}
          saving={save.pending}
          problems={problems}
          onSave={(type, fields) => void save.run(type, fields)}
        />
      )}
    </Card>
  );
}
