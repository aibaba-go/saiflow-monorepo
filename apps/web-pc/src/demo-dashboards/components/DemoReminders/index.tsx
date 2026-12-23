import { Badge, Button, Dropdown } from "antd";

import { useT, type MessageKey } from "../../../i18n";
import { Icon } from "../../../layout/icons";
import type { Reminder } from "../../insights";
import type { DemoTarget } from "../../types";

/** The page's demo reminders (Decision 4): mock counts, separate from the real notification
 * bell; each opens its dashboard with the matching filter (FR-SYS-208). */
export function DemoReminders({ items, onPick }: { items: readonly Reminder[]; onPick: (target: DemoTarget) => void }) {
  const t = useT();
  const total = items.reduce((s, r) => s + r.n, 0);
  return (
    <Dropdown
      trigger={["click"]}
      menu={{
        items: items.map((r) => ({
          key: r.id,
          label: <span data-reminder={r.id}>{t(`demo.rem.${r.id}` as MessageKey, { n: r.n.toLocaleString("en-US") })}</span>,
        })),
        onClick: ({ key }) => {
          const r = items.find((x) => x.id === key);
          if (r) onPick(r.target);
        },
      }}
    >
      <Button className="pc-demo-reminders" icon={<Icon name="bell" />}>
        {t("demo.reminders.title")}
        <Badge count={total} overflowCount={999} size="small" />
      </Button>
    </Dropdown>
  );
}
