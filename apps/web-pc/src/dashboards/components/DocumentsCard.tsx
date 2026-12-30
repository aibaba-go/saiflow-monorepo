import { App, Button, Table, Tag, type TableColumnsType } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { useSubmit } from "../../hooks/useSubmit";
import { useT, type MessageKey, type T } from "../../i18n";
import { Icon } from "../../layout/icons";
import { errorMessage } from "../../services/errors";
import { useLanguage, type Lang } from "../../stores/language";
import { downloadRows, isOwed, PAGE_SIZE, useRows, type Row } from "../api";
import { formatAmount, formatDate, formatMonth } from "../format";
import type { Period } from "../period";
import { useDashboards, useDrill, type Drill, type View } from "../store";
import { bucketName } from "./parts";
import { PaymentDialog } from "./PaymentDialog";

const STATUS_COLOR: Record<Row["status"], string> = { UNPAID: "warning", PARTIAL: "processing", PAID: "success" };

export function drillLabel(t: T, lang: Lang, drill: Drill): string {
  switch (drill.kind) {
    case "counterparty": return drill.name;
    case "salesman": return `${t("dash.salesman")}: ${drill.name ?? t("dash.notStated")}`;
    case "month": return formatMonth(drill.year, drill.month, lang);
    case "aging": return bucketName(t, drill.bucket);
    case "overdue": return `${t("dash.overdue")}: ${drill.name}`;
    case "dueSoon": return t("dash.dueSoon");
    case "duplicates": return t("dash.duplicates");
  }
}

/** The documents behind the page, or behind the figure that was clicked (FR-REPORT-038).
 * Payment state and dates are today's; "owed" is that of the cut-off date. */
