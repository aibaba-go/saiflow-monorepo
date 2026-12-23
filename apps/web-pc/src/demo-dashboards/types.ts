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
