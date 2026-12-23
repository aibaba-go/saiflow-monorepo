import { Button, Table } from "antd";

import { useT } from "../../../i18n";
import { Icon } from "../../../layout/icons";
import { useLanguage } from "../../../stores/language";
import { formatAmount, formatDay } from "../../format";
import { typeName } from "../../labels";
import type { DemoDoc } from "../../types";
import { BusinessTag } from "../StatusTag";

export interface TransactionTableProps {
  /** all matching rows; the table shows the first `limit` */
  rows: readonly DemoDoc[];
  limit: number;
  /** the period's last day, for payment states */
  refDay: number;
  partyLabel: string;
  onShowMore: () => void;
  onView: (doc: DemoDoc) => void;
  onDownload: (doc: DemoDoc) => void;
}

/** The transaction table of the Expense / Sales dashboards (FR-SYS-206). */
export function TransactionTable({ rows, limit, refDay, partyLabel, onShowMore, onView, onDownload }: TransactionTableProps) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const shown = rows.slice(0, limit);
  return (
    <>
      <Table<DemoDoc>
        className="pc-demo-table"
        data-testid="demo-transactions"
        rowKey="id"
        dataSource={shown}
        pagination={false}
        scroll={{ x: 860 }}
        locale={{ emptyText: t("demo.tx.empty") }}
        columns={[
          { key: "no", title: t("demo.col.docNo"), render: (_, d) => <Button type="link" className="pc-demo-docno num" onClick={() => onView(d)}>{d.no}</Button> },
          { key: "type", title: t("demo.col.type"), render: (_, d) => typeName(t, d.type) },
          { key: "party", title: partyLabel, ellipsis: true, render: (_, d) => <span title={d.party}>{d.party}</span> },
          { key: "date", title: t("demo.col.date"), render: (_, d) => <span className="num">{formatDay(d.day, lang)}</span> },
          { key: "amount", title: t("demo.col.amount"), align: "right", render: (_, d) => <span className="num" data-amount>{formatAmount(d.type === "CN" ? -d.amount : d.amount)}</span> },
          { key: "status", title: t("demo.col.status"), render: (_, d) => <BusinessTag doc={d} refDay={refDay} /> },
          {
            key: "actions", title: t("demo.col.actions"), width: 96, render: (_, d) => (
              <span className="pc-demo-actions">
                <Button type="text" size="small" icon={<Icon name="search" />} aria-label={`${t("demo.action.view")} ${d.no}`} title={t("demo.action.view")} onClick={() => onView(d)} />
                <Button type="text" size="small" icon={<Icon name="download" />} aria-label={`${t("demo.action.download")} ${d.no}`} title={t("demo.action.download")} onClick={() => onDownload(d)} />
              </span>
            ),
          },
        ]}
      />
      <div className="pc-demo-table__foot">
        <span className="num">{t("demo.tx.showing", { shown: shown.length.toLocaleString("en-US"), total: rows.length.toLocaleString("en-US") })}</span>
        {rows.length > shown.length && <Button onClick={onShowMore}>{t("demo.tx.showMore")}</Button>}
      </div>
    </>
  );
}
