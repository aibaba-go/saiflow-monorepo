import { useState, type ReactNode } from "react";

import { useT } from "../i18n";
import { useLanguage } from "../stores/language";
import { arAging, catSummary, monthlyAmounts, poStatusCounts, topN, transactionRows } from "./aggregate";
import { BarRanking } from "./components/BarRanking";
import { DocumentDrawer } from "./components/DocumentDrawer";
import { DonutChart } from "./components/DonutChart";
import { FilterChips } from "./components/FilterChips";
import { InsightList } from "./components/InsightList";
import { KpiCard } from "./components/KpiCard";
import { LineChart } from "./components/LineChart";
import { RecommendationList } from "./components/RecommendationList";
import { TransactionTable } from "./components/TransactionTable";
import { SERIES_TONES, type Tone } from "./components/tones";
import { daysInMonth, dayOf, ymdOf } from "./dates";
import { DemoFrame, DemoPanel } from "./DemoFrame";
import { delta, formatBaht, formatMillions, monthShort } from "./format";
import { expenseInsights, expenseRecommendations, salesInsights, salesRecommendations } from "./insights";
import { agingName, poName, prodName, typeName } from "./labels";
import { PRODUCTS } from "./mockData";
import { useDemoDashboard, type CatView } from "./store";
import { FILTER_KEYS, filterLabel, insightText, recommendationText } from "./text";
import type { AgingKey, DemoDoc, DemoTab, PoStatus } from "./types";
import { useDemoData } from "./useDemoData";
import { TABLE_ID, useGoTo, useScrollToTableOnJump } from "./useGoTo";

const TABS: Record<CatView, readonly DemoTab[]> = {
  expense: ["ALL", "PO", "GRN", "INV", "RCPT", "CN"],
  sales: ["ALL", "SO", "DN", "INV", "RCPT"],
};
const PO_TONES: Record<PoStatus, Tone> = { COMPLETED: "ok", PARTIAL: "warn", OVERDUE: "bad", OPEN: "muted" };
const AGING_TONES: Record<AgingKey, Tone> = { A0: "ok", A1: "warn", A2: "orange", A3: "bad" };

