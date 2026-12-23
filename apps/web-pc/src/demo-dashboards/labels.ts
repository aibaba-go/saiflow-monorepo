/** The translated names of the demo's codes (FR-SYS-202). */
import type { MessageKey, T } from "../i18n";
import type { AgingFilter, DemoCat, DemoProd, DemoSite, DemoStatus, DemoType, PayState, PoStatus } from "./types";

export const DEMO_TYPES: readonly DemoType[] = ["INV", "DN", "PO", "SO", "GRN", "RCPT", "CN", "QT", "OTH"];
export const DEMO_CATS: readonly DemoCat[] = ["EXP", "SAL", "OTH"];
export const DEMO_PRODS: readonly DemoProd[] = ["RAW", "SPARE", "CONSUM", "SERVICE", "FG", "OTHERP"];
export const DEMO_STATUSES: readonly DemoStatus[] = ["COMPLETED", "PROCESSING", "REVIEW"];
export const PO_STATUSES: readonly PoStatus[] = ["COMPLETED", "PARTIAL", "OVERDUE", "OPEN"];
export const PAY_STATES: readonly PayState[] = ["PAID", "UNPAID", "LATE"];
export const AGING_FILTERS: readonly AgingFilter[] = ["A0", "A1", "A2", "A3", "GT60"];
export const SITE_FILTERS: readonly (DemoSite | "ALL")[] = ["ALL", "HQ", "RYG", "CBI"];

const key = (k: string) => k as MessageKey;

export const typeName = (t: T, v: DemoType) => t(key(`demo.type.${v}`));
export const catName = (t: T, v: DemoCat) => t(key(`demo.cat.${v}`));
export const prodName = (t: T, v: DemoProd) => t(key(`demo.prod.${v}`));
export const statusName = (t: T, v: DemoStatus) => t(key(`demo.wf.${v}`));
export const poName = (t: T, v: PoStatus) => t(key(`demo.poState.${v}`));
export const payName = (t: T, v: PayState) => t(key(`demo.pay.${v}`));
export const agingName = (t: T, v: AgingFilter) => t(key(`demo.aging.${v}`));
export const siteName = (t: T, v: DemoSite | "ALL") => t(key(`demo.site.${v}`));
