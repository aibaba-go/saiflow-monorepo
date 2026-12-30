import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import pytest
from fastapi import Request
from pydantic import SecretStr

from app.errors import AppError

URL = "https://buy.stripe.com/4gMdR99prgJd2cx0h0aVa01"


def test_missing_keys(settings):
    from app import dependencies

    request = Request(
        {"type": "http", "app": SimpleNamespace(state=SimpleNamespace(settings=settings))}
    )
    with pytest.raises(AppError) as exc:
        dependencies.get_stripe_gateway(request)
    assert (exc.value.status, exc.value.code) == (503, "payments_not_configured")


def test_stripe_keys_are_masked(settings):
    assert "stripe_secret_key" in type(settings).model_fields
    configured = settings.model_copy(update={"stripe_secret_key": SecretStr("secret-sentinel")})
    assert "secret-sentinel" not in repr(configured)


def test_signed_event():
    from app.integrations.stripe import StripeGateway

    body = json.dumps(
        {"id": "evt_1", "type": "checkout.session.completed", "data": {"object": {"id": "cs_1"}}}
    ).encode()
    timestamp = int(time.time())
    signature = hmac.new(
        b"whsec_test", str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    gateway = StripeGateway("sk_test_placeholder")
    event = gateway.verify_event(body, f"t={timestamp},v1={signature}", "whsec_test")
    assert event["id"] == "evt_1"
    for header in ("", f"t={timestamp},v1=wrong", f"t={timestamp - 600},v1={signature}"):
        with pytest.raises(AppError) as exc:
            gateway.verify_event(body, header, "whsec_test")
        assert exc.value.status == 400


async def test_link_exact_url():
    from app.integrations.stripe import StripeGateway

    class Object(dict):
        def to_dict(self):
            return dict(self)

    class Page:
        def auto_paging_iter(self):
            async def items():
                yield {"id": "plink_other", "url": "https://buy.stripe.com/other"}
                yield Object(id="plink_test", url=URL, active=True, livemode=False)

            return items()

    class Links:
        async def list_async(self, params):
            return Page()

    class Items:
        async def list_async(self, link_id, params):
            assert link_id == "plink_test"
            return Object(
                {
                    "data": [
                        {
                            "quantity": 1,
                            "price": {"type": "one_time", "unit_amount": 2000, "currency": "usd"},
                        }
                    ],
                    "has_more": False,
                }
            )

    gateway = StripeGateway("sk_test_placeholder")
    links = Links()
    links.line_items = Items()
    gateway.client = SimpleNamespace(v1=SimpleNamespace(payment_links=links))
    found = await gateway.find_link(URL)
    assert found["id"] == "plink_test"
    assert found["line_items"]["data"][0]["price"]["unit_amount"] == 2000


async def test_session_reads_expand_current_charge():
    from app.integrations.stripe import StripeGateway

    class Object(dict):
        def to_dict(self):
            return dict(self)

    class Page:
        def auto_paging_iter(self):
            async def items():
                yield Object(id="cs_1", client_reference_id="reference")

            return items()

    class Sessions:
        async def retrieve_async(self, session_id, params):
            assert session_id == "cs_1"
            assert "payment_intent.latest_charge" in params["expand"]
            return Object(id=session_id)

        async def list_async(self, params):
            assert params["payment_link"] == "plink_1"
            assert "data.payment_intent.latest_charge" in params["expand"]
            return Page()

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=Sessions()))
    )
    assert (await gateway.retrieve_session("cs_1"))["id"] == "cs_1"
    assert (await gateway.find_sessions("reference", "plink_1"))[0]["id"] == "cs_1"


async def test_expire_session_uses_checkout_endpoint():
    import stripe

    from app.integrations.stripe import StripeGateway

    class Sessions:
        async def expire_async(self, session_id):
            return stripe.StripeObject.construct_from({"id": session_id, "status": "expired"}, None)

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=Sessions()))
    )
    assert await gateway.expire_session("cs_close") == {"id": "cs_close", "status": "expired"}


