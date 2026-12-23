/** Shared state of the demo dashboards (FR-SYS-206–208): the period and site of all three
 * pages, each page's tab / filters / rows shown, and the overview's tabs. Kept in memory, so
 * a reload opens the default period again; only the recommendation ticks are stored in this
 * browser (AC-FR-SYS-206-02). */
import { create } from "zustand";

import type { SiteFilter } from "./aggregate";
import type { PeriodPreset } from "./period";
import type { DemoCat, DemoFilters, DemoTab, DemoTarget } from "./types";

export const PAGE_SIZE = 8;
export const MORE_ROWS = 10;
export const RECS_KEY = "saiflow.demoDashboards.recs";

export type CatView = "expense" | "sales";
export type FilterKey = keyof DemoFilters;

export interface CatState {
  tab: DemoTab;
  filters: DemoFilters;
  limit: number;
}

export interface OverviewState {
  businessTab: "ALL" | DemoCat;
  topTab: "CUS" | "SUP";
  highlight: "exported" | null;
}

interface DemoDashboardState {
  /** null = the default period (the last whole month) */
  preset: PeriodPreset | null;
  site: SiteFilter;
  expense: CatState;
  sales: CatState;
  overview: OverviewState;
  recs: Record<string, true>;
  /** documents exported during this visit (FR-SYS-210) */
  exportedIds: ReadonlySet<number>;
  setPreset(preset: PeriodPreset): void;
  setSite(site: SiteFilter): void;
  setTab(view: CatView, tab: DemoTab): void;
  toggleFilter<K extends FilterKey>(view: CatView, key: K, value: NonNullable<DemoFilters[K]>): void;
  removeFilter(view: CatView, key: FilterKey): void;
  clearFilters(view: CatView): void;
  showMore(view: CatView): void;
  setOverviewTab<K extends "businessTab" | "topTab">(key: K, value: OverviewState[K]): void;
  applyTarget(target: DemoTarget): void;
  toggleRec(id: string): void;
  markExported(ids: readonly number[]): void;
  /** back to the state of a fresh page load */
  reset(): void;
}

const freshCat = (): CatState => ({ tab: "ALL", filters: {}, limit: PAGE_SIZE });
const freshOverview = (): OverviewState => ({ businessTab: "ALL", topTab: "CUS", highlight: null });

function readRecs(): Record<string, true> {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(RECS_KEY) ?? "{}");
    if (!value || typeof value !== "object") return {};
    return Object.fromEntries(Object.entries(value).filter(([, v]) => v === true)) as Record<string, true>;
  } catch {
    return {};
  }
}

function writeRecs(recs: Record<string, true>) {
  try {
    localStorage.setItem(RECS_KEY, JSON.stringify(recs));
  } catch {
    /* storage may be blocked: the ticks then last for this visit */
  }
}

const initial = () => ({
  preset: null,
  site: "ALL" as SiteFilter,
  expense: freshCat(),
  sales: freshCat(),
  overview: freshOverview(),
  recs: readRecs(),
  exportedIds: new Set<number>() as ReadonlySet<number>,
});

export const useDemoDashboard = create<DemoDashboardState>()((set) => ({
  ...initial(),
  setPreset: (preset) => set((s) => ({ preset, expense: { ...s.expense, limit: PAGE_SIZE }, sales: { ...s.sales, limit: PAGE_SIZE } })),
  setSite: (site) => set((s) => ({ site, expense: { ...s.expense, limit: PAGE_SIZE }, sales: { ...s.sales, limit: PAGE_SIZE } })),
  setTab: (view, tab) => set((s) => ({ [view]: { ...s[view], tab, limit: PAGE_SIZE } })),
  toggleFilter: (view, key, value) =>
    set((s) => {
      const current = s[view];
      const filters = { ...current.filters };
      if (filters[key] === value) delete filters[key];
      else filters[key] = value;
      // a PO status lives on the PO tab, an age on the invoice tab
      const tab = key === "po" && filters.po ? "PO" : key === "aging" && filters.aging ? "INV" : current.tab;
      return { [view]: { tab, filters, limit: PAGE_SIZE } };
    }),
  removeFilter: (view, key) =>
    set((s) => {
      const filters = { ...s[view].filters };
      delete filters[key];
      return { [view]: { ...s[view], filters, limit: PAGE_SIZE } };
    }),
  clearFilters: (view) => set({ [view]: freshCat() }),
  showMore: (view) => set((s) => ({ [view]: { ...s[view], limit: s[view].limit + MORE_ROWS } })),
  setOverviewTab: (key, value) => set((s) => ({ overview: { ...s.overview, [key]: value, highlight: null } })),
  applyTarget: (target) =>
    set((s) => {
      const period = target.period ? { preset: target.period } : {};
      if (target.view === "overview") {
        return { ...period, overview: { ...s.overview, businessTab: "ALL", highlight: target.highlight ?? null } };
      }
      return { ...period, [target.view]: { tab: target.tab ?? "ALL", filters: { ...target.filters }, limit: PAGE_SIZE } };
    }),
  toggleRec: (id) =>
    set((s) => {
      const recs = { ...s.recs };
      if (recs[id]) delete recs[id];
      else recs[id] = true;
      writeRecs(recs);
      return { recs };
    }),
  markExported: (ids) => set((s) => ({ exportedIds: new Set([...s.exportedIds, ...ids]) })),
  reset: () => set(initial()),
}));
