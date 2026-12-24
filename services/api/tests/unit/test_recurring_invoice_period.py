from datetime import UTC, datetime

import pytest

from app.errors import AppError
from app.models import RecurringSubscription


def invoice_fixture():
    return {
        "parent": {"subscription_details": {"subscription": "sub_1"}},
        "billing_reason": "subscription_cycle",
        "lines": {
            "has_more": False,
            "data": [
                {
                    "amount": 2000,
                    "quantity": 1,
                    "currency": "usd",
                    "pricing": {"price_details": {"price": "price_month"}},
                    "parent": {
                        "type": "subscription_item_details",
                        "subscription_item_details": {
                            "subscription": "sub_1",
                            "subscription_item": "si_month",
                            "proration": False,
                        },
                    },
                    "period": {"start": 1796083200, "end": 1798761600},
                }
            ],
        },
    }


def relation_fixture():
    return RecurringSubscription(
        stripe_subscription_id="sub_1",
        stripe_subscription_item_id="si_month",
        stripe_price_id="price_month",
        amount=2000,
        currency="usd",
        period="month",
    )


def test_invoice_service_period_is_exact():
    from app.services.recurring_payment_service import invoice_period

    period = invoice_period(invoice_fixture(), relation_fixture())
    assert period.starts_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert period.ends_at == datetime(2027, 1, 1, tzinfo=UTC)
    assert period.stripe_price_id == "price_month"
    assert period.stripe_subscription_item_id == "si_month"


@pytest.mark.parametrize(
    "mutation",
    [
        "price",
        "item",
        "subscription",
        "proration",
        "amount",
        "quantity",
        "multiple",
        "reason",
        "period",
        "pagination",
    ],
)
def test_invalid_service_line_is_rejected(mutation):
    from copy import deepcopy

    from app.services.recurring_payment_service import invoice_period

    invoice = invoice_fixture()
    line = invoice["lines"]["data"][0]
    if mutation == "price":
        line["pricing"]["price_details"]["price"] = "price_other"
    elif mutation in {"item", "subscription", "proration"}:
        key = "subscription_item" if mutation == "item" else mutation
        line["parent"]["subscription_item_details"][key] = (
            True if mutation == "proration" else "other"
        )
    elif mutation in {"amount", "quantity"}:
        line[mutation] += 1
    elif mutation == "multiple":
        invoice["lines"]["data"].append(deepcopy(line))
    elif mutation == "reason":
        invoice["billing_reason"] = "manual"
    elif mutation == "period":
        line["period"]["end"] = line["period"]["start"]
    else:
        invoice["lines"]["has_more"] = True
    with pytest.raises(AppError):
        invoice_period(invoice, relation_fixture())
