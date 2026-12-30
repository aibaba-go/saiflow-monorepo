/** Number and date formats of the dashboards (FR-REPORT-029, 037). The API sends amounts and
 * percentages as decimal strings; they are only regrouped here, never computed with, so no
 * digit changes. Gregorian years in every language. */
import type { Lang } from "../stores/language";
import { dayOfIso, ymdOf } from "./dates";

const MINUS = "−";
const MONTHS: Record<Lang, readonly string[]> = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  th: ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."],
  zh: ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"],
};

/** "-1234567.80" → "−1,234,567.80" */
export function formatAmount(value: string): string {
  const negative = value.startsWith("-");
  const [whole = "0", fraction] = (negative ? value.slice(1) : value).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return (negative ? MINUS : "") + grouped + (fraction === undefined ? "" : `.${fraction}`);
}

/** ฿1,234.50 / −฿1,234.50 */
export function formatBaht(value: string): string {
  return value.startsWith("-") ? `${MINUS}฿${formatAmount(value.slice(1))}` : `฿${formatAmount(value)}`;
}

/** Axis ticks only: 1.5M, 300K, 0 */
export function formatAxis(v: number): string {
  const abs = Math.abs(v);
  const short = (x: number) => String(Number(x.toFixed(2)));
  const text = abs >= 1e6 ? `${short(abs / 1e6)}M` : abs >= 1e3 ? `${short(abs / 1e3)}K` : short(abs);
  return (v < 0 ? MINUS : "") + text;
}

/** "10.0" → "+10.0%", "-3.5" → "−3.5%" */
export function formatChange(pct: string): string {
  return (pct.startsWith("-") ? MINUS + pct.slice(1) : Number(pct) === 0 ? pct : `+${pct}`) + "%";
}

export function monthShort(month: number, lang: Lang): string {
  return MONTHS[lang][month - 1]!;
}

export function formatMonth(year: number, month: number, lang: Lang): string {
  return lang === "zh" ? `${year}年${month}月` : `${monthShort(month, lang)} ${year}`;
}

/** An ISO date in the interface language. */
export function formatDate(iso: string, lang: Lang): string {
  const [y, m, d] = ymdOf(dayOfIso(iso));
  if (lang === "zh") return `${y}年${m}月${d}日`;
  if (lang === "th") return `${d} ${monthShort(m, "th")} ${y}`;
  return `${monthShort(m, "en")} ${d}, ${y}`;
}

export function formatRange(from: string, to: string, lang: Lang): string {
  return from === to ? formatDate(from, lang) : `${formatDate(from, lang)} – ${formatDate(to, lang)}`;
}
