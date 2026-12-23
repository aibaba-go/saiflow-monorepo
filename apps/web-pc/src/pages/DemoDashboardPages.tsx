import { Tag } from "antd";

import { Page } from "../components/Page";
import { useT, type MessageKey } from "../i18n";

/** The three mock-data dashboards (FR-SYS-201–210). Shells until Task 7 fills them. */
function DemoPage({ name, prefix }: { name: string; prefix: "overview" | "expense" | "sales" }) {
  const t = useT();
  return (
    <Page
      name={name}
      title={t(`demo.${prefix}.title` as MessageKey)}
      description={t(`demo.${prefix}.desc` as MessageKey)}
      badge={<Tag className="pc-demo-badge">{t("demo.badge")}</Tag>}
    >
      <div />
    </Page>
  );
}

export const DemoOverviewPage = () => <DemoPage name="demo-overview" prefix="overview" />;
export const DemoExpensePage = () => <DemoPage name="demo-expense" prefix="expense" />;
export const DemoSalesPage = () => <DemoPage name="demo-sales" prefix="sales" />;
