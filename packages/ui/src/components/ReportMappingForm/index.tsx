import { Alert, Button, Form, Radio, Select, Tag } from "antd";
import { useState } from "react";

/** What a template means for the invoice and receipt dashboards (FR-REPORT-040), shared by
 * web-pc (an organization's templates) and web-admin (system templates). */
export type MappingLang = "en" | "th" | "zh";
export type MappingDocType = "INVOICE" | "RECEIPT" | "NONE";

export interface ReportMapping {
  status: "SUGGESTED" | "CONFIRMED";
  revision: number;
  doc_type: MappingDocType;
  fields: Record<string, string>;
  can_edit: boolean;
  active: boolean;
  standard_fields: { key: string; type: "string" | "date" | "amount"; required: boolean }[];
  template_fields: {
    path: string;
    name: string;
    names: Record<string, string | null>;
    group_name: string;
    group_names: Record<string, string | null>;
    type: string;
  }[];
}

type Names = readonly [en: string, th: string, zh: string];
const at: Record<MappingLang, 0 | 1 | 2> = { en: 0, th: 1, zh: 2 };

const FIELDS: Record<string, Names> = {
  doc_no: ["Document no.", "เลขที่เอกสาร", "单据号"],
  doc_date: ["Document date", "วันที่เอกสาร", "单据日期"],
  delivery_date: ["Delivery date", "วันที่ส่งของ", "送货日期"],
  payment_term: ["Payment terms", "เงื่อนไขชำระเงิน", "付款条件"],
  due_date: ["Payment due date", "วันครบกำหนดชำระ", "付款到期日"],
  invoice_refs: ["Invoice numbers referred to", "เลขที่ใบแจ้งหนี้ที่อ้างอิง", "引用的发票号"],
  salesman: ["Salesperson", "พนักงานขาย", "业务员"],
  seller_name: ["Seller name", "ชื่อผู้ขาย", "卖方名称"],
  seller_tax_id: ["Seller tax ID", "เลขผู้เสียภาษีผู้ขาย", "卖方税号"],
  seller_branch: ["Seller branch", "สาขาผู้ขาย", "卖方分支"],
  buyer_name: ["Buyer name", "ชื่อผู้ซื้อ", "买方名称"],
  buyer_tax_id: ["Buyer tax ID", "เลขผู้เสียภาษีผู้ซื้อ", "买方税号"],
  buyer_branch: ["Buyer branch", "สาขาผู้ซื้อ", "买方分支"],
  discount_amount: ["Discount on the whole document", "ส่วนลดท้ายบิล", "整单折扣"],
  base_amount: ["Amount before VAT", "มูลค่าก่อนภาษี", "不含 VAT 金额"],
  vat_amount: ["VAT", "ภาษีมูลค่าเพิ่ม", "VAT"],
  total_amount: ["Total with VAT", "ยอดรวมสุทธิ", "合计（含 VAT）"],
  currency: ["Currency", "สกุลเงิน", "币种"],
};
const TEXT = {
  type: ["This template is", "เทมเพลตนี้คือ", "此模板是"],
  INVOICE: ["An invoice", "ใบแจ้งหนี้", "发票"],
  RECEIPT: ["A receipt", "ใบเสร็จรับเงิน", "收据"],
  NONE: ["Not counted", "ไม่นับ", "不计入"],
  suggested: ["Suggestion, please check", "ข้อเสนอ โปรดตรวจสอบ", "建议，请核对"],
  confirmed: ["Confirmed", "ยืนยันแล้ว", "已确认"],
  intro: [
    "Say which field of the template holds each value. Documents are counted in the dashboards only after you confirm.",
    "ระบุว่าฟิลด์ใดของเทมเพลตเก็บค่าใด เอกสารจะถูกนับในแดชบอร์ดหลังจากยืนยันแล้วเท่านั้น",
    "请指定各项内容对应的模板字段。确认后，单据才会计入 Dashboard。",
  ],
  inactive: ["Activate the template first.", "เปิดใช้งานเทมเพลตก่อน", "请先启用模板。"],
  notUsed: ["Not in this template", "ไม่มีในเทมเพลตนี้", "此模板没有"],
  save: ["Confirm mapping", "ยืนยันการจับคู่", "确认映射"],
  missing: ["Choose a field.", "โปรดเลือกฟิลด์", "请选择字段。"],
  receiptDate: ["Choose this or the delivery date.", "เลือกฟิลด์นี้หรือวันที่ส่งของ", "请选择此项或送货日期。"],
  typeWrong: ["This field cannot hold such a value.", "ฟิลด์นี้เก็บค่าประเภทนี้ไม่ได้", "该字段的类型不适合。"],
  unknown: ["This field is no longer in the template.", "ไม่มีฟิลด์นี้ในเทมเพลตแล้ว", "模板中已没有该字段。"],
} satisfies Record<string, Names>;

