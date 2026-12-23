import { Button, Descriptions, Drawer, Table } from "antd";

import { useT } from "../../../i18n";
import { Icon } from "../../../layout/icons";
import { useLanguage } from "../../../stores/language";
import { formatAmount, formatDay } from "../../format";
import { catName, prodName, siteName, typeName } from "../../labels";
import { lineItems } from "../../mockData";
import type { DemoDoc, DemoLineItem } from "../../types";
import { BusinessTag, WorkflowTag } from "../StatusTag";

export interface DocumentDrawerProps {
  doc: DemoDoc | null;
  /** the period's last day, for the payment state */
  refDay: number;
  onClose: () => void;
  onExport: (doc: DemoDoc) => void;
}

/** The read-only detail of a mock document (FR-SYS-209): no editable field, no category
 * switch. Closes with Esc, the close button or a click outside. */
export function DocumentDrawer({ doc, refDay, onClose, onExport }: DocumentDrawerProps) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const li = doc ? lineItems(doc) : null;
  const partyLabel = doc?.cat === "SAL" ? t("demo.col.customer") : doc?.cat === "EXP" ? t("demo.col.supplier") : t("demo.col.party");
  return (
    <Drawer
      open={!!doc}
      onClose={onClose}
      width={560}
      destroyOnHidden
      title={doc && <span className="pc-demo-drawer__title"><small>{t("demo.drawer.title")}</small><span className="num">{doc.no}</span></span>}
      footer={doc && (
        <div className="pc-demo-drawer__foot">
          <Button onClick={onClose}>{t("common.close")}</Button>
          <Button type="primary" icon={<Icon name="download" />} onClick={() => onExport(doc)}>{t("demo.drawer.export")}</Button>
        </div>
      )}
    >
      {doc && li && (
        <div className="pc-demo-drawer" data-testid="demo-document">
          <Descriptions column={2} size="small" items={[
            { key: "type", label: t("demo.col.type"), children: typeName(t, doc.type) },
            { key: "status", label: t("demo.col.status"), children: <WorkflowTag doc={doc} /> },
            { key: "party", label: partyLabel, children: doc.party },
            { key: "tax", label: t("demo.col.taxId"), children: <span className="num">{doc.taxId}</span> },
            { key: "date", label: t("demo.col.date"), children: formatDay(doc.day, lang) },
            ...(doc.due !== undefined ? [{ key: "due", label: t("demo.col.due"), children: formatDay(doc.due, lang) }] : []),
            { key: "site", label: t("demo.col.site"), children: siteName(t, doc.site) },
            ...(doc.prod ? [{ key: "prod", label: doc.cat === "SAL" ? t("demo.sales.categories") : t("demo.expense.types"), children: prodName(t, doc.prod) }] : []),
            ...(doc.poStatus ? [{ key: "po", label: t("demo.col.poStatus"), children: <BusinessTag doc={doc} refDay={refDay} /> }] : []),
            ...(doc.paidDay !== undefined ? [{ key: "pay", label: t("demo.col.payment"), children: <BusinessTag doc={doc} refDay={refDay} /> }] : []),
            { key: "cat", label: t("demo.col.category"), children: catName(t, doc.cat) },
          ]} />
          <h3 className="pc-demo-drawer__h">{t("demo.drawer.items")}</h3>
          <Table<DemoLineItem & { key: number }>
            size="small"
            pagination={false}
            dataSource={li.items.map((x, i) => ({ ...x, key: i }))}
            columns={[
              { key: "d", title: t("demo.drawer.desc"), dataIndex: "description" },
              { key: "q", title: t("demo.drawer.qty"), align: "right", render: (_, x) => <span className="num">{x.qty}</span> },
              { key: "u", title: t("demo.drawer.unitPrice"), align: "right", render: (_, x) => <span className="num">{formatAmount(x.unitPrice)}</span> },
              { key: "a", title: t("demo.drawer.lineTotal"), align: "right", render: (_, x) => <span className="num">{formatAmount(x.total)}</span> },
            ]}
          />
          <dl className="pc-demo-totals">
            <div><dt>{t("demo.drawer.subtotal")}</dt><dd className="num" data-total="subtotal">{formatAmount(li.subtotal)}</dd></div>
            <div><dt>{t("demo.drawer.vat")}</dt><dd className="num" data-total="vat">{formatAmount(li.vat)}</dd></div>
            <div className="is-grand"><dt>{t("demo.drawer.grand")}</dt><dd className="num" data-total="grand">{formatAmount(doc.amount)}</dd></div>
          </dl>
        </div>
      )}
    </Drawer>
  );
}
