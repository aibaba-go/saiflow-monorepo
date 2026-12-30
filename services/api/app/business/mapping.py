# ruff: noqa: E501 (name patterns)
"""What the fields of a template mean for the dashboards (FR-REPORT-040): checking a mapping
and suggesting one from field roles, keys and names. No language model is involved."""

import re

from app.business.fields import BY_KEY, INVOICE, NONE, RECEIPT, STANDARD_FIELDS

NUMBERS = ("amount", "decimal", "integer")
ROLES = {
    "discount": "discount_amount",
    "base": "base_amount",
    "tax": "vat_amount",
    "grand_total": "total_amount",
}
# header field names in English, Thai and Chinese, checked in this order: the first standard
# field a template field fits takes it, so narrow names come before wide ones
_NAMES = [
    (key, re.compile(pattern, re.IGNORECASE))
    for key, pattern in (
        (
            "invoice_refs",
            r"invoice.?ref|ref\w*.{0,12}invoice|อ้างอิง.*ใบ(กำกับ|แจ้งหนี้)|引用发票|对应发票",
        ),
        ("due_date", r"due.?date|ครบกำหนด|到期"),
        ("delivery_date", r"deliver\w*.?date|วันที่ส่ง|送货日期|交货日期"),
        (
            "payment_term",
            r"(payment|credit).?term|terms?.of.payment|เงื่อนไข.*ชำระ|เครดิต|付款条件|账期",
        ),
        (
            "doc_date",
            r"^((tax.?)?invoice|receipt|document|doc|issue)?.?date$|^วันที่|开票日期|单据日期|收据日期|^日期$",
        ),
        (
            "doc_no",
            r"^((tax.?)?invoice|receipt|document|doc).?(no|number|num)\b|"
            r"^เลขที่(เอกสาร|ใบกำกับ\S*|ใบเสร็จ\S*|ใบแจ้งหนี้)?$|^(税务)?发票(号|号码)$|^(收据|单据)(号|编号)$",
        ),
        ("salesman", r"sales.?(man|person|rep)|พนักงานขาย|ผู้ขายสินค้า|业务员|销售员"),
        ("discount_amount", r"discount|ส่วนลด|折扣"),
        (
            "base_amount",
            r"(before|excl\w*|ex).{0,4}(vat|tax)|ก่อนภาษี|ไม่รวมภาษี|不含税|未税|不含 ?vat",
        ),
        ("vat_amount", r"^(vat|tax).?(amount)?$|ภาษีมูลค่าเพิ่ม|^增值税(额)?$|^税额$|vat 金额"),
        (
            "total_amount",
            r"(grand|net).?total|total.?(amount|due)|ยอดรวม(สุทธิ|ทั้งสิ้น)|รวม(เงิน)?(สุทธิ|ทั้งสิ้น)|应付合计|价税合计|^(总计|合计|总额)$",
        ),
        ("currency", r"currency|สกุลเงิน|币种|货币"),
    )
]
_SELLER = re.compile(r"seller|vendor|supplier|issuer|ผู้ขาย|ผู้จำหน่าย|卖方|供应商|开票方", re.I)
_BUYER = re.compile(r"buyer|customer|bill.?to|client|ผู้ซื้อ|ลูกค้า|买方|客户|购买方", re.I)
_TAX_ID = re.compile(r"tax.?(id|no|payer)|ประจำตัวผู้เสียภาษี|税号|纳税人识别号", re.I)
_BRANCH = re.compile(r"branch|สาขา|分支|分公司|分店", re.I)
_PARTY_NAME = re.compile(r"\bname\b|_name$|ชื่อ|名称|^(seller|vendor|supplier|buyer|customer)$", re.I)
_NOT_COUNTED = re.compile(
    r"billing.?note|ใบวางบิล|purchase.?order|ใบสั่งซื้อ|quotation|ใบเสนอราคา|账单|对账单|采购|报价", re.I
)
_INVOICE = re.compile(r"invoice|ใบกำกับภาษี|ใบแจ้งหนี้|发票", re.I)
_RECEIPT = re.compile(r"receipt|ใบเสร็จ|收据", re.I)


