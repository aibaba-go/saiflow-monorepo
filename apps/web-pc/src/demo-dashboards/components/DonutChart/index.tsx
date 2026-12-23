import { formatPct } from "../../format";
import { TONE_VAR, type Tone } from "../tones";

export interface DonutSegment<K extends string = string> {
  key: K;
  label: string;
  value: number;
  tone: Tone;
}

export interface DonutChartProps<K extends string> {
  title: string;
  segments: readonly DonutSegment<K>[];
  center: string;
  centerSub: string;
  selected?: K | null;
  /** a click on a segment or its legend row (FR-SYS-208); omit for a static chart */
  onSelect?: (key: K) => void;
}

const R = 58;
const C = 2 * Math.PI * R;

/** A donut of shares with a legend; segments and legend rows select the same key. */
export function DonutChart<K extends string>({ title, segments, center, centerSub, selected, onSelect }: DonutChartProps<K>) {
  const total = segments.reduce((s, x) => s + Math.max(x.value, 0), 0);
  const lengths = segments.map((s) => (total ? (Math.max(s.value, 0) / total) * C : 0));
  const offsets = lengths.map((_, i) => lengths.slice(0, i).reduce((a, b) => a + b, 0));
  return (
    <div className="pc-demo-donut">
      <svg viewBox="0 0 160 160" role="img" aria-label={title}>
        {segments.map((s, i) => (
            <circle
              key={s.key}
              data-key={s.key}
              className={`pc-demo-donut__seg${selected && selected !== s.key ? " is-dim" : ""}${onSelect ? " is-clickable" : ""}`}
              cx={80}
              cy={80}
              r={R}
              style={{ stroke: TONE_VAR[s.tone], strokeWidth: selected === s.key ? 28 : 24 }}
              strokeDasharray={`${Math.max(lengths[i]! - 1.5, 0.01)} ${C}`}
              strokeDashoffset={-offsets[i]!}
              transform="rotate(-90 80 80)"
              onClick={onSelect ? () => onSelect(s.key) : undefined}
            >
              <title>{s.label}</title>
            </circle>
        ))}
        <text className="pc-demo-donut__center" x={80} y={78} textAnchor="middle">{center}</text>
        <text className="pc-demo-donut__sub" x={80} y={98} textAnchor="middle">{centerSub}</text>
      </svg>
      <ul className="pc-demo-legend">
        {segments.map((s) => {
          const share = <b className="num">{formatPct(total ? Math.max(s.value, 0) / total : 0)}</b>;
          const body = <><i style={{ background: TONE_VAR[s.tone] }} /><span>{s.label}</span>{share}</>;
          return (
            <li key={s.key}>
              {onSelect
                ? <button type="button" className={`pc-demo-legend__row${selected === s.key ? " is-on" : ""}`} aria-pressed={selected === s.key} onClick={() => onSelect(s.key)}>{body}</button>
                : <span className="pc-demo-legend__row">{body}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
