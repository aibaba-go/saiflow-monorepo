/** Calendar days for the dashboards: whole days since 1970-01-01, so comparisons and
 * differences are plain integer arithmetic. "Today" is the Bangkok date (UTC+7, no DST). */
const DAY_MS = 86_400_000;
const BANGKOK_OFFSET_MS = 7 * 3_600_000;

export function dayOf(year: number, month: number, date: number): number {
  return Math.round(Date.UTC(year, month - 1, date) / DAY_MS);
}

/** [year, month 1–12, date] */
export function ymdOf(day: number): [number, number, number] {
  const d = new Date(day * DAY_MS);
  return [d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate()];
}

export function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

export function isoOf(day: number): string {
  const [y, m, d] = ymdOf(day);
  return `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

export function bangkokToday(now: Date = new Date()): number {
  return Math.floor((now.getTime() + BANGKOK_OFFSET_MS) / DAY_MS);
}

/** The day number of an ISO date (YYYY-MM-DD). */
export function dayOfIso(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return dayOf(y!, m!, d!);
}