def header_fields(groups: list[dict]) -> dict[str, dict]:
    """{"group.field": field} without the tables; the field knows its group."""
    return {
        f"{g['key']}.{item['key']}": item | {"group": g}
        for g in groups or []
        for item in g["items"]
        if item["kind"] == "field"
    }


def fits(standard: str, field_type: str) -> bool:
    """Text cannot be an amount; a date may be a text field, since older templates have no
    date type and dates are read from text anyway."""
    wanted = BY_KEY[standard].type
    if wanted == "amount":
        return field_type in NUMBERS
    if wanted == "date":
        return field_type in ("date", "string")
    return True


def required(doc_type: str) -> tuple[str, ...]:
    return () if doc_type == NONE else tuple(f.key for f in STANDARD_FIELDS if f.required)


def problems(doc_type: str, mapping: dict[str, str], groups: list[dict]) -> list[dict]:
    """[{field, code}]: "missing" (needed), "unknown" (no such field), "type"."""
    if doc_type == NONE:
        return []
    fields = header_fields(groups)
    found = []
    for key in required(doc_type):
        if key == "doc_date" and doc_type == RECEIPT and mapping.get("delivery_date"):
            continue  # a receipt may only have a delivery date
        if not mapping.get(key):
            found.append({"field": key, "code": "missing"})
    for key, path in mapping.items():
        if key not in BY_KEY or path not in fields:
            found.append({"field": key, "code": "unknown"})
        elif not fits(key, fields[path].get("type", "string")):
            found.append({"field": key, "code": "type"})
    return found


def _labels(item: dict) -> list[str]:
    names = [item["name"], *(v for v in (item.get("names") or {}).values() if v)]
    split = [part.strip() for n in names for part in n.split("/")]
    return [item["key"], *(p for p in split if p)]


def _party(item: dict) -> str | None:
    """`seller_name`, `buyer_tax_id`... for a field about one of the two companies."""
    own, group = _labels(item), _labels(item["group"])
    side = None
    for labels in (own, group):  # "customer name" in a group "document" is the buyer
        text = " | ".join(labels)
        seller, buyer = bool(_SELLER.search(text)), bool(_BUYER.search(text))
        if seller != buyer:
            side = "seller" if seller else "buyer"
            break
    if side is None:
        return None
    for suffix, pattern in (("tax_id", _TAX_ID), ("branch", _BRANCH), ("name", _PARTY_NAME)):
        if any(pattern.search(label) for label in own):
            return f"{side}_{suffix}"
    return None


def suggest_type(name: str, groups: list[dict]) -> str:
    """From the title; a combined "Tax Invoice / Receipt" is an invoice."""
    if _INVOICE.search(name):
        return INVOICE
    if _NOT_COUNTED.search(name):
        return NONE
    if _RECEIPT.search(name):
        return RECEIPT
    return NONE


def suggest(name: str, groups: list[dict]) -> tuple[str, dict[str, str]]:
    """(document type, {standard field: path}); a person confirms it."""
    fields = header_fields(groups)
    out: dict[str, str] = {}

    def take(standard: str | None, path: str, item: dict) -> bool:
        if standard is None or standard in out or not fits(standard, item.get("type", "string")):
            return False
        out[standard] = path
        return True

    left = dict(fields)
    for path, item in fields.items():
        if take(ROLES.get(item.get("role") or ""), path, item):
            del left[path]
    for path, item in list(left.items()):
        if take(_party(item), path, item):
            del left[path]
    for standard, pattern in _NAMES:
        for path, item in list(left.items()):
            if any(pattern.search(label) for label in _labels(item)) and take(standard, path, item):
                del left[path]
                break
    doc_type = suggest_type(name, groups)
    if doc_type != RECEIPT:
        out.pop("invoice_refs", None)
        out.pop("delivery_date", None)
    return doc_type, out
