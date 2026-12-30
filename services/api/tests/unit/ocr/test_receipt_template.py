"""The Receipt system template (FR-TEMPLATE-015)."""

import json
from pathlib import Path

from app.ocr import amounts
from app.ocr.templates.schema import canonical_groups, parse_template

SEED = Path(__file__).resolve().parents[3] / "app" / "ocr" / "seed" / "receipt.json"


def _template():
    return parse_template(json.loads(SEED.read_text(encoding="utf-8")))


def test_valid_with_three_languages():
    model = _template()
    for group in model.groups:
        for item in group.items:
            assert item.names and item.names.en and item.names.th and item.names.zh, item.key


def test_required_fields_let_a_covered_tax_id_and_a_missing_date_through():
    required = {
        f"{g.key}.{i.key}"
        for g in _template().groups
        for i in g.items
        if i.kind == "field" and i.required
    }
    assert required == {"document.receipt_no", "seller.name", "buyer.name", "summary.net_total"}


def test_amount_checks_accept_a_discounted_vat_free_receipt():
    groups = canonical_groups(_template())
    result = {
        "goods": {
            "line_items": [
                {"quantity": "40", "unit_price": "935.00", "amount": "37400.00"},
                {"quantity": "100", "unit_price": "0.00", "amount": "0.00"},
            ]
        },
        "summary": {
            "sub_total": "37400.00",
            "discount_amount": "2805.00",
            "total_before_vat": "34595.00",
            "vat_amount": "0.00",
            "net_total": "34595.00",
        },
    }
    assert amounts.check(groups, result) == []
    result["summary"]["net_total"] = "37400.00"
    assert [i["path"] for i in amounts.check(groups, result)] == ["summary.net_total"]
