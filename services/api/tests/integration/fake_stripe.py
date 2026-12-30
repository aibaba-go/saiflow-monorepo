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
        self.customers = {}
        self.subscriptions = {}
        self.invoices = {}
        self.intents = {}
        self.portal_sessions = {}
        self.requests = []
        self.idempotent = {}
        self.lose_checkout_response = False
        self.portal_config = {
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

    def add_link(
        self, url=TEST_URL, *, amount=2000, currency="usd", livemode=False, period="month"
    ):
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
                        "price": {
                            "id": "price_" + period,
                            "active": True,
                            "type": "recurring",
                            "recurring": {"interval": period, "interval_count": 1},
                            "unit_amount": amount,
                            "currency": currency,
                        },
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

    async def create_customer(self, tenant_id, *, idempotency_key):
        if self.fail_with:
            raise self.fail_with
        self.requests.append(("create_customer", tenant_id, idempotency_key))
        if idempotency_key not in self.idempotent:
            customer_id = "cus_" + str(len(self.customers) + 1)
            self.customers[customer_id] = {
                "id": customer_id,
                "livemode": self.portal_config["livemode"],
                "metadata": {"tenant_id": str(tenant_id)},
            }
            self.idempotent[idempotency_key] = self.customers[customer_id]
        return deepcopy(self.idempotent[idempotency_key])

    async def create_checkout(self, **request):
        if self.fail_with:
            raise self.fail_with
        self.requests.append(("create_checkout", deepcopy(request)))
        key = request["idempotency_key"]
        if key not in self.idempotent:
            session_id = "cs_" + str(len(self.sessions) + 1)
            self.sessions[session_id] = {
                "id": session_id,
                "mode": "subscription",
                "customer": request["customer_id"],
                "client_reference_id": request["reference"],
                "livemode": self.portal_config["livemode"],
                "status": "open",
                "payment_status": "unpaid",
                "subscription": None,
                "expires_at": request["expires_at"],
                "url": "https://checkout.stripe.com/c/pay/" + session_id,
            }
            self.idempotent[key] = self.sessions[session_id]
        if self.lose_checkout_response:
            self.lose_checkout_response = False
            raise AppError(503, "payments_unavailable", "payments.unavailable")
        return deepcopy(self.idempotent[key])

    async def find_checkout_sessions(self, customer_id, reference):
        if self.fail_with:
            raise self.fail_with
        return [
            deepcopy(session)
            for session in self.sessions.values()
            if session.get("customer") == customer_id
            and session.get("client_reference_id") == reference
            and session["id"] not in self.hidden_sessions
        ]

    async def retrieve_price(self, price_id):
        if self.fail_with:
            raise self.fail_with
        for link in self.links.values():
            for item in link["line_items"]["data"]:
                if item["price"]["id"] == price_id:
                    return {**deepcopy(item["price"]), "livemode": link["livemode"]}
        raise AppError(404, "not_found", "error.not_found")

    async def retrieve_subscription(self, subscription_id):
        if self.fail_with:
            raise self.fail_with
        return deepcopy(self.subscriptions[subscription_id])

    async def retrieve_invoice(self, invoice_id):
        if self.fail_with:
            raise self.fail_with
        return deepcopy(self.invoices[invoice_id])

    async def list_invoices(self, subscription_id):
        if self.fail_with:
            raise self.fail_with
        return [
            deepcopy(invoice)
            for invoice in self.invoices.values()
            if invoice.get("parent", {}).get("subscription_details", {}).get("subscription")
            == subscription_id
        ]

    async def retrieve_payment_intent(self, intent_id):
        if self.fail_with:
            raise self.fail_with
        return deepcopy(self.intents[intent_id])

    async def cancel_unpaid_subscription(self, subscription_id):
        if self.fail_with:
            raise self.fail_with
        self.requests.append(("cancel_unpaid_subscription", subscription_id))
        self.subscriptions[subscription_id]["status"] = "canceled"
        return deepcopy(self.subscriptions[subscription_id])

    async def retrieve_portal_configuration(self):
        if self.fail_with:
            raise self.fail_with
        return deepcopy(self.portal_config)

    async def create_portal(self, **request):
        if self.fail_with:
            raise self.fail_with
        self.requests.append(("create_portal", deepcopy(request)))
        portal_id = "bps_" + str(len(self.portal_sessions) + 1)
        self.portal_sessions[portal_id] = {
            "id": portal_id,
            "url": "https://billing.stripe.com/p/session/" + portal_id,
        }
        return deepcopy(self.portal_sessions[portal_id])

    def verify_event(self, payload, signature, secret):
        return StripeGateway.verify_event(self, payload, signature, secret)

    async def close(self):
        pass


async def create_legacy_payment(owner, org, *, plan_code="starter", period="month"):
    import secrets

    from sqlalchemy import text

    from app.models import PaymentOrder
    from app.services.audit_service import record
    from app.services.organization_service import Actor
    from app.services.payment_order_service import serialize

    async with owner.app.state.sessionmaker() as db:
        user_id = await db.scalar(
            text(
                "select user_id from memberships where tenant_id=:t and is_owner "
                "union all select owner_user_id from tenants where id=:t and kind='personal'"
            ),
            {"t": org},
        )
        order = PaymentOrder(
            reference=secrets.token_urlsafe(24),
            tenant_id=org,
            applicant_user_id=user_id,
            plan_code=plan_code,
            period=period,
            link_id="plink_1",
            link_url=TEST_URL,
            amount=2000,
            currency="usd",
            livemode=False,
            billing_mode="one_time",
        )
        db.add(order)
        await db.flush()
        await record(
            db, Actor("user", user_id).event("payment_order.create", "payment_order", order.id)
        )
        await db.commit()
        return await serialize(db, order), order.reference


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
