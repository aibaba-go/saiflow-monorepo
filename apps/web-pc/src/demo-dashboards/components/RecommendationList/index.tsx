import { Icon } from "../../../layout/icons";

export interface RecommendationItem {
  id: string;
  text: string;
  sub?: string;
}

/** Recommendations that can be ticked off and back (FR-SYS-206). */
export function RecommendationList({ items, done, onToggle }: {
  items: readonly RecommendationItem[];
  done: Readonly<Record<string, boolean>>;
  onToggle: (id: string) => void;
}) {
  return (
    <ul className="pc-demo-recs">
      {items.map((r) => (
        <li key={r.id}>
          <button type="button" className="pc-demo-rec" aria-pressed={!!done[r.id]} data-rec={r.id} onClick={() => onToggle(r.id)}>
            <span className="pc-demo-rec__check" aria-hidden="true"><Icon name="check" /></span>
            <span className="pc-demo-rec__text">{r.text}{r.sub && <small>{r.sub}</small>}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
