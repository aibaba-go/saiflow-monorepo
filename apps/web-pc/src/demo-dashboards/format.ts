/** Number and date formats of the demo dashboards (FR-SYS-202): baht, millions, percents,
 * and dates in the interface language. Gregorian years in every language (as the prototype). */
import type { Lang } from "../stores/language";
import { ymdOf } from "./dates";

const MINUS = "−";
const MONTHS: Record<Lang, readonly string[]> = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  th: ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."],
  zh: ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"],
};

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const twoPlaces = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** ฿12,480,000 (KPIs) */
export function formatBaht(v: number): string {
  return (v < 0 ? MINUS : "") + "฿" + whole.format(Math.abs(v));
}

/** 580,000.00 (tables; the column header says THB) */
export function formatAmount(v: number): string {
  return (v < 0 ? MINUS : "") + twoPlaces.format(Math.abs(v));
}

/** ฿12.48M / ฿12.48 ล้าน from one million on, otherwise whole baht */
export function formatMillions(v: number, lang: Lang): string {
  const m = Math.abs(v) / 1e6;
  if (m < 1) return formatBaht(v);
  return (v < 0 ? MINUS : "") + "฿" + m.toFixed(2) + (lang === "th" ? " ล้าน" : "M");
}

/** 26% from 10% on, 8.5% below; "–" when undefined */
export function formatPct(x: number): string {
  if (!Number.isFinite(x)) return "–";
  const p = Math.abs(x) * 100;
  return (p >= 10 ? p.toFixed(0) : p.toFixed(1)) + "%";
}

export interface Delta {
  dir: "up" | "down" | "flat";
  text: string;
}

/** The change against the comparison value; null when there is nothing to compare with. */
export function delta(current: number, previous: number): Delta | null {
  if (!previous) return null;
  const x = (current - previous) / previous;
  if (Math.abs(x) < 0.0005) return { dir: "flat", text: formatPct(0) };
  return x > 0 ? { dir: "up", text: "+" + formatPct(x) } : { dir: "down", text: MINUS + formatPct(x) };
}

export function monthShort(month: number, lang: Lang): string {
  return MONTHS[lang][month - 1]!;
}

export function formatMonth(year: number, month: number, lang: Lang): string {
  return lang === "zh" ? `${year}年${month}月` : `${monthShort(month, lang)} ${year}`;
}

export function formatDay(day: number, lang: Lang): string {
  const [y, m, d] = ymdOf(day);
  if (lang === "zh") return `${y}年${m}月${d}日`;
  if (lang === "th") return `${d} ${monthShort(m, "th")} ${y}`;
  return `${monthShort(m, "en")} ${d}, ${y}`;
}