@pytest.mark.parametrize(
    "failure,status,code",
    [
        ("invalid", 409, "payment_cancel_unconfirmed"),
        ("connection", 503, "payments_unavailable"),
    ],
)
async def test_expire_session_failure_is_sanitized(failure, status, code):
    import stripe

    from app.integrations.stripe import StripeGateway

    class Sessions:
        async def expire_async(self, session_id):
            if failure == "invalid":
                raise stripe.InvalidRequestError("secret-sentinel", "session")
            raise stripe.APIConnectionError("secret-sentinel")

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=Sessions()))
    )
    with pytest.raises(AppError) as exc:
        await gateway.expire_session("cs_close")
    assert (exc.value.status, exc.value.code) == (status, code)
    assert "secret-sentinel" not in str(exc.value)


@pytest.mark.parametrize("period,interval", [("month", "month"), ("year", "year")])
def test_recurring_link_interval_validation(period, interval):
    from copy import deepcopy

    from app.models import Plan
    from app.services.payment_link_service import validate_link

    plan = Plan(code="starter", monthly_price=599, yearly_price=5990)
    price = {
        "id": "price_1",
        "type": "recurring",
        "active": True,
        "unit_amount": 2000,
        "currency": "usd",
        "recurring": {"interval": interval, "interval_count": 1},
    }
    found = {
        "id": "plink_1",
        "url": URL,
        "active": True,
        "livemode": False,
        "line_items": {"data": [{"quantity": 1, "price": price}], "has_more": False},
    }
    assert validate_link(found, plan, period)["stripe_price_id"] == "price_1"
    for change in (
        "one_time",
        "interval_count",
        "wrong_interval",
        "quantity",
        "adjustable",
        "multiple",
    ):
        invalid = deepcopy(found)
        item = invalid["line_items"]["data"][0]
        if change == "one_time":
            item["price"]["type"] = "one_time"
        elif change == "interval_count":
            item["price"]["recurring"]["interval_count"] = 2
        elif change == "wrong_interval":
            item["price"]["recurring"]["interval"] = "year" if period == "month" else "month"
        elif change == "quantity":
            item["quantity"] = 2
        elif change == "adjustable":
            item["adjustable_quantity"] = {"enabled": True}
        else:
            invalid["line_items"]["data"].append(deepcopy(item))
        with pytest.raises(AppError):
            validate_link(invalid, plan, period)
    found["livemode"] = True
    price.update(currency="thb", unit_amount=59900 if period == "month" else 599000)
    assert validate_link(found, plan, period)["livemode"]
    price["unit_amount"] -= 100
    with pytest.raises(AppError) as exc:
        validate_link(found, plan, period)
    assert exc.value.code == "payment_link_amount_mismatch"


async def test_checkout_gateway_sets_subscription_mode_and_stable_key():
    import stripe

    from app.integrations.stripe import StripeGateway

    class Sessions:
        async def create_async(self, params, options):
            assert params["mode"] == "subscription"
            assert params["customer"] == "cus_tenant"
            assert params["line_items"] == [{"price": "price_month", "quantity": 1}]
            assert params["client_reference_id"] == "attempt_1"
            assert params["subscription_data"]["metadata"] == {"reference": "attempt_1"}
            assert params["expires_at"] == 1800000000
            assert (
                params["success_url"]
                == "https://test/billing/return?session_id={CHECKOUT_SESSION_ID}"
            )
            assert options["idempotency_key"] == "checkout_1"
            return stripe.StripeObject.construct_from({"id": "cs_1"}, None)

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=Sessions()))
    )
    result = await gateway.create_checkout(
        customer_id="cus_tenant",
        price_id="price_month",
        reference="attempt_1",
        expires_at=1800000000,
        success_url="https://test/billing/return?session_id={CHECKOUT_SESSION_ID}",
        cancel_url="https://test/plans",
        idempotency_key="checkout_1",
    )
    assert result["id"] == "cs_1"


@pytest.mark.parametrize("reference", ["attempt_1", "not_found"])
async def test_checkout_search_filters_real_sdk_sessions(reference):
    import stripe

    from app.integrations.stripe import StripeGateway

    class Page:
        def auto_paging_iter(self):
            async def items():
                for values in (
                    {"id": "cs_other", "client_reference_id": "other_attempt"},
                    {"id": "cs_original", "client_reference_id": "attempt_1"},
                    {"id": "cs_without_reference"},
                ):
                    yield stripe.checkout.Session.construct_from(values, None)

            return items()

    class Sessions:
        async def list_async(self, params):
            assert params == {"customer": "cus_tenant", "limit": 100}
            return Page()

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=Sessions()))
    )
    try:
        result = await gateway.find_checkout_sessions("cus_tenant", reference)
    finally:
        await gateway.close()
    assert result == (
        [{"id": "cs_original", "client_reference_id": "attempt_1"}]
        if reference == "attempt_1"
        else []
    )