export function standardFieldName(lang: MappingLang, key: string): string {
  return FIELDS[key]?.[at[lang]] ?? key;
}

const NUMBERS = new Set(["amount", "decimal", "integer"]);
const fits = (wanted: string, type: string) =>
  wanted === "amount" ? NUMBERS.has(type) : wanted === "date" ? type === "date" || type === "string" : true;

/** The needed fields that have nothing chosen. A receipt may have only a delivery date. */
export function missingFields(m: Pick<ReportMapping, "standard_fields">, type: MappingDocType, fields: Record<string, string>): string[] {
  if (type === "NONE") return [];
  return m.standard_fields
    .filter((f) => f.required && !fields[f.key] && !(f.key === "doc_date" && type === "RECEIPT" && fields.delivery_date))
    .map((f) => f.key);
}

export function ReportMappingForm({ mapping, lang, saving, problems = [], onSave }: {
  mapping: ReportMapping;
  lang: MappingLang;
  saving: boolean;
  /** the server's judgement: which field and why */
  problems?: readonly { field: string; code: string }[];
  onSave: (docType: MappingDocType, fields: Record<string, string>) => void;
}) {
  const t = (key: keyof typeof TEXT) => TEXT[key][at[lang]];
  const [type, setType] = useState(mapping.doc_type);
  const [fields, setFields] = useState(mapping.fields);
  const [tried, setTried] = useState(false);
  if (!mapping.active) return <Alert type="info" showIcon message={t("inactive")} />;

  const missing = missingFields(mapping, type, fields);
  const shown = mapping.standard_fields.filter((f) => type === "RECEIPT" || (f.key !== "delivery_date" && f.key !== "invoice_refs"));
  const label = (names: Record<string, string | null>, name: string) => names[lang] || name;
  const errorOf = (key: string) => {
    if (tried && missing.includes(key)) return t(key === "doc_date" && type === "RECEIPT" ? "receiptDate" : "missing");
    const p = problems.find((x) => x.field === key);
    return p && p.code !== "missing" ? t(p.code === "type" ? "typeWrong" : "unknown") : undefined;
  };
  const save = () => {
    setTried(true);
    if (missing.length) return;
    const keys = new Set(shown.map((f) => f.key));
    onSave(type, type === "NONE" ? {} : Object.fromEntries(Object.entries(fields).filter(([k, v]) => v && keys.has(k))));
  };
  return (
    <Form layout="vertical" disabled={!mapping.can_edit || saving} data-testid="report-mapping">
      <p>
        <Tag color={mapping.status === "CONFIRMED" ? "success" : "warning"}>{t(mapping.status === "CONFIRMED" ? "confirmed" : "suggested")}</Tag>
        {t("intro")}
      </p>
      <Form.Item label={t("type")}>
        <Radio.Group
          aria-label={t("type")}
          value={type}
          onChange={(e) => setType(e.target.value as MappingDocType)}
          options={(["INVOICE", "RECEIPT", "NONE"] as const).map((v) => ({ value: v, label: t(v) }))}
          optionType="button"
        />
      </Form.Item>
      {type !== "NONE" && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", columnGap: 16 }}>
          {shown.map((f) => {
            const error = errorOf(f.key);
            const name = standardFieldName(lang, f.key);
            return (
              <Form.Item key={f.key} label={name} required={f.required} htmlFor={`rm-${f.key}`} validateStatus={error ? "error" : undefined} help={error}>
                <Select
                  id={`rm-${f.key}`}
                  aria-label={name}
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder={t("notUsed")}
                  value={fields[f.key] || undefined}
                  onChange={(path: string | undefined) => setFields((now) => ({ ...now, [f.key]: path ?? "" }))}
                  options={mapping.template_fields
                    .filter((x) => fits(f.type, x.type))
                    .map((x) => ({ value: x.path, label: `${label(x.group_names, x.group_name)} › ${label(x.names, x.name)}` }))}
                />
              </Form.Item>
            );
          })}
        </div>
      )}
      {mapping.can_edit && <Button type="primary" loading={saving} onClick={save}>{t("save")}</Button>}
    </Form>
  );
}
