"""The rules that turn a confirmed result into standard report fields
(FR-REPORT-025, 026, 028..030, 043)."""

from datetime import date
from decimal import Decimal

import pytest

from app.business import direction, due_date
from app.business.project import extract, name_key, number_key, split_refs, tax_id

D = Decimal
OWN, OTHER, THIRD = "0105500000001", "0105500000002", "0105500000003"

FIELDS = {
    "doc_no": "document.no",
    "doc_date": "document.date",
    "delivery_date": "document.delivery",
    "payment_term": "document.term",
    "due_date": "document.due",
    "invoice_refs": "document.refs",
    "salesman": "document.salesman",
    "seller_name": "seller.name",
    "seller_tax_id": "seller.tax_id",
    "buyer_name": "buyer.name",
    "buyer_tax_id": "buyer.tax_id",
    "discount_amount": "summary.discount",
    "base_amount": "summary.base",
    "vat_amount": "summary.vat",
    "total_amount": "summary.total",
    "currency": "summary.currency",
}


def result(**over) -> dict:
    data = {
        "document": {"no": "IV-1", "date": "2026-11-25", "term": "เงินสด", "route": "S30"},
        "seller": {"name": "Seller Co", "tax_id": OTHER},
        "buyer": {"name": "Buyer Co", "tax_id": OWN},
        "summary": {
            "discount": "1748.55",
            "base": "85678.85",
            "vat": "5997.52",
            "total": "91676.37",
        },
        "goods": {"lines": [{"amount": "1.00"}]},
    }
    for path, value in over.items():
        group, key = path.split("__")
        data[group][key] = value
    return data


# ---------------------------------------------------------------- due date


@pytest.mark.parametrize(
    ("day", "printed", "term", "expected"),
    [
        (date(2026, 7, 10), date(2026, 8, 24), "45 Days", (date(2026, 8, 24), "PRINTED")),
        (date(2026, 11, 25), None, "เงินสด", (date(2026, 11, 25), "DERIVED")),
        (date(2026, 11, 25), None, "Cash", (date(2026, 11, 25), "DERIVED")),
        (date(2026, 11, 1), None, "30 วัน", (date(2026, 12, 1), "DERIVED")),
        (date(2026, 11, 1), None, "เครดิต ๓๐ วัน", (date(2026, 12, 1), "DERIVED")),
        (date(2026, 7, 10), None, "45 Days", (date(2026, 8, 24), "DERIVED")),
        (date(2026, 7, 31), None, "60", (date(2026, 9, 29), "DERIVED")),
        (date(2026, 7, 31), None, "2/10 net 30", (date(2026, 8, 30), "DERIVED")),
        (date(2026, 7, 31), None, None, (None, "NONE")),
        (date(2026, 7, 31), None, "ตามตกลง", (None, "NONE")),
        (date(2026, 7, 31), None, "9999", (None, "NONE")),
        (None, None, "30 วัน", (None, "NONE")),
    ],
)  # AC-FR-REPORT-030-01
def test_due_date(day, printed, term, expected):
    assert due_date.resolve(day, printed, term) == expected


# ---------------------------------------------------------------- direction


@pytest.mark.parametrize(
    ("own", "seller", "buyer", "expected"),
    [
        (OWN, OWN, OTHER, "SALES"),
        (OWN, OTHER, OWN, "EXPENSE"),
        (OWN, None, OWN, "EXPENSE"),
        (OWN, OTHER, THIRD, "UNKNOWN"),
        (OWN, OWN, OWN, "UNKNOWN"),
        (OWN, None, None, "UNKNOWN"),
        (None, OTHER, OWN, "UNKNOWN"),
        (None, None, None, "UNKNOWN"),
    ],
)  # AC-FR-REPORT-026-01
def test_direction(own, seller, buyer, expected):
    assert direction.resolve(own, seller, buyer) == expected


# ---------------------------------------------------------------- values


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0105500000001", OWN),
        ("0-1055-00000-00-1", OWN),
        ("๐๑๐๕๕๐๐๐๐๐๐๐๑", OWN),
        ("0105 5", None),
        ("", None),
        (None, None),
    ],
)
def test_tax_id_needs_all_13_digits(raw, expected):
    assert tax_id(raw) == expected


def test_keys_ignore_case_and_spaces():
    assert name_key(" ABC  Co., Ltd. ") == name_key("abc co.,ltd.")
    assert number_key(" ftl/m/26/249 ") == "FTL/M/26/249"
    assert name_key("  ") == ""


