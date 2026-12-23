import type { PeriodPreset } from "./period";

/** The mock documents behind the demo dashboards (FR-SYS-202). Not API models: the demo
 * never reads tenant data. */
export type DemoCat = "EXP" | "SAL" | "OTH";
export type DemoType = "INV" | "DN" | "PO" | "SO" | "GRN" | "RCPT" | "CN" | "QT" | "OTH";
export type DemoProd = "RAW" | "SPARE" | "CONSUM" | "SERVICE" | "FG" | "OTHERP";
export type DemoSite = "HQ" | "RYG" | "CBI";
export type DemoStatus = "COMPLETED" | "PROCESSING" | "REVIEW";
export type PoStatus = "COMPLETED" | "PARTIAL" | "OVERDUE" | "OPEN";

export interface DemoDoc {
  id: number;
  /** e.g. INV-2611-00877: type prefix, yymm, running number per type and month */
  no: string;
  type: DemoType;
  cat: DemoCat;
  party: string;
  taxId: string;
  /** expense type or product category; none for Others */
  prod?: DemoProd;
  /** calendar day (see dates.ts) */
  day: number;
  /** THB, two decimals, VAT included; a credit note's amount is subtracted in totals */
  amount: number;
  site: DemoSite;
  status: DemoStatus;
  exported: boolean;
  /** expense purchase orders only */
  poStatus?: PoStatus;
  /** invoices and orders: day + 30 */
  due?: number;
  /** sales invoices only: the day it is paid; Infinity = never */
  paidDay?: number;
}

/** Receivable age buckets (days after the invoice date); GT60 = A2 + A3. */
export type AgingKey = "A0" | "A1" | "A2" | "A3";
export type AgingFilter = AgingKey | "GT60";
export type PayState = "PAID" | "UNPAID" | "LATE";

/** The transaction table filters of the Expense / Sales dashboards (FR-SYS-208). */
export interface DemoFilters {
  party?: string;
  prod?: DemoProd;
  po?: PoStatus;
  aging?: AgingFilter;
}

export type DemoView = "overview" | "expense" | "sales";
export type DemoTab = DemoType | "ALL";

/** Where an insight, reminder or ranking click leads. */
export interface DemoTarget {
  view: DemoView;
  tab?: DemoTab;
  filters?: DemoFilters;
  /** a period to switch to first (reminders count as of today) */
  period?: PeriodPreset;
  /** overview only: highlight the "Exported to Excel" tile */
  highlight?: "exported";
}

export interface DemoLineItem {
  description: string;
  qty: number;
  unitPrice: number;
  total: number;
}

export interface DemoLineItems {
  items: DemoLineItem[];
  subtotal: number;
  vat: number;
}
