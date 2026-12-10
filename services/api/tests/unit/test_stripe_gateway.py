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
