import { Button, Table } from "antd";
import { Link, useNavigate } from "react-router-dom";

import { useT } from "../i18n";
import { Icon, type IconName } from "../layout/icons";
import { useLanguage } from "../stores/language";
import { catSummary, docTrend, inRange, topN } from "./aggregate";
import { BarRanking } from "./components/BarRanking";
import { DonutChart } from "./components/DonutChart";
import { InsightList } from "./components/InsightList";
import { KpiCard } from "./components/KpiCard";
import { LineChart } from "./components/LineChart";
import { WorkflowTag } from "./components/StatusTag";
import { SERIES_TONES } from "./components/tones";
import { DemoFrame, DemoPanel } from "./DemoFrame";
import { delta, formatDay, formatMillions, monthShort } from "./format";
import { overviewInsights } from "./insights";
import { catName, typeName } from "./labels";
import { useDemoDashboard, type OverviewState } from "./store";
import { insightText } from "./text";
import type { DemoCat, DemoDoc, DemoType } from "./types";
import { useDemoData } from "./useDemoData";
import { DEMO_PATHS, useGoTo } from "./useGoTo";

type TileKey = DemoType | DemoCat | "EXPORTED";
const TILES: Record<OverviewState["businessTab"], readonly TileKey[]> = {
  ALL: ["EXP", "SAL", "OTH", "EXPORTED"],
  EXP: ["PO", "GRN", "INV", "RCPT"],
  SAL: ["SO", "DN", "INV", "RCPT"],
  OTH: ["QT", "OTH"],
};
const TILE_ICONS: Partial<Record<TileKey, IconName>> = { EXP: "cart", SAL: "store", PO: "cart", SO: "store", GRN: "download", DN: "arrow", RCPT: "check", EXPORTED: "download" };
const count = (n: number) => n.toLocaleString("en-US");

