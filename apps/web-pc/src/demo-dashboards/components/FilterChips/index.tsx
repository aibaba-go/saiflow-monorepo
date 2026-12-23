import { Button } from "antd";

import { useT } from "../../../i18n";
import { Icon } from "../../../layout/icons";

export interface FilterChip {
  key: string;
  label: string;
}

/** The active table filters, each removable, plus "Clear filters" (FR-SYS-208). */
export function FilterChips({ chips, onRemove, onClear }: {
  chips: readonly FilterChip[];
  onRemove: (key: string) => void;
  onClear: () => void;
}) {
  const t = useT();
  if (!chips.length) return null;
  return (
    <div className="pc-demo-chips" role="group" aria-label={t("demo.filters.applied", { filters: chips.map((c) => c.label).join(", ") })}>
      {chips.map((c) => (
        <button key={c.key} type="button" className="pc-demo-chip" data-filter={c.key} aria-label={t("demo.filters.remove", { name: c.label })} onClick={() => onRemove(c.key)}>
          {c.label}
          <Icon name="close" />
        </button>
      ))}
      <Button type="link" size="small" onClick={onClear}>{t("demo.filters.clear")}</Button>
    </div>
  );
}
