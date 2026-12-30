/** What the three dashboards share (FR-REPORT-037, 038): the period, and for each page the
 * figure whose documents are listed. Kept in memory: a reload opens the default period. */
import { create } from "zustand";

import type { Bucket } from "./api";
import type { PeriodPreset } from "./period";

export type View = "overview" | "expense" | "sales";

/** The figure a person clicked. The list shows exactly the documents behind it, so its total
 * is the figure; a new click therefore replaces the old one instead of narrowing it. */
export type Drill =
  | { kind: "counterparty"; id: string; name: string }
  | { kind: "salesman"; name: string | null }
  | { kind: "month"; year: number; month: number }
  | { kind: "aging"; bucket: Bucket }
  | { kind: "overdue"; id: string; name: string }
  | { kind: "dueSoon" }
  | { kind: "duplicates" };

interface DashboardState {
  /** null = the default period (the last whole month) */
  preset: PeriodPreset | null;
  /** the organization the figures belong to: another one starts without them */
  tenant: number | null;
  drill: Partial<Record<View, Drill>>;
  setPreset(preset: PeriodPreset): void;
  /** show the documents of a figure; the same figure again shows all documents */
  toggleDrill(tenant: number, view: View, drill: Drill): void;
  /** from another page: always shows them */
  setDrill(tenant: number, view: View, drill: Drill | null): void;
  reset(): void;
}

export const sameDrill = (a: Drill | undefined, b: Drill) => JSON.stringify(a) === JSON.stringify(b);

const next = (s: DashboardState, tenant: number, view: View, drill: Drill | null) => ({
  tenant,
  drill: { ...(s.tenant === tenant ? s.drill : {}), [view]: drill ?? undefined },
});

export const useDashboards = create<DashboardState>()((set) => ({
  preset: null,
  tenant: null,
  drill: {},
  setPreset: (preset) => set({ preset, drill: {} }),
  toggleDrill: (tenant, view, drill) =>
    set((s) => next(s, tenant, view, s.tenant === tenant && sameDrill(s.drill[view], drill) ? null : drill)),
  setDrill: (tenant, view, drill) => set((s) => next(s, tenant, view, drill)),
  reset: () => set({ preset: null, tenant: null, drill: {} }),
}));

export function useDrill(tenant: number, view: View): Drill | undefined {
  return useDashboards((s) => (s.tenant === tenant ? s.drill[view] : undefined));
}