/** The General dashboard (FR-SYS-203). */
export function OverviewDashboard() {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const data = useDemoData();
  const { docs, period, site, start, today, compare } = data;
  const goTo = useGoTo();
  const navigate = useNavigate();
  const overview = useDemoDashboard((s) => s.overview);
  const setOverviewTab = useDemoDashboard((s) => s.setOverviewTab);

  const current = inRange(docs, period.from, period.to, site);
  const previous = inRange(docs, period.prevFrom, period.prevTo, site);
  const exported = (list: DemoDoc[]) => list.filter((d) => d.exported).length;
  const trend = docTrend(docs, period, site, start);
  const labels = trend.labels.map((n) => (trend.unit === "month" ? monthShort(n, lang) : t(trend.labels.length > 6 ? "demo.trend.weekShort" : "demo.trend.week", { n })));
  const byType = { INV: 0, DN: 0, PO: 0, REST: 0 };
  for (const d of current) byType[d.type === "INV" || d.type === "DN" || d.type === "PO" ? d.type : "REST"]++;
  const insights = overviewInsights({ docs, period, site, start, today });

  const tab = overview.businessTab;
  const tileMatch = (k: TileKey) => (d: DemoDoc) =>
    k === "EXPORTED" ? d.exported : k === "EXP" || k === "SAL" || (k === "OTH" && tab === "ALL") ? d.cat === k : d.cat === tab && d.type === k;
  const tileLabel = (k: TileKey) =>
    k === "EXPORTED" ? t("demo.kpi.exported") : tab === "ALL" ? catName(t, k as DemoCat) : typeName(t, k as DemoType);
  const tileTarget = (k: TileKey) => {
    if (tab === "ALL") return k === "EXP" ? { view: "expense" as const } : k === "SAL" ? { view: "sales" as const } : null;
    if (tab === "EXP" || tab === "SAL") return { view: tab === "EXP" ? ("expense" as const) : ("sales" as const), tab: k as DemoType };
    return null;
  };

  const customers = overview.topTab === "CUS";
  const side = catSummary(docs, customers ? "SAL" : "EXP", period.from, period.to, site);
  const recent = [...current].sort((a, b) => b.day - a.day || b.id - a.id).slice(0, 5);

  return (
    <DemoFrame name="demo-overview" prefix="overview" data={data}>
      <div className="pc-demo-grid">
        <div className="pc-demo-span-7">
          <KpiCard label={t("demo.kpi.totalDocs")} value={count(current.length)} delta={delta(current.length, previous.length)} compare={compare} icon="file" />
        </div>
        <div className="pc-demo-span-5">
          <KpiCard label={t("demo.kpi.exported")} value={count(exported(current))} delta={delta(exported(current), exported(previous))} compare={compare} icon="download" tone="cyan" highlight={overview.highlight === "exported"} />
        </div>
        <DemoPanel title={t("demo.trend.docs")} span="pc-demo-span-5">
          <LineChart
            title={t("demo.trend.docs")}
            labels={labels}
            series={[
              { name: t("demo.trend.thisPeriod"), values: trend.current, tone: "c1" },
              { name: t("demo.trend.lastPeriod"), values: trend.previous, tone: "c5" },
            ]}
            format={count}
            axisFormat={count}
          />
        </DemoPanel>
        <DemoPanel title={t("demo.types.title")} span="pc-demo-span-4">
          <DonutChart
            title={t("demo.types.title")}
            segments={(["INV", "DN", "PO", "REST"] as const).map((k, i) => ({ key: k, label: k === "REST" ? catName(t, "OTH") : typeName(t, k), value: byType[k], tone: SERIES_TONES[i]! }))}
            center={count(current.length)}
            centerSub={t("demo.total")}
          />
        </DemoPanel>
        <div className="pc-demo-span-3 pc-demo-span-m12">
          <InsightList items={insights.map((x) => ({ id: x.id, tone: x.tone, icon: x.icon, text: insightText(t, x, lang, compare) }))} onPick={(i) => goTo(insights[i]!.target)} />
        </div>
        <DemoPanel
          title={t("demo.business.title")}
          span="pc-demo-span-7"
          extra={
            <div className="pc-demo-tabs" role="tablist" aria-label={t("demo.business.title")}>
              {(["ALL", "EXP", "SAL", "OTH"] as const).map((k) => (
                <button key={k} type="button" role="tab" className="pc-demo-tab" aria-selected={tab === k} onClick={() => setOverviewTab("businessTab", k)}>
                  {k === "ALL" ? t("demo.all") : catName(t, k)}
                </button>
              ))}
            </div>
          }
        >
          <div className="pc-demo-tiles">
            {TILES[tab].map((k) => {
              const c = current.filter(tileMatch(k)).length;
              const p = previous.filter(tileMatch(k)).length;
              const d = delta(c, p);
              const target = tileTarget(k);
              const body = (
                <>
                  <Icon name={TILE_ICONS[k] ?? "file"} />
                  <span className="pc-demo-tile__label">{tileLabel(k)}</span>
                  <strong className="pc-demo-tile__value num">{count(c)}</strong>
                  <span className={`pc-demo-delta pc-demo-delta--${d?.dir ?? "flat"}`}>{d?.text ?? "–"}</span>
                </>
              );
              const cls = `pc-demo-tile${k === "EXPORTED" && overview.highlight === "exported" ? " is-highlight" : ""}`;
              return target
                ? <button key={k} type="button" className={cls} data-testid="demo-tile" data-tile={k} onClick={() => goTo(target)}>{body}</button>
                : <div key={k} className={cls} data-testid="demo-tile" data-tile={k}>{body}</div>;
            })}
          </div>
        </DemoPanel>
        <DemoPanel
          title={t("demo.top.title")}
          span="pc-demo-span-5 pc-demo-span-m12"
          extra={<Link className="pc-text-link" to={DEMO_PATHS[customers ? "sales" : "expense"]}>{t("demo.viewDetails")}<Icon name="arrow" /></Link>}
        >
          <div className="pc-demo-tabs" role="tablist" aria-label={t("demo.top.title")}>
            {(["CUS", "SUP"] as const).map((k) => (
              <button key={k} type="button" role="tab" className="pc-demo-tab" aria-selected={overview.topTab === k} onClick={() => setOverviewTab("topTab", k)}>
                {k === "CUS" ? t("demo.top.customers") : t("demo.top.suppliers")}
              </button>
            ))}
          </div>
          <BarRanking
            title={customers ? t("demo.top.customers") : t("demo.top.suppliers")}
            rows={topN(side.byParty, 3)}
            total={side.amount}
            format={(v) => formatMillions(v, lang)}
            onSelect={(party) => goTo({ view: customers ? "sales" : "expense", filters: { party } })}
          />
        </DemoPanel>
        <DemoPanel title={t("demo.recent.title")} span="pc-demo-span-7">
          <Table<DemoDoc>
            data-testid="demo-recent"
            rowKey="id"
            dataSource={recent}
            pagination={false}
            scroll={{ x: 560 }}
            locale={{ emptyText: t("demo.tx.empty") }}
            columns={[
              { key: "date", title: t("demo.col.date"), render: (_, d) => <span className="num">{formatDay(d.day, lang)}</span> },
              { key: "type", title: t("demo.col.type"), render: (_, d) => typeName(t, d.type) },
              { key: "no", title: t("demo.col.docNo"), render: (_, d) => <span className="num">{d.no}</span> },
              { key: "cat", title: t("demo.col.category"), render: (_, d) => catName(t, d.cat) },
              { key: "status", title: t("demo.col.status"), render: (_, d) => <WorkflowTag doc={d} /> },
            ]}
          />
        </DemoPanel>
        <section className="pc-panel pc-demo-banner pc-demo-span-5 pc-demo-span-m12">
          <h2>{t("demo.banner.title")}</h2>
          <p>{t("demo.banner.body")}</p>
          <Button onClick={() => navigate(DEMO_PATHS.sales)}>{t("demo.banner.action")}<Icon name="arrow" /></Button>
        </section>
      </div>
    </DemoFrame>
  );
}