export function DocumentsCard({ tenant, view, period, canExport }: { tenant: number; view: View; period: Period; canExport: boolean }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const { message } = App.useApp();
  const drill = useDrill(tenant, view);
  const setDrill = useDashboards((s) => s.setDrill);
  const scope = JSON.stringify([period, drill]);
  const [paging, setPaging] = useState({ scope, page: 1 });
  const page = paging.scope === scope ? paging.page : 1; // a new list starts at its first page
  const rows = useRows(tenant, view, period, drill, page);
  const count = rows.data?.totals.documents;
  useEffect(() => {
    // the last row of the last page was settled: go to the page that is last now
    if (count !== undefined && !rows.isPlaceholderData && page > 1 && (page - 1) * PAGE_SIZE >= count) {
      setPaging({ scope, page: Math.max(Math.ceil(count / PAGE_SIZE), 1) });
    }
  }, [count, rows.isPlaceholderData, page, scope]);
  const owed = isOwed(drill);
  const download = useSubmit(() => downloadRows(view, period, drill, lang));
  const card = useRef<HTMLElement>(null);
  const [paying, setPaying] = useState<string | null>(null);

  // bring the list into view when a figure was clicked, here or on another page
  const jumped = !!(useLocation().state as { toList?: boolean } | null)?.toList;
  const last = useRef(jumped ? "" : JSON.stringify(drill));
  useEffect(() => {
    const now = JSON.stringify(drill);
    if (drill && last.current !== now) card.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
    last.current = now;
  }, [drill]);

  const date = (iso: string | null) => (iso ? <span className="num">{formatDate(iso, lang)}</span> : <span className="pc-dash-none">–</span>);
  const amount = (value: string) => <span className="num">{formatAmount(value)}</span>;
  const party = t(view === "sales" ? "dash.col.customer" : view === "expense" ? "dash.col.supplier" : "dash.col.party");
  const columns: TableColumnsType<Row> = [
    {
      key: "no", title: t("dash.col.docNo"), render: (_, r) => (
        <span className="pc-dash-docno">
          <Link className="num" to={`/documents/${r.job_id}`}>{r.doc_no}</Link>
          {r.scan_job_ids.length > 1 && (
            <span className="pc-dash-scans" title={t("dash.scansHint")}>
              {t("dash.scans", { n: r.scan_job_ids.length })}
              {r.scan_job_ids.map((id, i) => <Link key={id} to={`/documents/${id}`} aria-label={`${r.doc_no} ${t("dash.scan", { n: i + 1 })}`}>{i + 1}</Link>)}
            </span>
          )}
        </span>
      ),
    },
    { key: "type", title: t("dash.col.type"), render: (_, r) => t(`dash.type.${r.doc_type}` as MessageKey) },
    ...(view === "overview" ? [{ key: "direction", title: t("dash.col.direction"), render: (_: unknown, r: Row) => t(`dash.direction.${r.direction}` as MessageKey) }] : []),
    {
      key: "party", title: party, ellipsis: true, width: 200, render: (_, r) => (
        <span title={r.counterparty_name}>
          {r.counterparty_name}
          {r.tax_id && <small className="pc-dash-sub num" title={r.tax_id_from_directory ? t("dash.taxFromDirectory") : undefined}>{r.tax_id}{r.tax_id_from_directory && " *"}</small>}
        </span>
      ),
    },
    { key: "date", title: t("dash.col.date"), render: (_, r) => date(r.doc_date) },
    {
      key: "due", title: t("dash.col.due"), render: (_, r) => (
        <>{date(r.due_date)}{r.due_date && r.due_source === "DERIVED" && <small className="pc-dash-sub" title={t("dash.derivedHint")}>{t("dash.derived")}</small>}</>
      ),
    },
    { key: "paidOn", title: t(view === "sales" ? "dash.col.receivedOn" : "dash.col.paidOn"), render: (_, r) => date(r.payment_date) },
    { key: "base", title: t("dash.col.base"), align: "right", render: (_, r) => amount(r.base) },
    { key: "total", title: t("dash.col.total"), align: "right", render: (_, r) => amount(r.total) },
    { key: "unpaid", title: t("dash.col.unpaid"), align: "right", render: (_, r) => amount(r.unpaid) },
    ...(owed && rows.data ? [{ key: "owed", title: t("dash.col.owedOn", { date: formatDate(rows.data.cutoff, lang) }), align: "right" as const, render: (_: unknown, r: Row) => amount(r.owed_at_cutoff) }] : []),
    { key: "status", title: t("dash.col.status"), render: (_, r) => <Tag className="pc-dash-tag" color={STATUS_COLOR[r.status]}>{t(`dash.status.${r.status}` as MessageKey)}</Tag> },
    {
      key: "pay", title: "", fixed: "right", render: (_, r) => (
        <Button size="small" type={r.can_edit && r.status !== "PAID" ? "primary" : "default"} ghost={r.can_edit && r.status !== "PAID"} aria-label={`${t(r.can_edit && r.status !== "PAID" ? (r.direction === "SALES" ? "pay.markReceived" : "pay.markPaid") : "pay.title")} ${r.doc_no}`} onClick={() => setPaying(r.job_id)}>
          {t(r.can_edit && r.status !== "PAID" ? (r.direction === "SALES" ? "pay.markReceived" : "pay.markPaid") : "pay.title")}
        </Button>
      ),
    },
  ];
  const sum = rows.data?.totals;
  return (
    <section ref={card} className="pc-panel pc-dash-panel pc-dash-span-12" aria-label={t("dash.documents")} data-testid="dash-documents">
      <div className="pc-panel__heading">
        <h2>{t("dash.documents")}</h2>
        {canExport && (
          <Button
            icon={<Icon name="download" />}
            loading={download.pending}
            disabled={!sum?.documents}
            onClick={() => void download.run().catch((e: unknown) => message.error(errorMessage(e, t)))}
          >
            {t("dash.export")}
          </Button>
        )}
      </div>
      <div className="pc-panel__body pc-dash-tx">
        {drill && (
          <div className="pc-dash-chips">
            <span>{t("dash.showing")}</span>
            <button type="button" className="pc-dash-chip" aria-label={t("dash.removeFilter", { name: drillLabel(t, lang, drill) })} onClick={() => setDrill(tenant, view, null)}>
              {drillLabel(t, lang, drill)}<Icon name="close" />
            </button>
          </div>
        )}
        {rows.isError ? (
          <div className="pc-dash-error"><ErrorText error={rows.error} /><Button onClick={() => void rows.refetch()}>{t("common.retry")}</Button></div>
        ) : (
          <Table<Row>
            className="pc-dash-table"
            rowKey="job_id"
            size="middle"
            loading={rows.isPending || rows.isPlaceholderData}
            dataSource={rows.data?.items ?? []}
            columns={columns}
            scroll={{ x: "max-content" }}
            locale={{ emptyText: t("dash.noDocuments") }}
            pagination={{
              current: page, pageSize: PAGE_SIZE, total: sum?.documents ?? 0, showSizeChanger: false, hideOnSinglePage: true,
              onChange: (p) => setPaging({ scope, page: p }),
            }}
          />
        )}
        {sum && !rows.isError && (
          <dl className="pc-dash-sums" data-testid="dash-sums">
            <div><dt>{t("dash.col.documents")}</dt><dd className="num">{sum.documents.toLocaleString("en-US")}</dd></div>
            <div><dt>{t("dash.col.base")}</dt><dd className="num">{formatAmount(sum.base)}</dd></div>
            <div><dt>{t("dash.col.total")}</dt><dd className="num">{formatAmount(sum.total)}</dd></div>
            <div><dt>{t("dash.col.unpaid")}</dt><dd className="num">{formatAmount(sum.unpaid)}</dd></div>
            {owed && <div><dt>{t("dash.col.owedOn", { date: formatDate(rows.data!.cutoff, lang) })}</dt><dd className="num">{formatAmount(sum.owed_at_cutoff)}</dd></div>}
          </dl>
        )}
      </div>
      <PaymentDialog tenant={tenant} jobId={paying} onClose={() => setPaying(null)} />
    </section>
  );
}
