/** What every demo dashboard reads: today's mock documents (with this visit's exports), the
 * period, its comparison label and the site (FR-SYS-202, FR-SYS-207). */
import { useMemo } from "react";

import { useT } from "../i18n";
import { bangkokToday } from "./dates";
import { dataStart, generateDemoDocs } from "./mockData";
import { defaultPreset, resolvePeriod } from "./period";
import { useDemoDashboard } from "./store";

export function useDemoData() {
  const t = useT();
  // one calendar day per page visit, so the numbers do not move under the reader
  const today = useMemo(() => bangkokToday(), []);
  const start = dataStart(today);
  const exportedIds = useDemoDashboard((s) => s.exportedIds);
  const docs = useMemo(() => {
    const base = generateDemoDocs(today);
    if (!exportedIds.size) return base;
    return base.map((d) => (!d.exported && exportedIds.has(d.id) ? { ...d, exported: true } : d));
  }, [today, exportedIds]);
  const stored = useDemoDashboard((s) => s.preset);
  const preset = stored ?? defaultPreset(today);
  const period = resolvePeriod(preset, today, start);
  const site = useDemoDashboard((s) => s.site);
  const compare = period.isMonth ? t("demo.cmp.mom") : t("demo.cmp.prev");
  return { today, start, docs, preset, period, site, compare };
}

export type DemoData = ReturnType<typeof useDemoData>;
