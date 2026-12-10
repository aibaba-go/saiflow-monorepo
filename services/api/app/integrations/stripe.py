from urllib.parse import urlsplit

import stripe

from app.errors import AppError


def unavailable() -> AppError:
    return AppError(503, "payments_unavailable", "payments.unavailable")


class StripeGateway:
    def __init__(self, secret_key: str):
        self.http = stripe.HTTPXClient(timeout=10)
        self.client = stripe.StripeClient(secret_key, http_client=self.http, max_network_retries=1)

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
