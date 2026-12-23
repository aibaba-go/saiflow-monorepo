import { useState } from "react";

import { TONE_VAR, type Tone } from "../tones";

export interface LineSeries {
  name: string;
  values: readonly (number | null)[];
  tone: Tone;
}

export interface LineChartProps {
  title: string;
  labels: readonly string[];
  /** the first series is the current one: filled area, emphasized last point */
  series: readonly LineSeries[];
  format: (v: number) => string;
  axisFormat: (v: number) => string;
  /** indexes to shade (the selected period's months) */
  band?: readonly number[];
  /** a click on a point that has a current value (FR-SYS-208) */
  onPick?: (index: number) => void;
}

const W = 600;
const H = 230;
const PAD = { left: 44, right: 14, top: 14, bottom: 30 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const k of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (k * p >= v) return k * p;
  return 10 * p;
}

/** A small SVG line chart: grid, area under the current series, hover / focus tooltip with
 * every series' value, and optionally clickable points. */
export function LineChart({ title, labels, series, format, axisFormat, band = [], onPick }: LineChartProps) {
  const [hover, setHover] = useState<number | null>(null);
  const n = labels.length;
  const values = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const max = niceMax(Math.max(0, ...values) * 1.08);
  const step = (W - PAD.left - PAD.right) / Math.max(n - 1, 1);
  const x = (i: number) => (n === 1 ? (W + PAD.left - PAD.right) / 2 : PAD.left + i * step);
  const y = (v: number) => PAD.top + (H - PAD.top - PAD.bottom) * (1 - v / max);
  const every = n > 14 ? Math.ceil(n / 8) : 1;
  const current = series[0];
  const fillId = `pc-demo-fill-${title.replace(/\W+/g, "-")}`;
  const tipTop = hover === null ? 0 : Math.min(...series.map((s) => s.values[hover]).filter((v): v is number => v !== null).map(y), H - PAD.bottom);
  return (
    <div className="pc-demo-chart" onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        <defs>
          <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" style={{ stopColor: TONE_VAR[current?.tone ?? "c1"], stopOpacity: 0.22 }} />
            <stop offset="1" style={{ stopColor: TONE_VAR[current?.tone ?? "c1"], stopOpacity: 0 }} />
          </linearGradient>
        </defs>
        {band.map((i) => (
          <rect key={`b${i}`} className="pc-demo-chart__band" x={x(i) - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} />
        ))}
        {[0, 1, 2, 3, 4].map((k) => {
          const v = (max * k) / 4;
          return (
            <g key={k}>
              <line className="pc-demo-chart__grid" x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
              <text className="pc-demo-chart__tick" x={PAD.left - 8} y={y(v) + 4} textAnchor="end">{axisFormat(v)}</text>
            </g>
          );
        })}
        {labels.map((l, i) => (i % every === 0 || i === n - 1) && (
          <text key={`l${i}`} className="pc-demo-chart__tick" x={x(i)} y={H - 8} textAnchor="middle">{l}</text>
        ))}
        {[...series].reverse().map((s, ri) => {
          const isCurrent = ri === series.length - 1;
          const pts = s.values.map((v, i) => (v === null ? null : ([x(i), y(v)] as const)));
          const line = pts.filter((p): p is readonly [number, number] => p !== null);
          if (!line.length) return null;
          const d = line.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");
          const last = line[line.length - 1]!;
          return (
            <g key={s.name} data-series={s.name}>
              {isCurrent && <path d={`${d} L${last[0].toFixed(1)} ${y(0)} L${line[0]![0].toFixed(1)} ${y(0)} Z`} style={{ fill: `url(#${fillId})` }} />}
              <path d={d} className="pc-demo-chart__line" style={{ stroke: TONE_VAR[s.tone], strokeWidth: isCurrent ? 2.6 : 2 }} />
              {pts.map((p, i) => p && (
                <circle key={i} cx={p[0]} cy={p[1]} r={isCurrent && p === last ? 5 : 3.2} className="pc-demo-chart__dot" style={{ stroke: TONE_VAR[s.tone] }} />
              ))}
            </g>
          );
        })}
        {labels.map((l, i) => {
          const clickable = !!onPick && current?.values[i] !== null && current?.values[i] !== undefined;
          return (
            <rect
              key={`h${i}`}
              data-index={i}
              className={`pc-demo-chart__hit${clickable ? " is-clickable" : ""}`}
              x={x(i) - step / 2}
              y={PAD.top}
              width={step}
              height={H - PAD.top - PAD.bottom}
              role={clickable ? "button" : undefined}
              tabIndex={clickable ? 0 : undefined}
              aria-label={clickable ? l : undefined}
              onMouseEnter={() => setHover(i)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
              onClick={clickable ? () => onPick!(i) : undefined}
              onKeyDown={clickable ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick!(i); } } : undefined}
            />
          );
        })}
      </svg>
      {hover !== null && (
        <div className="pc-demo-chart__tip" role="tooltip" style={{ left: `${(x(hover) / W) * 100}%`, top: `${(tipTop / H) * 100}%` }}>
          <strong>{labels[hover]}</strong>
          {series.map((s) => (
            <span key={s.name} data-tip-series={s.name}>
              {s.name}: {s.values[hover] === null || s.values[hover] === undefined ? "–" : format(s.values[hover]!)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
