from urllib.parse import urlsplit

import stripe

from app.errors import AppError


def unavailable() -> AppError:
    return AppError(503, "payments_unavailable", "payments.unavailable")


class StripeGateway:
    def __init__(self, secret_key: str):
        self.http = stripe.HTTPXClient(timeout=10)
        self.client = stripe.StripeClient(
            secret_key,
            http_client=self.http,
            max_network_retries=1,
            stripe_version="2026-08-26.dahlia",
        )

    async def close(self) -> None:
        await self.http.close_async()

    def verify_event(self, payload: bytes, signature: str, secret: str) -> dict:
        try:
            return stripe.Webhook.construct_event(payload, signature, secret).to_dict()
        except (ValueError, stripe.SignatureVerificationError):
            raise AppError(400, "payment_signature_invalid", "payments.signature_invalid") from None

    async def find_link(self, url: str) -> dict:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc != "buy.stripe.com"
            or parsed.query
            or parsed.fragment
        ):
            raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])
        try:
            links = await self.client.v1.payment_links.list_async({"limit": 100})
            async for link in links.auto_paging_iter():
                if link["url"] == url:
                    items = await self.client.v1.payment_links.line_items.list_async(
                        link["id"], {"limit": 2}
                    )
                    found = link.to_dict()
                    found["line_items"] = items.to_dict()
                    return found
        except stripe.InvalidRequestError:
            raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"]) from None
        except stripe.StripeError:
            raise unavailable() from None
        raise AppError(400, "payment_link_invalid", "payments.link_invalid", ["url"])

    async def retrieve_session(self, session_id: str) -> dict:
        try:
            result = await self.client.v1.checkout.sessions.retrieve_async(
                session_id, {"expand": ["line_items", "payment_intent.latest_charge"]}
            )
            return result.to_dict()
        except stripe.InvalidRequestError:
            raise AppError(404, "not_found", "error.not_found") from None
        except stripe.StripeError:
            raise unavailable() from None

    async def expire_session(self, session_id: str) -> dict:
        try:
            result = await self.client.v1.checkout.sessions.expire_async(session_id)
            return result.to_dict()
        except stripe.InvalidRequestError:
            raise AppError(
                409, "payment_cancel_unconfirmed", "payments.cancel_unconfirmed"
            ) from None
        except stripe.StripeError:
            raise unavailable() from None

    async def create_customer(self, tenant_id: int, *, idempotency_key: str) -> dict:
        try:
            result = await self.client.v1.customers.create_async(
                {"metadata": {"tenant_id": str(tenant_id)}}, {"idempotency_key": idempotency_key}
            )
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def create_checkout(
        self,
        *,
        customer_id: str,
        price_id: str,
        reference: str,
        expires_at: int,
        success_url: str,
        cancel_url: str,
        idempotency_key: str,
    ) -> dict:
        try:
            result = await self.client.v1.checkout.sessions.create_async(
                {
                    "mode": "subscription",
                    "customer": customer_id,
                    "client_reference_id": reference,
                    "line_items": [{"price": price_id, "quantity": 1}],
                    "subscription_data": {"metadata": {"reference": reference}},
                    "expires_at": expires_at,
                    "success_url": success_url,
                    "cancel_url": cancel_url,
                },
                {"idempotency_key": idempotency_key},
            )
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def find_checkout_sessions(self, customer_id: str, reference: str) -> list[dict]:
        try:
            page = await self.client.v1.checkout.sessions.list_async(
                {"customer": customer_id, "limit": 100}
            )
            return [
                s.to_dict()
                async for s in page.auto_paging_iter()
                if s.to_dict().get("client_reference_id") == reference
            ]
        except stripe.StripeError:
            raise unavailable() from None

    async def retrieve_subscription(self, subscription_id: str) -> dict:
        try:
            result = await self.client.v1.subscriptions.retrieve_async(subscription_id)
            found = result.to_dict()
            page = await self.client.v1.subscription_items.list_async(
                {"subscription": subscription_id, "limit": 100}
            )
            found["items"] = {
                "data": [item.to_dict() async for item in page.auto_paging_iter()],
                "has_more": False,
            }
            return found
        except stripe.StripeError:
            raise unavailable() from None

    async def retrieve_invoice(self, invoice_id: str) -> dict:
        try:
            result = await self.client.v1.invoices.retrieve_async(invoice_id)
            lines = await self.client.v1.invoices.line_items.list_async(invoice_id, {"limit": 100})
            payments = await self.client.v1.invoice_payments.list_async(
                {"invoice": invoice_id, "limit": 100}
            )
            found = result.to_dict()
            found["lines"] = {
                "data": [line.to_dict() async for line in lines.auto_paging_iter()],
                "has_more": False,
            }
            found["payments"] = {
                "data": [payment.to_dict() async for payment in payments.auto_paging_iter()],
                "has_more": False,
            }
            return found
        except stripe.StripeError:
            raise unavailable() from None

    async def list_invoices(self, subscription_id: str) -> list[dict]:
        try:
            page = await self.client.v1.invoices.list_async(
                {"subscription": subscription_id, "limit": 100}
            )
            return [invoice.to_dict() async for invoice in page.auto_paging_iter()]
        except stripe.StripeError:
            raise unavailable() from None

    async def retrieve_price(self, price_id: str) -> dict:
        try:
            result = await self.client.v1.prices.retrieve_async(price_id)
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def retrieve_payment_intent(self, intent_id: str) -> dict:
        try:
            result = await self.client.v1.payment_intents.retrieve_async(
                intent_id, {"expand": ["latest_charge"]}
            )
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def cancel_unpaid_subscription(self, subscription_id: str) -> dict:
        try:
            result = await self.client.v1.subscriptions.cancel_async(
                subscription_id, {"invoice_now": False, "prorate": False}
            )
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def retrieve_portal_configuration(self) -> dict:
        try:
            page = await self.client.v1.billing_portal.configurations.list_async(
                {"active": True, "is_default": True, "limit": 100}
            )
            found = [config.to_dict() async for config in page.auto_paging_iter()]
            return found[0] if len(found) == 1 else {}
        except stripe.StripeError:
            raise unavailable() from None

    async def create_portal(
        self, *, customer_id: str, configuration_id: str, return_url: str
    ) -> dict:
        try:
            result = await self.client.v1.billing_portal.sessions.create_async(
                {
                    "customer": customer_id,
                    "configuration": configuration_id,
                    "return_url": return_url,
                }
            )
            return result.to_dict()
        except stripe.StripeError:
            raise unavailable() from None

    async def find_sessions(self, reference: str, link_id: str) -> list[dict]:
        try:
            page = await self.client.v1.checkout.sessions.list_async(
                {
                    "payment_link": link_id,
                    "limit": 100,
                    "expand": ["data.payment_intent.latest_charge"],
                }
            )
            return [
                session.to_dict()
                async for session in page.auto_paging_iter()
                if session.to_dict().get("client_reference_id") == reference
            ]
        except stripe.StripeError:
            raise unavailable() from None
