import { App, Badge, Button, Drawer, List, Select, Space, Spin } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ErrorText } from "../../components/ErrorText";
import { useCounterparties } from "../../counterparties/api";
import { useT, type MessageKey } from "../../i18n";
import { Icon } from "../../layout/icons";
import { errorMessage } from "../../services/errors";
import { useLanguage } from "../../stores/language";
import { canManageTemplates } from "../../templates/common";
import { can } from "../../tenants/permissions";
import type { CurrentTenant } from "../../tenants/useCurrentTenant";
import { decide, retryDocument, useAttention, useChange, type AttentionGroup, type AttentionItem, type BusinessDocument } from "../documents";
import { formatDate } from "../format";
import { PaymentDialog } from "./PaymentDialog";

type Reason = AttentionGroup["reason"];
/** What a person can settle right here comes first. */
const ORDER: readonly Reason[] = [
  "payment_suggestion", "direction_unknown", "counterparty_ambiguous", "invoice_not_found", "standalone_invoice_found",
  "incomplete", "currency_not_thb", "failed", "template_unmapped", "counterparty_no_tax_id",
];

/** Choose which of several companies with the same name is meant (FR-REPORT-043). */
function PickCounterparty({ tenant, onPick }: { tenant: CurrentTenant; onPick: (id: number) => void }) {
  const t = useT();
  const [q, setQ] = useState("");
  const found = useCounterparties(tenant.tenant_id, { q, page: 1, page_size: 20 });
  return (
    <Select<number>
      size="small"
      showSearch
      filterOption={false}
      onSearch={setQ}
      style={{ minWidth: 240 }}
      aria-label={t("att.chooseCompany")}
      placeholder={t("att.chooseCompany")}
      loading={found.isFetching}
      onChange={onPick}
      options={(found.data?.items ?? []).map((p) => ({ value: p.id, label: p.tax_id ? `${p.name} · ${p.tax_id}` : p.name }))}
    />
  );
}

function Item({ reason, item, tenant, onPayment, onRun }: {
  reason: Reason;
  item: AttentionItem;
  tenant: CurrentTenant;
  onPayment: (jobId: string) => void;
  onRun: (work: () => Promise<BusinessDocument>) => void;
}) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const id = item.job_id;
  const act = (label: MessageKey, work: () => Promise<BusinessDocument>, primary = false) => (
    <Button key={label} size="small" type={primary ? "primary" : "default"} onClick={() => onRun(work)}>{t(label)}</Button>
  );
  const actions = !item.can_edit || !id ? [] : reason === "direction_unknown" ? [
    act("att.isSale", () => decide(id, { direction: "SALES" })),
    act("att.isExpense", () => decide(id, { direction: "EXPENSE" })),
  ] : reason === "failed" ? [act("common.retry", () => retryDocument(id), true)]
    : reason === "invoice_not_found" ? [act("att.countReceipt", () => decide(id, { standalone: true }))]
    : reason === "standalone_invoice_found" ? [act("att.useAsProof", () => decide(id, { standalone: false }), true)]
    : reason === "payment_suggestion" ? [<Button key="p" size="small" type="primary" onClick={() => onPayment(id)}>{t("att.review")}</Button>]
    : reason === "counterparty_ambiguous" && can(tenant, "data_browse") ? [<PickCounterparty key="c" tenant={tenant} onPick={(party) => onRun(() => decide(id, { counterparty_id: party }))} />]
    : [];
  if (reason === "counterparty_no_tax_id") {
    const name = item.counterparty_name ?? "";
    return (
      <List.Item actions={item.can_edit ? [<Link key="e" to={`/counterparties?q=${encodeURIComponent(name)}`}>{t("dash.addTaxId")}</Link>] : []}>{name}</List.Item>
    );
  }
  const issues = (item.issues ?? []).filter((x) => x.startsWith("missing_") || x.startsWith("invalid_")).map((x) => t(`att.field.${x.replace(/^(missing|invalid)_/, "")}` as MessageKey));
  return (
    <List.Item>
      <div className="pc-dash-att">
        <span>
          <Link className="num" to={`/documents/${id}`}>{item.doc_no ?? t("dash.noNumber")}</Link>
          {item.doc_date && <> · {formatDate(item.doc_date, lang)}</>}
          {(item.seller_name || item.buyer_name) && <small className="pc-dash-sub">{item.seller_name ?? "?"} → {item.buyer_name ?? "?"}</small>}
          {item.invoice_no && <small className="pc-dash-sub">{t("att.refersTo", { no: item.invoice_no })}</small>}
          {issues.length > 0 && <small className="pc-dash-sub">{t("att.unreadable", { fields: issues.join(", ") })}</small>}
          {item.template_name && (
            <small className="pc-dash-sub">
              {t("att.template")}: {canManageTemplates(tenant) ? <Link to={`/templates/${item.template_id}`}>{item.template_name}</Link> : item.template_name}
            </small>
          )}
        </span>
        {actions.length > 0 && <Space wrap>{actions}</Space>}
      </div>
    </List.Item>
  );
}

/** Documents that are not counted yet or need a decision (FR-REPORT-038), over all periods. */
export function AttentionPanel({ tenant }: { tenant: CurrentTenant }) {
  const t = useT();
  const { message } = App.useApp();
  const id = tenant.tenant_id;
  const query = useAttention(id);
  const change = useChange(id);
  const [open, setOpen] = useState(false);
  const [payment, setPayment] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const groups = [...(query.data?.groups ?? [])].sort((a, b) => ORDER.indexOf(a.reason) - ORDER.indexOf(b.reason));
  const run = async (work: () => Promise<BusinessDocument>) => {
    if (busy) return;
    setBusy(true);
    try {
      await change(work());
      void message.success(t("att.done"));
    } catch (e) {
      void message.error(errorMessage(e, t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Button icon={<Icon name="bell" />} onClick={() => setOpen(true)}>
        {t("att.title")} <Badge count={query.data?.count ?? 0} overflowCount={999} size="small" />
      </Button>
      <Drawer open={open} onClose={() => setOpen(false)} title={t("att.title")} width={620}>
        <p className="pc-dash-note">{t("att.intro")}</p>
        {query.isError ? <div className="pc-dash-error"><ErrorText error={query.error} /><Button onClick={() => void query.refetch()}>{t("common.retry")}</Button></div> : query.isPending ? <Spin /> : !groups.length && <p className="pc-dash-empty">{t("att.empty")}</p>}
        {groups.map((g) => (
          <section key={g.reason} aria-label={t(`att.${g.reason}` as MessageKey)} className="pc-dash-attgroup">
            <h3 className="pc-dash-h3">{t(`att.${g.reason}` as MessageKey)} <Badge count={g.count} overflowCount={999} color="var(--pc-icon-muted)" /></h3>
            <p className="pc-dash-note">{t(`att.${g.reason}.hint` as MessageKey)}</p>
            <List
              size="small"
              pagination={g.items.length > 5 ? { pageSize: 5, size: "small", showSizeChanger: false } : false}
              dataSource={g.items}
              rowKey={(x) => `${x.job_id}/${x.invoice_no}/${x.counterparty_id}`}
              renderItem={(x) => <Item reason={g.reason} item={x} tenant={tenant} onPayment={setPayment} onRun={(w) => void run(w)} />}
            />
            {g.count > g.items.length && <p className="pc-dash-note">{t("att.more", { shown: g.items.length, total: g.count })}</p>}
          </section>
        ))}
      </Drawer>
      <PaymentDialog tenant={id} jobId={payment} onClose={() => setPayment(null)} />
    </>
  );
}
