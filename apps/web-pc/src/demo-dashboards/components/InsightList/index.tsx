import { useT } from "../../../i18n";
import { Icon, type IconName } from "../../../layout/icons";
import type { InsightIcon, InsightTone } from "../../insights";

export interface InsightItem {
  id: string;
  tone: InsightTone;
  icon: InsightIcon;
  text: string;
}

const ICONS: Record<InsightIcon, IconName> = { trend: "chart", alert: "info", target: "spark", check: "check" };

/** The AI insights card; each insight opens its filtered table (FR-SYS-208). */
export function InsightList({ items, onPick }: { items: readonly InsightItem[]; onPick: (index: number) => void }) {
  const t = useT();
  return (
    <section className="pc-panel pc-demo-insights" aria-label={t("demo.insights.title")}>
      <div className="pc-demo-insights__head"><Icon name="spark" /><h2>{t("demo.insights.title")}</h2></div>
      <ul className="pc-demo-insights__list">
        {items.map((x, i) => (
          <li key={x.id}>
            <button type="button" className="pc-demo-insight" data-insight={x.id} onClick={() => onPick(i)}>
              <span className={`pc-demo-insight__badge pc-demo-insight__badge--${x.tone}`} aria-hidden="true"><Icon name={ICONS[x.icon]} /></span>
              <span className="pc-demo-insight__text">{x.text}</span>
              <Icon name="chevron" className="pc-demo-insight__chev" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