def test_invoice_refs_keep_slashes_and_drop_repeats():
    assert split_refs("FTL/M/26/249, IV-2; IV-2\nIV 3") == ["FTL/M/26/249", "IV-2", "IV 3"]
    assert split_refs(None) == []


def test_invoice_with_document_discount():  # AC-FR-REPORT-029-02
    x = extract("INVOICE", result(), FIELDS)
    assert (x.base_amount, x.discount_amount) == (D("85678.85"), D("1748.55"))
    assert (x.vat_amount, x.total_amount) == (D("5997.52"), D("91676.37"))
    assert (x.due_date, x.due_source) == (date(2026, 11, 25), "DERIVED")
    assert x.issues == []
    assert x.extras == {"document.route": "S30"}  # unmapped header fields only, no tables


def test_base_is_total_minus_vat_when_not_printed():
    x = extract("INVOICE", result(summary__base=None), FIELDS)
    assert x.base_amount == D("85678.85")


def test_negative_discount_is_a_discount():
    x = extract("INVOICE", result(summary__discount="-1,748.55"), FIELDS)
    assert x.discount_amount == D("1748.55")


def test_receipt_on_credit_uses_the_delivery_date():  # AC-FR-REPORT-028-01
    x = extract(
        "RECEIPT",
        result(
            document__date=None,
            document__delivery="31/07/2026",
            document__term="60",
            document__due="29/09/2569",
            summary__discount="137806.88",
            summary__base="1699618.12",
            summary__vat="0.00",
            summary__total="1699618.12",
        ),
        FIELDS,
    )
    assert x.doc_date == date(2026, 7, 31)
    assert (x.due_date, x.due_source) == (date(2026, 9, 29), "PRINTED")
    assert (x.base_amount, x.vat_amount) == (D("1699618.12"), D("0.00"))
    assert x.issues == []


def test_invoice_does_not_use_the_delivery_date():
    x = extract("INVOICE", result(document__date=None, document__delivery="2026-07-31"), FIELDS)
    assert x.doc_date is None and x.issues == ["missing_doc_date"]


def test_page_without_total_is_incomplete():  # AC-FR-REPORT-025-02
    x = extract("RECEIPT", result(summary__total=None, summary__base=None), FIELDS)
    assert x.issues == ["missing_total_amount"]


@pytest.mark.parametrize("total", ["abc", "-5.00", "1.234", "99999999999999.00"])
def test_unusable_total(total):
    x = extract("INVOICE", result(summary__total=total), FIELDS)
    assert "invalid_total_amount" in x.issues and x.total_amount is None


@pytest.mark.parametrize(
    ("currency", "issues"),
    [(None, []), ("฿", []), ("บาท", []), ("thb", []), ("USD", ["currency_not_thb"])],
)
def test_currency(currency, issues):
    assert extract("INVOICE", result(summary__currency=currency), FIELDS).issues == issues


def test_missing_parties_and_malformed_result():
    x = extract("INVOICE", result(seller__name=" ", buyer__name=None), FIELDS)
    assert x.issues == ["missing_seller_name", "missing_buyer_name"]
    broken = extract("INVOICE", {"document": [], "seller": "x"}, FIELDS)
    assert "missing_doc_no" in broken.issues


def test_receipt_ignores_a_reference_to_itself():
    x = extract("RECEIPT", result(document__refs="iv-1, INV-9"), FIELDS)
    assert x.invoice_refs == ["INV-9"]
    assert extract("INVOICE", result(document__refs="INV-9"), FIELDS).invoice_refs == []


def test_unreadable_optional_values():
    """A due date nobody can read must not make a receipt look paid; VAT nobody can read must
    not inflate the amount before VAT."""
    head = {"no": "1", "date": "2026-07-01", "due": "29 ก.ย. 2569"}
    parties = {"seller": {"name": "S"}, "buyer": {"name": "B"}}
    data = {
        "document": head,
        **parties,
        "summary": {"vat": "7.00", "base": None, "total": "107.00"},
    }
    found = extract("RECEIPT", data, FIELDS)
    assert (found.paid_at_issue, found.due_date, found.issues) == (False, None, [])
    data["summary"]["vat"] = "7.001"
    assert extract("INVOICE", data, FIELDS).issues == ["invalid_vat_amount"]
    data["summary"]["base"] = "100.00"  # printed, so VAT is not needed for it
    assert extract("INVOICE", data, FIELDS).issues == []


def test_references_need_a_digit():
    assert split_refs("-, N/A, ไม่มี, IV-1") == ["IV-1"]
