import { Icon, type IconName } from "../../../layout/icons";
import type { Delta } from "../../format";

export interface KpiCardProps {
  label: string;
  value: string;
  delta: Delta | null;
  /** "MoM" or "vs prev. period" */
  compare: string;
  icon: IconName;
  tone?: "blue" | "amber" | "cyan";
  highlight?: boolean;
}

/** A headline number with its change against the comparison period. */
export function KpiCard({ label, value, delta, compare, icon, tone = "blue", highlight = false }: KpiCardProps) {
  const arrow = delta?.dir === "up" ? "▲" : delta?.dir === "down" ? "▼" : "■";
  return (
    <section className={`pc-panel pc-demo-kpi pc-demo-kpi--${tone}${highlight ? " is-highlight" : ""}`} aria-label={label}>
      <span className="pc-demo-kpi__icon" aria-hidden="true"><Icon name={icon} /></span>
      <div className="pc-demo-kpi__text">
        <span className="pc-demo-kpi__label">{label}</span>
        <strong className="pc-demo-kpi__value num">{value}</strong>
        {delta
          ? <span className={`pc-demo-delta pc-demo-delta--${delta.dir}`}><span aria-hidden="true">{arrow}</span> {delta.text} <span className="pc-demo-delta__cmp">{compare}</span></span>
          : <span className="pc-demo-delta pc-demo-delta--flat">–</span>}
      </div>
    </section>
  );
}
