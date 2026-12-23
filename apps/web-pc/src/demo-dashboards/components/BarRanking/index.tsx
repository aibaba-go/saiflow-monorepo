import { formatPct } from "../../format";

export interface BarRankingProps {
  title: string;
  rows: readonly (readonly [string, number])[];
  /** the share's base (the side's total) */
  total: number;
  format: (v: number) => string;
  selected?: string | null;
  onSelect?: (name: string) => void;
}

/** Ranked horizontal bars of counterparties; each row selects its name (FR-SYS-208). */
export function BarRanking({ title, rows, total, format, selected, onSelect }: BarRankingProps) {
  const max = rows[0]?.[1] ?? 1;
  return (
    <ol className="pc-demo-bars" aria-label={title}>
      {rows.map(([name, value], i) => (
        <li key={name}>
          <button
            type="button"
            className={`pc-demo-bars__row${selected === name ? " is-on" : ""}`}
            aria-pressed={selected === name}
            onClick={onSelect ? () => onSelect(name) : undefined}
            disabled={!onSelect}
          >
            <span className="pc-demo-bars__rank">{i + 1}</span>
            <span className="pc-demo-bars__name" title={name}>{name}</span>
            <span className="pc-demo-bars__track" aria-hidden="true"><i style={{ width: `${Math.max((value / max) * 100, 3)}%` }} /></span>
            <span className="pc-demo-bars__value num">{format(value)}<small>{formatPct(total ? value / total : 0)}</small></span>
          </button>
        </li>
      ))}
    </ol>
  );
}
