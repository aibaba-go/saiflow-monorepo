import { ReportMappingForm } from "@saiflow/ui/report-mapping";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Spin } from "antd";
import { useState } from "react";

import { ErrorText } from "../components/ErrorText";
import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { api, call } from "../services/api";
import { ApiError } from "../services/errors";
import { useLanguage } from "../stores/language";

const tpl = (id: number) => ({ params: { path: { template_id: id } } });

/** What the template means for the dashboards (FR-REPORT-040). */
export function ReportMappingCard({ tenant, templateId, versionId }: { tenant: number; templateId: number; versionId: number | undefined }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [error, setError] = useState<unknown>(null);
  // a new version has other fields
  const key = ["report-mapping", tenant, templateId, versionId] as const;
  const query = useQuery({
    queryKey: key,
    queryFn: () => call(api.GET("/api/v1/managed-templates/{template_id}/report-mapping", tpl(templateId))),
  });
  const save = useSubmit(async (doc_type: "INVOICE" | "RECEIPT" | "NONE", fields: Record<string, string>) => {
    setError(null);
    try {
      const out = await call(
        api.PUT("/api/v1/managed-templates/{template_id}/report-mapping", { ...tpl(templateId), body: { revision: query.data!.revision, doc_type, fields } }),
      );
      queryClient.setQueryData(key, out);
      void queryClient.invalidateQueries({ queryKey: ["dashboards", tenant] });
      const n = Object.values(out.documents ?? {}).reduce((a, b) => a + b, 0);
      void message.success(t("map.saved", { n }));
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.code === "revision_conflict") void query.refetch();
    }
  });
  const problems = error instanceof ApiError ? (error.details?.problems as { field: string; code: string }[] | undefined) : undefined;
  return (
    <section className="pc-panel" aria-label={t("map.title")}>
      <div className="pc-panel__heading"><h2>{t("map.title")}</h2></div>
      <div className="pc-panel__body">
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
      </div>
    </section>
  );
}
