import { useId, useState } from "react";

import { useT } from "../../i18n";
import { useLanguage } from "../../stores/language";
import type { Trend } from "../api";
import { formatAxis, formatBaht, monthShort } from "../format";
import { TONE_VAR, type Tone } from "./tones";

const W = 640;
const H = 240;
const PAD = { left: 56, right: 14, top: 14, bottom: 30 };
const TICKS = 4;

/** Round axis limits that contain zero and every value. */
export function scale(values: readonly number[]): { min: number; max: number; ticks: number[] } {
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const rough = (high - low || 1) / TICKS;
  const p = Math.pow(10, Math.floor(Math.log10(rough)));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= rough * 0.999)!;
  const first = Math.floor(low / step + 1e-9);
  const last = Math.max(Math.ceil(high / step - 1e-9), first + 1);
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
  return { min: ticks[0]!, max: ticks[ticks.length - 1]!, ticks };
}

/** Runs of neighbouring months that have documents: a month without any is a gap, not 0. */
export function runs(values: readonly (number | null)[]): number[][] {
  const out: number[][] = [];
  values.forEach((v, i) => {
    if (v === null) return;
    const run = out[out.length - 1];
    if (run && run[run.length - 1] === i - 1) run.push(i);
    else out.push([i]);
  });
  return out;
}

/** January to December against the year before (FR-REPORT-034): hover or focus a month for its
 * amounts, click it for its documents. */
export function TrendChart({ title, trend, band, selected, onPick }: {
  title: string;
  trend: Trend;
  /** months of the chosen period, 0-based */
  band: readonly number[];
  selected: number | null;
  onPick?: (month: number) => void;
}) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const fillId = useId();
  const [hover, setHover] = useState<number | null>(null);
  const series: { name: string; text: readonly (string | null)[]; tone: Tone }[] = [
    { name: String(trend.year), text: trend.values, tone: "c1" },
    ...(trend.previous ? [{ name: String(trend.year - 1), text: trend.previous, tone: "muted" as Tone }] : []),
  ];
  const numbers = series.map((s) => s.text.map((v) => (v === null ? null : Number(v))));
  const empty = numbers.flat().every((v) => v === null);
  const { min, max, ticks } = scale(numbers.flat().filter((v): v is number => v !== null));
  const step = (W - PAD.left - PAD.right) / 11;
  const x = (i: number) => PAD.left + i * step;
  const y = (v: number) => PAD.top + ((H - PAD.top - PAD.bottom) * (max - v)) / (max - min);
  const at = (i: number) => numbers.map((n) => n[i]).filter((v): v is number => v !== null && v !== undefined);
  const tipTop = hover === null || !at(hover).length ? H / 2 : Math.min(...at(hover).map(y));
  if (empty) return <p className="pc-dash-empty">{t("dash.noDocumentsInYear", { year: trend.year })}</p>;
  return (
    <div className="pc-dash-chart" onMouseLeave={() => setHover(null)}>
      {series.length > 1 && (
        <ul className="pc-dash-key">
          {series.map((s) => <li key={s.name}><i style={{ background: TONE_VAR[s.tone] }} />{s.name}</li>)}
        </ul>
      )}
      <div className="pc-dash-chart__plot">
        <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label={title}>
          <defs>
            <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" style={{ stopColor: TONE_VAR.c1, stopOpacity: 0.18 }} />
              <stop offset="1" style={{ stopColor: TONE_VAR.c1, stopOpacity: 0.02 }} />
            </linearGradient>
          </defs>
          {band.map((i) => (
            <rect key={i} className="pc-dash-chart__band" x={x(i) - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} />
          ))}
          {ticks.map((v) => (
            <g key={v}>
              <line className={`pc-dash-chart__grid${v === 0 ? " is-zero" : ""}`} x1={PAD.left - 8} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
              <text className="pc-dash-chart__tick" x={PAD.left - 14} y={y(v) + 4} textAnchor="end">{formatAxis(v)}</text>
            </g>
          ))}
          {trend.values.map((_, i) => (
            <text key={i} className={`pc-dash-chart__tick${selected === i ? " is-on" : ""}`} x={x(i)} y={H - 8} textAnchor="middle">{monthShort(i + 1, lang)}</text>
          ))}
          {hover !== null && <line className="pc-dash-chart__cross" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={H - PAD.bottom} />}
          {[...series.keys()].reverse().map((k) => {
            const values = numbers[k]!;
            const tone = TONE_VAR[series[k]!.tone];
            return (
              <g key={k} data-series={series[k]!.name}>
                {runs(values).map((run) => {
                  const line = run.map((i, n) => `${n ? "L" : "M"}${x(i).toFixed(1)} ${y(values[i]!).toFixed(1)}`).join(" ");
                  return (
                    <g key={run[0]}>
                      {k === 0 && run.length > 1 && (
                        <path d={`${line} L${x(run[run.length - 1]!).toFixed(1)} ${y(0).toFixed(1)} L${x(run[0]!).toFixed(1)} ${y(0).toFixed(1)} Z`} style={{ fill: `url(#${fillId})` }} />
                      )}
                      <path d={line} className="pc-dash-chart__line" style={{ stroke: tone }} />
                    </g>
                  );
                })}
                {values.map((v, i) => v !== null && (
                  <circle key={i} data-point={i} cx={x(i)} cy={y(v)} r={k === 0 ? 4.5 : 3.5} className="pc-dash-chart__dot" style={{ fill: tone }} />
                ))}
              </g>
            );
          })}
          {trend.values.map((value, i) => {
            const pick = value === null ? undefined : onPick;
            const label = `${monthShort(i + 1, lang)} ${trend.year}: ${value === null ? "–" : formatBaht(value)}`;
            return (
              <rect
                key={i}
                className={`pc-dash-chart__hit${pick ? " is-clickable" : ""}`}
                x={x(i) - step / 2}
                y={PAD.top}
                width={step}
                height={H - PAD.top - PAD.bottom}
                role={pick ? "button" : "img"}
                tabIndex={pick ? 0 : undefined}
                aria-label={label}
                aria-pressed={pick ? selected === i : undefined}
                onMouseEnter={() => setHover(i)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
                onClick={() => pick?.(i)}
                onKeyDown={(e) => {
                  if (!pick || (e.key !== "Enter" && e.key !== " ")) return;
                  e.preventDefault();
                  pick(i);
                }}
              />
            );
          })}
        </svg>
        {hover !== null && (
          <div
            className={`pc-dash-chart__tip${hover < 2 ? " is-left" : hover > 9 ? " is-right" : ""}`}
            role="tooltip"
            style={{ left: `${(x(hover) / W) * 100}%`, top: `${(tipTop / H) * 100}%` }}
          >
            <strong>{monthShort(hover + 1, lang)}</strong>
            {series.map((s) => <span key={s.name}>{s.name}: {s.text[hover] ? formatBaht(s.text[hover]!) : "–"}</span>)}
          </div>
        )}
      </div>
    </div>
  );
}
