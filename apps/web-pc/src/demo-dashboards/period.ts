/** The period and its comparison period (FR-SYS-207). */
import { daysInMonth, dayOf, ymdOf } from "./dates";

export type PeriodPreset =
  | { kind: "month"; year: number; month: number }
  | { kind: "last3" }
  | { kind: "ytd" }
  | { kind: "custom"; from: number; to: number };

export interface Period {
  from: number;
  to: number;
  prevFrom: number;
  prevTo: number;
  /** a calendar month: the change is labelled month over month */
  isMonth: boolean;
}

/** year/month shifted by `delta` months */
function addMonths(year: number, month: number, delta: number): [number, number] {
  const n = year * 12 + (month - 1) + delta;
  return [Math.floor(n / 12), (n % 12) + 1];
}

/** The same calendar date one year earlier (29 Feb → 28 Feb). */
function yearBefore(day: number): number {
  const [y, m, d] = ymdOf(day);
  return dayOf(y - 1, m, Math.min(d, daysInMonth(y - 1, m)));
}

export function resolvePeriod(preset: PeriodPreset, today: number, start: number): Period {
  const clamp = (d: number) => Math.min(Math.max(d, start), today);
  if (preset.kind === "month") {
    const from = dayOf(preset.year, preset.month, 1);
    const end = dayOf(preset.year, preset.month, daysInMonth(preset.year, preset.month));
    const to = Math.min(end, today);
    const [py, pm] = addMonths(preset.year, preset.month, -1);
    const prevFrom = dayOf(py, pm, 1);
    const prevEnd = dayOf(py, pm, daysInMonth(py, pm));
    // a whole month compares with the whole previous month; the current month with as
    // many days of the previous one
    const prevTo = to === end ? prevEnd : Math.min(prevEnd, prevFrom + (to - from));
    return { from, to, prevFrom, prevTo, isMonth: true };
  }
  if (preset.kind === "ytd") {
    const [y] = ymdOf(today);
    return { from: dayOf(y, 1, 1), to: today, prevFrom: dayOf(y - 1, 1, 1), prevTo: yearBefore(today), isMonth: false };
  }
  let from: number;
  let to: number;
  if (preset.kind === "last3") {
    const [y, m] = ymdOf(today);
    const [sy, sm] = addMonths(y, m, -2);
    from = dayOf(sy, sm, 1);
    to = today;
  } else {
    from = clamp(Math.min(preset.from, preset.to));
    to = clamp(Math.max(preset.from, preset.to));
  }
  const length = to - from + 1;
  return { from, to, prevFrom: from - length, prevTo: from - 1, isMonth: false };
}

/** The choices of the period menu: this month, the three months before, last 3 months, YTD. */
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
  const [y, m] = ymdOf(today);
  const [year, month] = addMonths(y, m, -1);
  return { kind: "month", year, month };
}
