import { Tag } from "antd";
import type { ReactNode } from "react";

import { Page } from "../components/Page";
import { useT, type MessageKey } from "../i18n";
import { PeriodSiteBar } from "./components/PeriodSiteBar";
import { DemoReminders } from "./components/DemoReminders";
import { reminders } from "./insights";
import { useDemoDashboard } from "./store";
import { useGoTo } from "./useGoTo";
import type { DemoData } from "./useDemoData";
import "./demoDashboards.css";

/** The heading of a demo dashboard: title with the "Demo data" badge, period and site,
 * demo reminders and page actions; the simulated-data note at the bottom (FR-SYS-202). */
export function DemoFrame({ name, prefix, data, actions, children }: {
  name: string;
  prefix: "overview" | "expense" | "sales";
  data: DemoData;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const t = useT();
  const goTo = useGoTo();
  const setPreset = useDemoDashboard((s) => s.setPreset);
  const setSite = useDemoDashboard((s) => s.setSite);
  return (
    <Page
      name={name}
      title={t(`demo.${prefix}.title` as MessageKey)}
      description={t(`demo.${prefix}.desc` as MessageKey)}
      badge={<Tag className="pc-demo-badge">{t("demo.badge")}</Tag>}
      extra={
        <div className="pc-demo-head-tools">
          <DemoReminders items={reminders(data.docs, data.today, data.start, data.site)} onPick={goTo} />
          {actions}
        </div>
      }
    >
      <div className="pc-demo">
        <PeriodSiteBar preset={data.preset} today={data.today} start={data.start} site={data.site} onPreset={setPreset} onSite={setSite} />
        {children}
        <p className="pc-demo-footer">{t("demo.footer")}</p>
      </div>
    </Page>
  );
}

/** A titled panel of the dashboard grid. */
export function DemoPanel({ title, span, extra, id, children }: { title: string; span: string; extra?: ReactNode; id?: string; children: ReactNode }) {
  return (
    <section className={`pc-panel pc-demo-panel ${span}`} aria-label={title} id={id}>
      <div className="pc-panel__heading"><h2>{title}</h2>{extra}</div>
      <div className="pc-panel__body">{children}</div>
    </section>
  );
}
