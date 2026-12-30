import { Alert, App, Button, DatePicker, Form, Input, List, Modal, Space, Spin, Tag } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorText } from "../../components/ErrorText";
import { useSubmit } from "../../hooks/useSubmit";
import { useT, type MessageKey, type T } from "../../i18n";
import { ApiError, errorMessage } from "../../services/errors";
import { useLanguage } from "../../stores/language";
import { bangkokToday, isoOf } from "../dates";
import { addPayment, confirmLink, decide, deletePayment, ignoreLink, useChange, useDocument, type BusinessDocument, type InvoiceLink } from "../documents";
import { formatBaht, formatDate } from "../format";

const ISO = "YYYY-MM-DD";
const AMOUNT = /^\d{1,12}(\.\d{1,2})?$/;
/** "1,234.5" → "1234.5" */
const plain = (text: string) => text.replace(/[,\s฿]/g, "");

/** The reason under the field it belongs to; amounts the server knows are filled in. */
function fieldError(error: unknown, field: "paid_on" | "amount", t: T): string | undefined {
  if (!(error instanceof ApiError) || !error.fields.includes(field)) return undefined;
  if (error.code === "payment_exceeds_unpaid") return t("pay.exceedsUnpaid", { amount: formatBaht(String(error.details?.unpaid_amount ?? "0.00")) });
  if (error.code === "payment_exceeds_receipt") return t("pay.exceedsReceipt", { amount: formatBaht(String(error.details?.receipt_amount ?? "0.00")) });
  return t(field === "amount" ? "pay.badAmount" : "pay.badDate");
}

/** A date and an amount, filled in with what is most likely (FR-REPORT-031). */
function PaymentForm({ day, amount, label, submitLabel, onSubmit }: {
  day: string;
  amount: string;
  label: string;
  submitLabel: string;
  onSubmit: (day: string, amount: string) => Promise<unknown>;
}) {
  const t = useT();
  const [paidOn, setPaidOn] = useState(day);
  const [value, setValue] = useState(amount);
  const [error, setError] = useState<unknown>(null);
  const today = isoOf(bangkokToday());
  const submit = useSubmit(async () => {
    const clean = plain(value);
    const bad = !AMOUNT.test(clean) || Number(clean) === 0;
    setError(bad ? new ApiError(422, "validation_error", ["amount"]) : null);
    if (bad) return;
    try {
      await onSubmit(paidOn, clean);
    } catch (e) {
      setError(e);
    }
  });
  const dateError = fieldError(error, "paid_on", t);
  const amountError = fieldError(error, "amount", t);
  return (
    <Form layout="vertical" aria-label={label} className="pc-dash-payform" onFinish={() => void submit.run()}>
      <Form.Item label={t("pay.date")} validateStatus={dateError ? "error" : undefined} help={dateError}>
        <DatePicker aria-label={t("pay.date")} allowClear={false} value={dayjs(paidOn)} disabledDate={(d) => d.format(ISO) > today} onChange={(d) => d && setPaidOn(d.format(ISO))} />
      </Form.Item>
      <Form.Item label={t("pay.amount")} validateStatus={amountError ? "error" : undefined} help={amountError}>
        <Input aria-label={t("pay.amount")} inputMode="decimal" prefix="฿" value={value} onChange={(e) => setValue(e.target.value)} />
      </Form.Item>
      <Form.Item label=" " colon={false}>
        <Button type="primary" htmlType="submit" loading={submit.pending}>{submitLabel}</Button>
      </Form.Item>
      {!dateError && !amountError && <ErrorText error={error} />}
    </Form>
  );
}

/** An invoice this receipt names: confirm or ignore its payment (FR-REPORT-032). */
function Suggestion({ link, onConfirm, onIgnore }: {
  link: InvoiceLink;
  onConfirm: (day: string, amount: string) => Promise<unknown>;
  onIgnore: () => Promise<unknown>;
}) {
  const t = useT();
  const title = (
    <strong>
      {t("pay.forInvoice")}{" "}
      {link.invoice_job_id ? <Link to={`/documents/${link.invoice_job_id}`}>{link.invoice_no}</Link> : link.invoice_no}{" "}
      <Tag color={link.status === "CONFIRMED" ? "success" : link.status === "IGNORED" ? "default" : "warning"}>{t(`pay.link.${link.status}` as MessageKey)}</Tag>
    </strong>
  );
  if (link.status === "CONFIRMED") return <section className="pc-dash-link">{title}</section>;
  const note = !link.invoice_found ? "pay.linkMissing" : link.suggested_amount === null ? "pay.linkNothing" : Number(link.suggested_amount) === 0 ? "pay.linkPaid" : !link.can_confirm ? "pay.linkNoRight" : null;
  return (
    <section className="pc-dash-link" aria-label={`${t("pay.forInvoice")} ${link.invoice_no}`}>
      {title}
      {link.excess && <Alert type="info" showIcon message={t("pay.excess", { amount: formatBaht(link.excess) })} />}
      {note ? (
        <p className="pc-dash-note">{t(note)}</p>
      ) : (
        <PaymentForm
          key={`${link.suggested_paid_on}/${link.suggested_amount}`}
          day={link.suggested_paid_on!}
          amount={link.suggested_amount!}
          label={`${t("pay.forInvoice")} ${link.invoice_no}`}
          submitLabel={t("pay.confirmSuggestion")}
          onSubmit={onConfirm}
        />
      )}
      {link.status === "SUGGESTED" && link.invoice_found && <Button size="small" onClick={() => void onIgnore()}>{t("pay.ignore")}</Button>}
    </section>
  );
}

