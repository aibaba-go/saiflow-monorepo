/** Dashboard calls (FR-REPORT-033..039), typed from the generated client. Every query is keyed
 * by the current organization, so a switch never shows the other one's figures. */
import type { components } from "@saiflow/api-client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, call } from "../services/api";
import type { Lang } from "../stores/language";
import type { Period } from "./period";
import type { Drill, View } from "./store";

type Schemas = components["schemas"];
export type Overview = Schemas["OverviewOut"];
export type Expense = Schemas["ExpenseOut"];
export type Sales = Schemas["SalesOut"];
export type Side = Expense | Sales;
export type Figure = Schemas["FigureOut"];
export type Compared = Schemas["ComparedOut"];
export type Trend = Schemas["TrendOut"];
export type Rank = Schemas["RankOut"];
export type Owed = Schemas["OwedOut"];
export type Bucket = Schemas["AgingOut"]["bucket"];
export type Row = Schemas["RowOut"];
export type Rows = Schemas["RowsOut"];
export type Latest = Schemas["LatestOut"];

export const PAGE_SIZE = 10;

export const dashboardKeys = {
  all: (tenant: number) => ["dashboards", tenant] as const,
  page: (tenant: number, view: View, p: Period) => ["dashboards", tenant, view, p] as const,
  rows: (tenant: number, view: View, query: object) => ["dashboards", tenant, view, "documents", query] as const,
};

const pageOptions = { placeholderData: keepPreviousData } as const;

export function useOverview(tenant: number, p: Period) {
  return useQuery({
    queryKey: dashboardKeys.page(tenant, "overview", p),
    queryFn: () => call(api.GET("/api/v1/business-dashboards/overview", { params: { query: p } })),
    ...pageOptions,
  });
}

export function useExpense(tenant: number, p: Period) {
  return useQuery({
    queryKey: dashboardKeys.page(tenant, "expense", p),
    queryFn: () => call(api.GET("/api/v1/business-dashboards/expense", { params: { query: p } })),
    ...pageOptions,
  });
}

export function useSales(tenant: number, p: Period) {
  return useQuery({
    queryKey: dashboardKeys.page(tenant, "sales", p),
    queryFn: () => call(api.GET("/api/v1/business-dashboards/sales", { params: { query: p } })),
    ...pageOptions,
  });
}

/** The query parameters that list the documents of a figure. */
export function drillQuery(drill: Drill | undefined) {
  switch (drill?.kind) {
    case undefined: return {};
    case "counterparty": return { counterparty: drill.id };
    case "salesman": return { salesman: drill.name ?? "" };
    case "month": return { month: `${drill.year}-${String(drill.month).padStart(2, "0")}` };
    case "aging": return { aging: drill.bucket };
    case "overdue": return { overdue: true, counterparty: drill.id };
    case "dueSoon": return { due_soon: true };
    case "duplicates": return { duplicates: true };
  }
}

/** Figures of what is owed look at the cut-off date, not at the period. */
export const isOwed = (drill: Drill | undefined) =>
  drill?.kind === "aging" || drill?.kind === "overdue" || drill?.kind === "dueSoon";

export function useRows(tenant: number, view: View, p: Period, drill: Drill | undefined, page: number) {
  const query = { from: p.from, to: p.to, ...drillQuery(drill), page, page_size: PAGE_SIZE };
  return useQuery({
    queryKey: dashboardKeys.rows(tenant, view, query),
    queryFn: () => call(api.GET("/api/v1/business-dashboards/{view}/documents", { params: { path: { view }, query } })),
    ...pageOptions,
  });
}

/** All rows of the current list as .xlsx (FR-REPORT-039), saved from the browser. */
export async function downloadRows(view: View, p: Period, drill: Drill | undefined, language: Lang): Promise<void> {
  const query = { from: p.from, to: p.to, ...drillQuery(drill), language };
  const blob = (await call(
    api.GET("/api/v1/business-dashboards/{view}/export", { params: { path: { view }, query }, parseAs: "blob" }),
  )) as unknown as Blob;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `saiflow-${view}-${p.from}-${p.to}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
