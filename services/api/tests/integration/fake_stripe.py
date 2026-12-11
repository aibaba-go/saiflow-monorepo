from copy import deepcopy

from pydantic import SecretStr

from app.errors import AppError
from app.integrations.stripe import StripeGateway

TEST_URL = "https://buy.stripe.com/4gMdR99prgJd2cx0h0aVa01"


class FakeStripeGateway:
    def __init__(self):
        self.links = {}
        self.sessions = {}
        self.fail_with = None
        self.expired = []
        self.expire_failures = {}
        self.retrieve_failures = {}
        self.hidden_sessions = set()
        self.before_expire = None
        self.after_expire = None

    def add_link(self, url=TEST_URL, *, amount=2000, currency="usd", livemode=False):
        link = {
            "id": "plink_" + str(len(self.links) + 1),
            "url": url,
            "active": True,
            "livemode": livemode,
            "after_completion": {"type": "hosted_confirmation"},
            "line_items": {
                "has_more": False,
                "data": [
                    {
                        "quantity": 1,
                        "adjustable_quantity": {"enabled": False},
                        "price": {"type": "one_time", "unit_amount": amount, "currency": currency},
                    }
                ],
            },
        }
        self.links[url] = link
        return link

    async def find_link(self, url):
        if self.fail_with:
            raise self.fail_with
        if url not in self.links:
            raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])
        return deepcopy(self.links[url])

    async def expire_session(self, session_id):
        if self.before_expire:
            await self.before_expire(session_id)
        if self.fail_with:
            raise self.fail_with
        if session_id in self.expire_failures:
            raise self.expire_failures[session_id]
        self.sessions[session_id]["status"] = "expired"
        self.expired.append(session_id)
        if self.after_expire:
            await self.after_expire(session_id)
        return deepcopy(self.sessions[session_id])

    async def retrieve_session(self, session_id):
        if session_id in self.retrieve_failures:
            raise self.retrieve_failures[session_id]
        if self.fail_with:
            raise self.fail_with
        if session_id not in self.sessions:
            raise AppError(404, "not_found", "error.not_found")
        return deepcopy(self.sessions[session_id])

    async def find_sessions(self, reference, link_id):
        if self.fail_with:
            raise self.fail_with
        return [
            deepcopy(s)
            for s in self.sessions.values()
            if s.get("client_reference_id") == reference
            and s.get("payment_link") == link_id
            and s["id"] not in self.hidden_sessions
        ]

    def verify_event(self, payload, signature, secret):
        return StripeGateway.verify_event(self, payload, signature, secret)

    async def close(self):
        pass


def install_stripe(api):
    fake = FakeStripeGateway()
    fake.add_link()
    api.app.state.settings = api.app.state.settings.model_copy(
        update={
            "stripe_secret_key": SecretStr("sk_test_placeholder"),
            "stripe_webhook_secret": SecretStr("whsec_test"),
            "web_pc_origin": "https://test",
        }
    )
    api.app.state.stripe_gateway = fake
    return fake
