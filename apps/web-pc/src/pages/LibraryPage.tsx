import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, DatePicker, Input, Modal, Select, Tooltip } from "antd";
import type { Dayjs } from "dayjs";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { ErrorText } from "../components/ErrorText";
import { Page } from "../components/Page";
import { useT, type MessageKey } from "../i18n";
import { Icon } from "../layout/icons";
import { useSubmit } from "../hooks/useSubmit";
import { deleteUnconfirmedJob, useJobs, useStageCounts, type JobOut } from "../ocr/api";
import { JobTable } from "../ocr/JobTable";
import { api, call } from "../services/api";
import { ApiError, errorMessage } from "../services/errors";
import { can } from "../tenants/permissions";
import { useTenant } from "../tenants/useTenant";

/** The stage tabs, in the prototype's order; every stage of the list API stays reachable. */
const STAGES = ["VERIFYING", "PENDING_REVIEW", "CONFIRMED", "OCR_PROCESSING", "TEMPLATE_MATCHING", "OCR_FAILED"] as const;
const TABS: (string | undefined)[] = [undefined, ...STAGES];
const PAGE_SIZE = 20;

const isStage = (s: string | null): s is (typeof STAGES)[number] => STAGES.includes(s as (typeof STAGES)[number]);

function Library() {
  const t = useT();
  const navigate = useNavigate();
  const { tenant } = useTenant();
  const [params, setParams] = useSearchParams();
  // A metric on the home page opens the library on its stage (?stage=…).
  const [stage, setStage] = useState<string | undefined>(() => {
    const s = params.get("stage");
    return isStage(s) ? s : undefined;
  });
  const [template, setTemplate] = useState<string | undefined>();
  const [range, setRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [keyword, setKeyword] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<JobOut | null>(null);
  const client = useQueryClient();
  const { message } = App.useApp();
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const refresh = (id: string) => Promise.all([
    client.invalidateQueries({ queryKey: ["jobs", tenant?.tenant_id] }),
    client.invalidateQueries({ queryKey: ["job", tenant?.tenant_id, id] }),
    client.invalidateQueries({ queryKey: ["result", tenant?.tenant_id, id] }),
    client.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] === "dashboard" && queryKey[2] === tenant?.tenant_id }),
  ]);
  const submit = useSubmit(async () => {
    if (!selected) return;
    try {
      await deleteUnconfirmedJob(selected.id);
      await refresh(selected.id);
      if (mounted.current) {
        setSelected(null);
        void message.success(t("library.deleted"));
      }
    } catch (error) {
      if (error instanceof ApiError && error.code === "job_state_changed") {
        await refresh(selected.id);
        if (mounted.current) setSelected(null);
      }
      if (mounted.current) void message.error(errorMessage(error, t));
    }
  });
  useEffect(() => {
    // read once: later filters live in the page, and a tenant switch starts empty
    if (params.has("stage")) setParams({}, { replace: true });
  }, [params, setParams]);
  const templates = useQuery({
    queryKey: ["templates", tenant?.tenant_id],
    queryFn: () => call(api.GET("/api/v1/templates")),
    enabled: tenant !== null,
  });
  useEffect(() => {
    if (keyword.trim() === q) return;
    const timer = setTimeout(() => {
      setQ(keyword.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [keyword, q]);
  const jobs = useJobs({
    page,
    pageSize: PAGE_SIZE,
    stage,
    q: q || undefined,
    template,
    createdFrom: range?.[0]?.format("YYYY-MM-DD"),
    createdTo: range?.[1]?.format("YYYY-MM-DD"),
  });
  const counts = useStageCounts(TABS);
  if (jobs.data && !jobs.isFetching) {
    const last = Math.max(1, Math.ceil(jobs.data.total / PAGE_SIZE));
    if (page > last) setPage(last);
  }
  const changed = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };
  const filtered = Boolean(stage || template || range || keyword);
  const reset = () => {
    setStage(undefined);
    setTemplate(undefined);
    setRange(null);
    setKeyword("");
    setQ("");
    setPage(1);
  };

  return (
    <Page
      name="library"
      title={t("nav.library")}
      description={t("layout.desc.library")}
      extra={
        can(tenant, "upload_ocr") && (
          <Button type="primary" icon={<Icon name="plus" />} onClick={() => navigate("/upload")}>
            {t("home.uploadCta")}
          </Button>
        )
      }
    >
      <section className="pc-panel pc-library">
        <div className="pc-tabs" role="tablist" aria-label={t("library.stage")}>
          {TABS.map((s, i) => {
            const n = counts[i]?.data;
            return (
              <button
                key={s ?? "all"}
                type="button"
                role="tab"
                aria-selected={stage === s}
                data-stage={s ?? "ALL"}
                className={`pc-tab${stage === s ? " is-active" : ""}`}
                onClick={() => changed(setStage)(s)}
              >
                {s ? t(`stage.${s}` as MessageKey) : t("library.all")}
                {n !== undefined && <b className="num">{n}</b>}
              </button>
            );
          })}
        </div>
        <div className="pc-filters">
          <Input
            className="pc-filters__search"
            aria-label={t("library.search")}
            placeholder={t("library.search")}
            prefix={<Icon name="search" />}
            allowClear
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Select
            className="pc-filters__select"
            aria-label={t("library.template")}
            allowClear
            placeholder={t("library.allTemplates")}
            value={template}
            onChange={changed(setTemplate)}
            options={[
              ...(templates.data ?? []).map((x) => ({ value: String(x.template_id), label: x.name, title: x.name })),
              { value: "generic", label: t("review.generic"), title: t("review.generic") },
            ]}
          />
          <DatePicker.RangePicker
            className="pc-filters__dates"
            aria-label={t("library.dates")}
            allowEmpty={[true, true]}
            placeholder={[t("library.dateFrom"), t("library.dateTo")]}
            value={range}
            onChange={(v) => changed(setRange)(v as [Dayjs | null, Dayjs | null] | null)}
          />
          <Tooltip title={t("library.reset")}>
            <Button className="pc-filters__reset" aria-label={t("library.reset")} icon={<Icon name="reset" />} disabled={!filtered} onClick={reset} />
          </Tooltip>
        </div>
        {jobs.isError && (
          <div className="pc-library__error">
            <ErrorText error={jobs.error} />
          </div>
        )}
        <JobTable
          rows={jobs.data?.items ?? []}
          loading={jobs.isPending}
          emptyText={t("library.empty")}
          onDelete={setSelected}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total: jobs.data?.total ?? 0,
            showSizeChanger: false,
            showTotal: (n) => t("library.total", { n, size: PAGE_SIZE }),
            onChange: setPage,
          }}
        />
      </section>
      {selected && <Modal
        open
        title={t("library.deleteTitle", { name: selected.file_name })}
        okText={t("common.delete")}
        cancelText={t("common.cancel")}
        okButtonProps={{ danger: true, loading: submit.pending, autoInsertSpace: false, "aria-label": t("common.delete") }}
        cancelButtonProps={{ disabled: submit.pending, autoInsertSpace: false }}
        closable={!submit.pending}
        keyboard={!submit.pending}
        maskClosable={!submit.pending}
        onOk={() => void submit.run()}
        onCancel={() => { if (!submit.pending) setSelected(null); }}
        destroyOnHidden
      >
        <p>{t("library.deleteNotice")}</p>
      </Modal>}
      <p className="pc-notice">
        <Icon name="info" />
        {t("library.notice")}
      </p>
    </Page>
  );
}

/** The document library (FR-SYS-130): the current tenant's visible tasks with combined
 * filters, 20 a page; a tenant switch starts with empty filters. */
export function LibraryPage() {
  const { tenant } = useTenant();
  return <Library key={tenant?.tenant_id ?? "none"} />;
}