/** The Expense or Sales dashboard (FR-SYS-204, FR-SYS-205): the same layout over one side. */
export function CategoryDashboard({ view, actions, onDownload }: {
  view: CatView;
  /** page-level actions (export report) */
  actions?: ReactNode;
  onDownload?: (doc: DemoDoc) => void;
  onExportRows?: (rows: readonly DemoDoc[]) => void;
}) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const data = useDemoData();
  const { docs, period, site, start, today, compare } = data;
  const isExpense = view === "expense";
  const cat = isExpense ? "EXP" : "SAL";
  const goTo = useGoTo();
  useScrollToTableOnJump();
  const state = useDemoDashboard((s) => s[view]);
  const recs = useDemoDashboard((s) => s.recs);
  const { setPreset, setTab, toggleFilter, removeFilter, clearFilters, showMore, toggleRec } = useDemoDashboard.getState();
  const [open, setOpen] = useState<DemoDoc | null>(null);

  const cur = catSummary(docs, cat, period.from, period.to, site);
  const prev = catSummary(docs, cat, period.prevFrom, period.prevTo, site);
  const countOf = (list: DemoDoc[]) => (isExpense ? list.filter((d) => d.type === "PO").length : list.length);
  const [year] = ymdOf(period.to);
  const thisYear = monthlyAmounts(docs, cat, year, { today, start, site });
  const lastYear = monthlyAmounts(docs, cat, year - 1, { today, start, site });
  const band = thisYear.map((_, i) => i).filter((i) => dayOf(year, i + 1, daysInMonth(year, i + 1)) >= period.from && dayOf(year, i + 1, 1) <= period.to);
  const ctx = { docs, period, site, start, today };
  const insights = isExpense ? expenseInsights(ctx) : salesInsights(ctx);
  const recommendations = (isExpense ? expenseRecommendations(ctx) : salesRecommendations(ctx)).map((r) => ({ id: r.id, ...recommendationText(t, r, lang) }));
  const rows = transactionRows(docs, cat, period, site, state.tab, state.filters);
  const top5 = topN(cur.byParty, 5);
  const millions = (v: number) => formatMillions(v, lang);

  const status = isExpense
    ? (() => {
        const counts = poStatusCounts(cur.list);
        const total = Object.values(counts).reduce((a, b) => a + b, 0);
        return (
          <DonutChart
            title={t("demo.po.title")}
            segments={(Object.keys(counts) as PoStatus[]).map((k) => ({ key: k, label: poName(t, k), value: counts[k], tone: PO_TONES[k] }))}
            center={total.toLocaleString("en-US")}
            centerSub={t("demo.po.unit")}
            selected={state.filters.po ?? null}
            onSelect={(k) => toggleFilter(view, "po", k)}
          />
        );
      })()
    : (() => {
        const aging = arAging(docs, period.to, site);
        return (
          <DonutChart
            title={t("demo.ar.title")}
            segments={(["A0", "A1", "A2", "A3"] as const).map((k) => ({ key: k, label: agingName(t, k), value: aging[k], tone: AGING_TONES[k] }))}
            center={formatMillions(aging.total, "en")}
            centerSub={t("demo.ar.outstanding")}
            selected={state.filters.aging && state.filters.aging !== "GT60" ? state.filters.aging : null}
            onSelect={(k) => toggleFilter(view, "aging", k)}
          />
        );
      })();

  return (
    <DemoFrame name={`demo-${view}`} prefix={view} data={data} actions={actions}>
      <div className="pc-demo-grid">
        <div className="pc-demo-span-6">
          <KpiCard label={isExpense ? t("demo.kpi.totalExpense") : t("demo.kpi.totalSales")} value={formatBaht(cur.amount)} delta={delta(cur.amount, prev.amount)} compare={compare} icon="report" tone="amber" />
        </div>
        <div className="pc-demo-span-6">
          <KpiCard label={isExpense ? t("demo.kpi.purchaseOrders") : t("demo.kpi.salesDocs")} value={countOf(cur.list).toLocaleString("en-US")} delta={delta(countOf(cur.list), countOf(prev.list))} compare={compare} icon={isExpense ? "cart" : "file"} />
        </div>
        <DemoPanel title={isExpense ? t("demo.trend.expense") : t("demo.trend.sales")} span="pc-demo-span-5" extra={<span className="pc-panel__sub">{t("demo.trend.unit")}</span>}>
          <LineChart
            title={isExpense ? t("demo.trend.expense") : t("demo.trend.sales")}
            labels={thisYear.map((_, i) => monthShort(i + 1, lang))}
            series={[
              { name: String(year), values: thisYear, tone: "c1" },
              { name: String(year - 1), values: lastYear, tone: "c5" },
            ]}
            band={band}
            format={millions}
            axisFormat={(v) => (v / 1e6).toFixed(v >= 1e7 || v === 0 ? 0 : 1)}
            onPick={(i) => setPreset({ kind: "month", year, month: i + 1 })}
          />
        </DemoPanel>
        <DemoPanel title={isExpense ? t("demo.expense.types") : t("demo.sales.categories")} span="pc-demo-span-4">
          <DonutChart
            title={isExpense ? t("demo.expense.types") : t("demo.sales.categories")}
            segments={PRODUCTS[cat].map(([k], i) => ({ key: k, label: prodName(t, k), value: cur.byProd[k] ?? 0, tone: SERIES_TONES[i]! }))}
            center={formatMillions(cur.amount, "en")}
            centerSub={t("demo.total")}
            selected={state.filters.prod ?? null}
            onSelect={(k) => toggleFilter(view, "prod", k)}
          />
        </DemoPanel>
        <div className="pc-demo-span-3 pc-demo-span-m12">
          <InsightList items={insights.map((x) => ({ id: x.id, tone: x.tone, icon: x.icon, text: insightText(t, x, lang, compare) }))} onPick={(i) => goTo(insights[i]!.target)} />
        </div>
        <DemoPanel title={isExpense ? t("demo.top5.suppliers") : t("demo.top5.customers")} span="pc-demo-span-4">
          <BarRanking title={isExpense ? t("demo.top5.suppliers") : t("demo.top5.customers")} rows={top5} total={cur.amount} format={millions} selected={state.filters.party ?? null} onSelect={(p) => toggleFilter(view, "party", p)} />
        </DemoPanel>
        <DemoPanel title={isExpense ? t("demo.po.title") : t("demo.ar.title")} span="pc-demo-span-4">{status}</DemoPanel>
        <DemoPanel title={t("demo.recs.title")} span="pc-demo-span-4 pc-demo-span-m12">
          <RecommendationList items={recommendations} done={recs} onToggle={toggleRec} />
        </DemoPanel>
        <section className="pc-panel pc-demo-panel pc-demo-span-12" id={TABLE_ID} aria-label={t("demo.tx.recent")}>
          <div className="pc-panel__heading">
            <div className="pc-demo-tabs pc-demo-tabs--boxed" role="tablist" aria-label={t("demo.tx.recent")}>
              {TABS[view].map((k) => (
                <button key={k} type="button" role="tab" className="pc-demo-tab" aria-selected={state.tab === k} onClick={() => setTab(view, k)}>
                  {k === "ALL" ? t("demo.tx.recent") : typeName(t, k)}
                </button>
              ))}
            </div>
          </div>
          <div className="pc-panel__body pc-demo-tx">
            <FilterChips
              chips={FILTER_KEYS.filter((k) => state.filters[k]).map((k) => ({ key: k, label: filterLabel(t, k, state.filters) }))}
              onRemove={(k) => removeFilter(view, k as (typeof FILTER_KEYS)[number])}
              onClear={() => clearFilters(view)}
            />
            <TransactionTable
              rows={rows}
              limit={state.limit}
              refDay={period.to}
              partyLabel={isExpense ? t("demo.col.supplier") : t("demo.col.customer")}
              onShowMore={() => showMore(view)}
              onView={setOpen}
              onDownload={(d) => onDownload?.(d)}
            />
          </div>
        </section>
      </div>
      <DocumentDrawer doc={open} refDay={period.to} onClose={() => setOpen(null)} onExport={(d) => onDownload?.(d)} />
    </DemoFrame>
  );
}
