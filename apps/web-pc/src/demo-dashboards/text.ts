/** Sentences of insights, recommendations and filter chips in the interface language. */
import type { MessageKey, T } from "../i18n";
import type { Lang } from "../stores/language";
import { formatMillions, formatPct } from "./format";
import type { Insight, InsightVars, Recommendation } from "./insights";
import { agingName, poName, prodName } from "./labels";
import type { DemoFilters } from "./types";

function vars(t: T, v: InsightVars, lang: Lang, compare: string) {
  return {
    pct: formatPct(v.pct ?? 0),
    amount: formatMillions(v.amount ?? 0, lang),
    n: (v.n ?? 0).toLocaleString("en-US"),
    prod: v.prod ? prodName(t, v.prod) : "",
    party: v.party ?? "",
    cmp: compare,
  };
}

export function insightText(t: T, x: Insight, lang: Lang, compare: string): string {
  const key = x.id === "salesChange" || x.id === "spendChange" ? `demo.ins.${x.id}.${x.vars.up ? "up" : "down"}` : `demo.ins.${x.id}`;
  return t(key as MessageKey, vars(t, x.vars, lang, compare));
}

export function recommendationText(t: T, r: Recommendation, lang: Lang): { text: string; sub?: string } {
  const v = vars(t, r.vars, lang, "");
  if (r.id === "s4") return { text: t(`demo.rec.s4.${r.vars.up ? "up" : "down"}`, v) };
  const text = t(`demo.rec.${r.id}` as MessageKey, v);
  if (r.id === "e1") return { text, sub: t("demo.rec.e1.sub", v) };
  if (r.id === "e3") return { text, sub: t("demo.rec.e3.sub") };
  return { text };
}

/** A filter chip's text, e.g. "Outstanding: > 60 days". */
export function filterLabel(t: T, key: keyof DemoFilters, filters: DemoFilters): string {
  switch (key) {
    case "party": return filters.party ?? "";
    case "prod": return filters.prod ? prodName(t, filters.prod) : "";
    case "po": return filters.po ? `${t("demo.po.title")}: ${poName(t, filters.po)}` : "";
    case "aging": return filters.aging ? `${t("demo.ar.outstanding")}: ${agingName(t, filters.aging)}` : "";
  }
}

export const FILTER_KEYS: readonly (keyof DemoFilters)[] = ["prod", "party", "po", "aging"];
