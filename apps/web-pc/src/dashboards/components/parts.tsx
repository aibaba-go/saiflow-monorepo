/** Small pieces of the dashboards: panels, headline figures and bars. */
import type { ReactNode } from "react";

import { useT, type MessageKey, type T } from "../../i18n";
import { Icon, type IconName } from "../../layout/icons";
import { useLanguage, type Lang } from "../../stores/language";
import type { Bucket, Compared, Figure, Owed, Rank } from "../api";
import { formatBaht, formatChange, formatRange } from "../format";

/** A titled panel of the dashboard grid. */
export function Panel({ title, span, extra, note, children }: {
  title: string;
  span: 4 | 5 | 6 | 7 | 8 | 12;
  extra?: ReactNode;
  /** a small explanation under the content */
  note?: string;
  children: ReactNode;
}) {
  return (
    <section className={`pc-panel pc-dash-panel pc-dash-span-${span}`} aria-label={title}>
      <div className="pc-panel__heading"><h2>{title}</h2>{extra}</div>
      <div className="pc-panel__body">
        {children}
        {note && <p className="pc-dash-note">{note}</p>}
      </div>
    </section>
  );
}

export function Empty({ text }: { text: string }) {
  return <p className="pc-dash-empty">{text}</p>;
}

function Change({ c, label, growthIsGood, t, lang }: { c: Compared; label: string; growthIsGood: boolean; t: T; lang: Lang }) {
  const range = formatRange(c.from, c.to, lang);
  if (c.change_pct === null) {
    return <span className="pc-dash-delta" title={range}>{label}: {t("dash.noComparison")}</span>;
  }
  const x = Number(c.change_pct);
  const dir = x > 0 ? "up" : x < 0 ? "down" : "flat";
  const tone = growthIsGood && dir !== "flat" ? ` is-${dir}` : "";
  return (
    <span className="pc-dash-delta" title={`${range}: ${c.value === null ? "–" : formatBaht(c.value)}`}>
      <b className={`num${tone}`}>
        {dir !== "flat" && <span aria-hidden="true">{dir === "up" ? "▲" : "▼"} </span>}
        {formatChange(c.change_pct)}
      </b>{" "}
      {label}
    </span>
  );
}

/** A headline amount and how it changed. Growing expense is neither good nor bad, so its
 * change has no colour. */
export function FigureCard({ label, figure, icon, tone, growthIsGood = false }: {
  label: string;
  figure: Figure;
  icon: IconName;
  tone: "blue" | "amber" | "cyan";
  growthIsGood?: boolean;
}) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  return (
    <section className={`pc-panel pc-dash-kpi pc-dash-kpi--${tone}`} aria-label={label}>
      <span className="pc-dash-kpi__icon" aria-hidden="true"><Icon name={icon} /></span>
      <div className="pc-dash-kpi__text">
        <span className="pc-dash-kpi__label">{label}</span>
        <strong className="pc-dash-kpi__value num">{formatBaht(figure.value)}</strong>
        <Change c={figure.previous} label={t("dash.vsPrevious")} growthIsGood={growthIsGood} t={t} lang={lang} />
        {figure.year_before && <Change c={figure.year_before} label={t("dash.vsYear")} growthIsGood={growthIsGood} t={t} lang={lang} />}
      </div>
    </section>
  );
}

/** A plain figure next to the headline ones. */
export function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <section className="pc-panel pc-dash-tile" aria-label={label}>
      <span className="pc-dash-kpi__label">{label}</span>
      <strong className="pc-dash-tile__value num">{value}</strong>
      {sub && <span className="pc-dash-delta">{sub}</span>}
    </section>
  );
}

const width = (value: string, max: number) => `${max > 0 ? Math.max((Number(value) / max) * 100, 0) : 0}%`;

/** Counterparties by amount; a row lists its documents. */
export function Ranking({ title, rows, selected, onSelect, empty }: {
  title: string;
  rows: readonly Rank[];
  selected?: string | null;
  onSelect: (row: Rank) => void;
  empty: string;
}) {
  if (!rows.length) return <Empty text={empty} />;
  const max = Number(rows[0]!.amount);
  return (
    <ol className="pc-dash-bars" aria-label={title}>
      {rows.map((r, i) => (
        <li key={r.counterparty}>
          <button type="button" className={`pc-dash-bars__row${selected === r.counterparty ? " is-on" : ""}`} aria-pressed={selected === r.counterparty} onClick={() => onSelect(r)}>
            <span className="pc-dash-bars__rank">{i + 1}</span>
            <span className="pc-dash-bars__name" title={r.name}>{r.name}</span>
            <span className="pc-dash-bars__track" aria-hidden="true"><i style={{ width: width(r.amount, max) }} /></span>
            <span className="pc-dash-bars__value num">{formatBaht(r.amount)}{r.share_pct !== null && <small>{r.share_pct}%</small>}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export const bucketName = (t: T, bucket: Bucket) => t(`dash.aging.${bucket}` as MessageKey);

/** What is owed by age (FR-REPORT-033). All ages are always shown, so 0 is visible too. */
export function AgingBar({ title, owed, selected, onSelect }: {
  title: string;
  owed: Owed;
  selected?: Bucket | null;
  onSelect: (bucket: Bucket) => void;
}) {
  const t = useT();
  const max = Math.max(...owed.aging.map((a) => Number(a.amount)));
  return (
    <ul className="pc-dash-bars is-aging" aria-label={title}>
      {owed.aging.map((a) => (
        <li key={a.bucket}>
          <button
            type="button"
            className={`pc-dash-bars__row${selected === a.bucket ? " is-on" : ""}`}
            data-bucket={a.bucket}
            aria-pressed={selected === a.bucket}
            disabled={!a.documents}
            onClick={() => onSelect(a.bucket)}
          >
            <span className="pc-dash-bars__name">{bucketName(t, a.bucket)}</span>
            <span className="pc-dash-bars__track" aria-hidden="true"><i className={`is-${a.bucket}`} style={{ width: width(a.amount, max) }} /></span>
            <span className="pc-dash-bars__value num">{formatBaht(a.amount)}<small>{t("dash.docs", { n: a.documents })}</small></span>
          </button>
        </li>
      ))}
    </ul>
  );
}
