"""Payment providers. The server creates an order, the browser pays it in the provider's own checkout (card / UPI /
netbanking details never touch Aasha), and the payment is confirmed server-side: by the signed checkout callback
and, authoritatively, by the provider's signed webhook. Both paths are idempotent.

* razorpay: Orders API + Checkout.js + webhooks (https://razorpay.com/docs/payments/server-integration/)
* demo:     simulated checkout for development and demos; refused outside development
"""
from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class ProviderError(Exception):
    pass


@dataclass(frozen=True)
class PaymentInfo:
    payment_id: str
    order_id: str | None
    status: str            # captured | authorized | failed | refunded
    amount_paise: int
    method: str | None
    international: bool
    error: str | None = None


class Provider(Protocol):
    name: str
    mode: str                      # demo | test | live: a ledger only ever shows one mode's money
    public_key: str | None
    webhooks: bool

    async def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str: ...
    def verify_checkout(self, order_id: str, payment_id: str, signature: str) -> bool: ...
    def verify_webhook(self, body: bytes, signature: str) -> bool: ...
    async def fetch_payment(self, payment_id: str) -> PaymentInfo: ...
    async def capture(self, payment_id: str, amount_paise: int) -> PaymentInfo: ...
    async def refund(self, payment_id: str, amount_paise: int, reason: str) -> None: ...


def _hmac(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def payment_from_entity(p: dict[str, Any]) -> PaymentInfo:
    return PaymentInfo(payment_id=p["id"], order_id=p.get("order_id"), status=p.get("status", ""),
                       amount_paise=int(p.get("amount", 0)), method=p.get("method"),
                       international=bool(p.get("international")),
                       error=p.get("error_description") or p.get("error_reason"))


class Razorpay:
    name = "razorpay"
    API = "https://api.razorpay.com/v1"

    def __init__(self, key_id: str, key_secret: str, webhook_secret: str | None, timeout_s: float = 15) -> None:
        if not (key_id and key_secret):
            raise ValueError("FUNDS_PROVIDER=razorpay needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET")
        if not key_id.startswith(("rzp_test_", "rzp_live_")):
            raise ValueError("RAZORPAY_KEY_ID should start with rzp_test_ or rzp_live_")
        self.mode = "test" if key_id.startswith("rzp_test_") else "live"
        # Live money needs the webhook (it confirms payments even if the donor closes the browser). In test mode on a
        # laptop the webhook can't reach us; payments are still confirmed by the server asking Razorpay directly.
        if self.mode == "live" and not webhook_secret:
            raise ValueError("live Razorpay keys need RAZORPAY_WEBHOOK_SECRET")
        self.webhooks = bool(webhook_secret)
        self.public_key = key_id
        self._secret, self._webhook_secret = key_secret, webhook_secret or ""
        self._http = httpx.AsyncClient(base_url=self.API, auth=(key_id, key_secret), timeout=timeout_s)

    async def _call(self, method: str, path: str, **kw) -> dict[str, Any]:
        try:
            r = await self._http.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise ProviderError(f"payment provider unreachable: {exc}") from exc
        if r.status_code >= 400:
            detail = r.json().get("error", {}).get("description", r.text) if r.content else r.reason_phrase
            raise ProviderError(f"payment provider error {r.status_code}: {detail}")
        return r.json()

    async def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str:
        order = await self._call("POST", "/orders", json={"amount": amount_paise, "currency": "INR",
                                                          "receipt": receipt[:40], "notes": notes})
        return order["id"]

    def verify_checkout(self, order_id: str, payment_id: str, signature: str) -> bool:
        return hmac.compare_digest(_hmac(self._secret, f"{order_id}|{payment_id}".encode()), signature or "")

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        return self.webhooks and hmac.compare_digest(_hmac(self._webhook_secret, body), signature or "")

    async def fetch_payment(self, payment_id: str) -> PaymentInfo:
        return payment_from_entity(await self._call("GET", f"/payments/{payment_id}"))

    async def capture(self, payment_id: str, amount_paise: int) -> PaymentInfo:
        return payment_from_entity(await self._call("POST", f"/payments/{payment_id}/capture",
                                                    json={"amount": amount_paise, "currency": "INR"}))

    async def refund(self, payment_id: str, amount_paise: int, reason: str) -> None:
        await self._call("POST", f"/payments/{payment_id}/refund",
                         json={"amount": amount_paise, "notes": {"reason": reason[:250]}})


class Demo:
    """Simulated payments: an order id is issued and the demo checkout "pays" it. No money moves."""
    name = "demo"
    mode = "demo"
    public_key = None
    webhooks = False

    def __init__(self) -> None:
        self.payments: dict[str, PaymentInfo] = {}

    async def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str:
        return f"demo_order_{uuid.uuid4().hex[:16]}"

    def pay(self, order_id: str, amount_paise: int, method: str = "upi") -> PaymentInfo:
        info = PaymentInfo(payment_id=f"demo_pay_{uuid.uuid4().hex[:16]}", order_id=order_id, status="captured",
                           amount_paise=amount_paise, method=method, international=False)
        self.payments[info.payment_id] = info
        return info

    def verify_checkout(self, order_id: str, payment_id: str, signature: str) -> bool:
        return payment_id in self.payments and self.payments[payment_id].order_id == order_id

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        return False   # the demo provider sends no webhooks

    async def fetch_payment(self, payment_id: str) -> PaymentInfo:
        if payment_id not in self.payments:
            raise ProviderError("unknown demo payment")
        return self.payments[payment_id]

    async def capture(self, payment_id: str, amount_paise: int) -> PaymentInfo:
        return await self.fetch_payment(payment_id)

    async def refund(self, payment_id: str, amount_paise: int, reason: str) -> None:
        return None