function Body({ tenant, document: d }: { tenant: number; document: BusinessDocument }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const { message } = App.useApp();
  const change = useChange(tenant);
  const [error, setError] = useState<unknown>(null);
  const run = async (work: Promise<unknown>, done: MessageKey) => {
    setError(null);
    try {
      await change(work);
      void message.success(t(done));
    } catch (e) {
      setError(e);
    }
  };
  const sold = d.direction === "SALES";
  const date = (iso: string | null) => (iso ? formatDate(iso, lang) : "–");
  const settled = d.paid_at_issue && d.status === "PAID" && !d.payments.length;
  const open = d.unpaid_amount !== null && Number(d.unpaid_amount) > 0;
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.status ? (
        <dl className="pc-dash-list">
          <div><dt>{t("dash.col.total")}</dt><dd className="num">{formatBaht(d.total_amount ?? "0.00")}</dd></div>
          <div><dt>{t("pay.paid")}</dt><dd className="num">{formatBaht(d.paid_amount!)}</dd></div>
          <div className="is-total"><dt>{t("dash.col.unpaid")}</dt><dd className="num" data-testid="pay-unpaid">{formatBaht(d.unpaid_amount!)}</dd></div>
          <div><dt>{t("dash.col.due")}</dt><dd>{date(d.due_date)}</dd></div>
          <div><dt>{t(sold ? "dash.col.receivedOn" : "dash.col.paidOn")}</dt><dd>{date(d.payment_date)}</dd></div>
        </dl>
      ) : !d.links.length && <Alert type="info" showIcon message={t("pay.notCounted")} />}
      <ErrorText error={error} />
      {d.links.map((x) => (
        <Suggestion
          key={x.invoice_no_key}
          link={x}
          onConfirm={async (day, amount) => {
            await change(confirmLink(d.job_id, x.invoice_no_key, day, amount));
            void message.success(t("pay.saved"));
          }}
          onIgnore={() => run(ignoreLink(d.job_id, x.invoice_no_key), "pay.ignored")}
        />
      ))}
      {d.payments.length > 0 && (
        <List
          size="small"
          header={<strong>{t("pay.recorded")}</strong>}
          dataSource={d.payments}
          renderItem={(p) => (
            <List.Item
              actions={d.can_edit ? [
                <ConfirmButton key="x" size="small" danger label={t("pay.delete")} title={t("pay.deleteTitle", { amount: formatBaht(p.amount) })} onConfirm={() => run(deletePayment(d.job_id, p.id), "pay.deleted")} />,
              ] : []}
            >
              <span>
                {date(p.paid_on)} · <b className="num">{formatBaht(p.amount)}</b>
                {p.source === "RECEIPT" && <> · {p.receipt_job_id ? <Link to={`/documents/${p.receipt_job_id}`}>{t("pay.fromReceipt")}</Link> : t("pay.fromReceipt")}</>}
              </span>
            </List.Item>
          )}
        />
      )}
      {d.can_edit && open && (
        <PaymentForm
          key={d.unpaid_amount}
          day={isoOf(bangkokToday())}
          amount={d.unpaid_amount!}
          label={t("pay.add")}
          submitLabel={t(sold ? "pay.markReceived" : "pay.markPaid")}
          onSubmit={async (day, amount) => {
            await change(addPayment(d.job_id, day, amount));
            void message.success(t("pay.saved"));
          }}
        />
      )}
      {d.can_edit && settled && (
        <Alert
          type="info"
          showIcon
          message={t(d.doc_type === "RECEIPT" ? "pay.settledReceipt" : "pay.settledInvoice")}
          action={<Button size="small" onClick={() => void run(decide(d.job_id, { unpaid: true }), "pay.setUnpaid")}>{t("pay.notPaid")}</Button>}
        />
      )}
      {d.can_edit && d.paid_at_issue && !settled && !d.payments.length && (
        <Button size="small" onClick={() => void run(decide(d.job_id, { unpaid: false }), "pay.setSettled")}>{t("pay.wasPaid")}</Button>
      )}
      {!d.can_edit && d.status && <p className="pc-dash-note">{t("pay.readOnly")}</p>}
    </Space>
  );
}

/** Payments of one document: record, delete, confirm what a receipt proves, or say that a
 * cash document is not paid after all. It stays open, so partial payments can follow. */
export function PaymentDialog({ tenant, jobId, onClose }: { tenant: number; jobId: string | null; onClose: () => void }) {
  const t = useT();
  const query = useDocument(tenant, jobId);
  const d = query.data;
  return (
    <Modal open={jobId !== null} onCancel={onClose} footer={<Button onClick={onClose}>{t("common.close")}</Button>} destroyOnHidden width={560} title={`${t("pay.title")}${d?.doc_no ? ` · ${d.doc_no}` : ""}`}>
      {query.isError ? <Alert type="error" showIcon role="alert" message={errorMessage(query.error, t)} /> : d ? <Body tenant={tenant} document={d} /> : <Spin />}
    </Modal>
  );
}
