/** The period choices of the dashboards (FR-REPORT-037). The backend works out what a period
 * is compared with; `compare` tells it what was meant. */
import { dayOf, daysInMonth, isoOf, ymdOf } from "./dates";

export type PeriodPreset =
  | { kind: "month"; year: number; month: number }
  | { kind: "last3" }
  | { kind: "ytd" }
  | { kind: "custom"; from: string; to: string };

export interface Period {
  from: string;
  to: string;
  compare: "month" | "mtd" | "ytd" | "custom";
}

/** year/month shifted by `delta` months */
function addMonths(year: number, month: number, delta: number): [number, number] {
  const n = year * 12 + (month - 1) + delta;
  return [Math.floor(n / 12), (n % 12) + 1];
}

/** `today` is a day number (dates.ts) */
export function resolvePeriod(preset: PeriodPreset, today: number): Period {
  const [y, m] = ymdOf(today);
  switch (preset.kind) {
    case "month": {
      const from = isoOf(dayOf(preset.year, preset.month, 1));
      const end = dayOf(preset.year, preset.month, daysInMonth(preset.year, preset.month));
      return today < end ? { from, to: isoOf(today), compare: "mtd" } : { from, to: isoOf(end), compare: "month" };
    }
    case "last3": {
      const [sy, sm] = addMonths(y, m, -2);
      return { from: isoOf(dayOf(sy, sm, 1)), to: isoOf(today), compare: "custom" };
    }
    case "ytd":
      return { from: isoOf(dayOf(y, 1, 1)), to: isoOf(today), compare: "ytd" };
    case "custom":
      return { from: preset.from, to: preset.to, compare: "custom" };
  }
}

/** This month, the three months before it, the last three months and the year to date. */
export function presetsFor(today: number): PeriodPreset[] {
  const [y, m] = ymdOf(today);
  const months: PeriodPreset[] = [0, -1, -2, -3].map((delta) => {
    const [year, month] = addMonths(y, m, delta);
    return { kind: "month", year, month };
  });
  return [...months, { kind: "last3" }, { kind: "ytd" }];
}

/** The dashboards open on the last whole month. */
export function defaultPreset(today: number): PeriodPreset {
  return presetsFor(today)[1]!;
}