async def test_portal_configuration_requires_period_end_cancellation():
    from copy import deepcopy

    from app.services.payment_link_service import portal_readiness

    configuration = {
        "id": "bpc_default",
        "active": True,
        "is_default": True,
        "livemode": False,
        "features": {
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            "subscription_update": {"enabled": False},
            "subscription_cancel": {
                "enabled": True,
                "mode": "at_period_end",
                "proration_behavior": "none",
            },
        },
    }

    class Gateway:
        async def retrieve_portal_configuration(self):
            return deepcopy(configuration)

    gateway = Gateway()
    assert (await portal_readiness(gateway))["ready"]
    for mode in ("immediately", "at_period_end"):
        configuration["features"]["subscription_cancel"]["mode"] = mode
        configuration["features"]["subscription_update"]["enabled"] = mode == "at_period_end"
        assert not (await portal_readiness(gateway))["ready"]
    assert not (await portal_readiness(None))["ready"]


async def test_invoice_and_subscription_read_every_paged_object():
    from unittest.mock import AsyncMock

    import stripe

    from app.integrations.stripe import StripeGateway

    def obj(**values):
        return stripe.StripeObject.construct_from(values, None)

    class Page:
        def __init__(self, *values):
            self.values = values

        def auto_paging_iter(self):
            async def items():
                for value in self.values:
                    yield value

            return items()

    lines = AsyncMock(return_value=Page(obj(id="il_1"), obj(id="il_later")))
    payments = AsyncMock(return_value=Page(obj(id="ip_1"), obj(id="ip_later")))
    items = AsyncMock(return_value=Page(obj(id="si_1"), obj(id="si_later")))
    invoices = AsyncMock(return_value=Page(obj(id="in_1"), obj(id="in_later")))
    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(
        v1=SimpleNamespace(
            invoices=SimpleNamespace(
                retrieve_async=AsyncMock(
                    return_value=obj(id="in_1", lines={"data": [], "has_more": True})
                ),
                line_items=SimpleNamespace(list_async=lines),
                list_async=invoices,
            ),
            invoice_payments=SimpleNamespace(list_async=payments),
            subscriptions=SimpleNamespace(retrieve_async=AsyncMock(return_value=obj(id="sub_1"))),
            subscription_items=SimpleNamespace(list_async=items),
        )
    )
    invoice = await gateway.retrieve_invoice("in_1")
    subscription = await gateway.retrieve_subscription("sub_1")
    assert [row["id"] for row in invoice["lines"]["data"]] == ["il_1", "il_later"]
    assert [row["id"] for row in invoice["payments"]["data"]] == ["ip_1", "ip_later"]
    assert [row["id"] for row in subscription["items"]["data"]] == ["si_1", "si_later"]
    assert (
        not invoice["lines"]["has_more"]
        and not invoice["payments"]["has_more"]
        and not subscription["items"]["has_more"]
    )
    assert [row["id"] for row in await gateway.list_invoices("sub_1")] == ["in_1", "in_later"]
    lines.assert_awaited_once_with("in_1", {"limit": 100})
    payments.assert_awaited_once_with({"invoice": "in_1", "limit": 100})
    items.assert_awaited_once_with({"subscription": "sub_1", "limit": 100})


async def test_price_retrieval_uses_original_price_id():
    import stripe

    from app.integrations.stripe import StripeGateway

    class Prices:
        async def retrieve_async(self, price_id):
            assert price_id == "price_original"
            return stripe.StripeObject.construct_from({"id": price_id, "active": True}, None)

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(v1=SimpleNamespace(prices=Prices()))
    assert await gateway.retrieve_price("price_original") == {
        "id": "price_original",
        "active": True,
    }


async def test_unavailable_is_sanitized():
    import stripe

    from app.integrations.stripe import StripeGateway

    class Links:
        async def list_async(self, params):
            raise stripe.APIConnectionError("secret-sentinel")

    gateway = StripeGateway("sk_test_placeholder")
    gateway.client = SimpleNamespace(v1=SimpleNamespace(payment_links=Links()))
    with pytest.raises(AppError) as exc:
        await gateway.find_link(URL)
    assert (exc.value.status, exc.value.code) == (503, "payments_unavailable")
    assert "secret-sentinel" not in str(exc.value)
