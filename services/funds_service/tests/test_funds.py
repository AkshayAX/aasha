"""Donations (demo + Razorpay flows), the FCRA rule, the append-only ledger and admin spending."""
import hashlib
import hmac
import json
from datetime import date, timedelta

import pytest

from app import main
from app.providers import PaymentInfo, Razorpay

DONOR = {"amount_rupees": 500, "name": "Kavya  Rao", "email": "Kavya@Example.org", "show_name": True,
         "indian_declaration": True}


async def donate(client, **over):
    r = await client.post("/api/funds/donations", json=DONOR | over)
    assert r.status_code == 201, r.text
    return r.json()


async def test_demo_donation_appears_in_the_public_ledger(client):
    order = await donate(client)
    assert order["provider"] == "demo" and order["amount_paise"] == 50000
    assert order["receipt_number"].startswith("AASHA-D-")
    before = (await client.get("/api/funds/ledger")).json()
    assert before["totals"]["received"] == 0            # not counted until the payment is confirmed

    receipt = (await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")).json()
    assert receipt["status"] == "paid" and receipt["amount"] == 500 and receipt["name"] == "Kavya Rao"
    assert receipt["org"]["tax_deductible"] is False     # no 80G until an entity is registered

    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["totals"] == {"received": 500, "spent": 0, "balance": 500, "donations": 1, "donors": 1,
                                "expenses": 0}
    assert ledger["donations"][0]["name"] == "Kavya Rao"
    assert "example.org" not in json.dumps(ledger)     # donor emails are never public


async def test_anonymous_donors_stay_anonymous(client):
    order = await donate(client, show_name=False)
    await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")
    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["donations"][0]["name"] is None and "Kavya" not in json.dumps(ledger)
    assert "Anonymous" in (await client.get("/api/funds/ledger.csv")).text


@pytest.mark.parametrize("over, message", [
    ({"indian_declaration": False}, "Indian"),
    ({"amount_rupees": 5}, "₹10"),
    ({"amount_rupees": 200_000}, "₹10"),
    ({"email": "not-an-email"}, "email"),
])
async def test_invalid_donations_are_refused(client, over, message):
    r = await client.post("/api/funds/donations", json=DONOR | over)
    assert r.status_code == 422 and message in r.text


async def test_paying_twice_does_not_double_count(client):
    order = await donate(client)
    assert (await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")).status_code == 200
    assert (await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")).status_code == 404
    assert (await client.get("/api/funds/ledger")).json()["totals"]["donations"] == 1


# ---------------------------------------------------------------- Razorpay
class FakeRazorpay(Razorpay):
    """Real signature checks, fake HTTP: what the provider says about each payment is set by the test."""
    def __init__(self, key_id="rzp_test_key", webhook_secret="hook_secret"):
        super().__init__(key_id, "test_secret", webhook_secret)
        self.payments: dict[str, PaymentInfo] = {}
        self.refunds: list[str] = []
        self.orders = 0

    async def create_order(self, amount_paise, receipt, notes):
        self.orders += 1
        return f"order_{self.orders}"

    async def fetch_payment(self, payment_id):
        return self.payments[payment_id]

    async def capture(self, payment_id, amount_paise):
        self.payments[payment_id] = PaymentInfo(**(self.payments[payment_id].__dict__ | {"status": "captured"}))
        return self.payments[payment_id]

    async def refund(self, payment_id, amount_paise, reason):
        self.refunds.append(payment_id)


def sign(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


@pytest.fixture
def razorpay(monkeypatch):
    fake = FakeRazorpay()
    monkeypatch.setattr(main, "provider", fake)
    return fake


def payment(order_id, status="captured", international=False, amount=50000, pid="pay_1"):
    return PaymentInfo(payment_id=pid, order_id=order_id, status=status, amount_paise=amount, method="upi",
                       international=international)


async def test_checkout_callback_needs_a_valid_signature(client, razorpay):
    order = await donate(client)
    razorpay.payments["pay_1"] = payment(order["order_id"])
    bad = await client.post(f"/api/funds/donations/{order['donation_id']}/checkout",
                            json={"payment_id": "pay_1", "order_id": order["order_id"], "signature": "forged"})
    assert bad.status_code == 400
    good = await client.post(f"/api/funds/donations/{order['donation_id']}/checkout", json={
        "payment_id": "pay_1", "order_id": order["order_id"],
        "signature": sign("test_secret", f"{order['order_id']}|pay_1".encode())})
    assert good.json()["status"] == "paid" and good.json()["method"] == "upi"


async def test_authorized_payments_are_captured_and_amount_mismatches_fail(client, razorpay):
    order = await donate(client)
    razorpay.payments["pay_1"] = payment(order["order_id"], status="authorized")
    body = {"payment_id": "pay_1", "order_id": order["order_id"],
            "signature": sign("test_secret", f"{order['order_id']}|pay_1".encode())}
    assert (await client.post(f"/api/funds/donations/{order['donation_id']}/checkout", json=body)).json()[
        "status"] == "paid"
    other = await donate(client)
    razorpay.payments["pay_2"] = payment(other["order_id"], amount=100, pid="pay_2")
    body = {"payment_id": "pay_2", "order_id": other["order_id"],
            "signature": sign("test_secret", f"{other['order_id']}|pay_2".encode())}
    r = (await client.post(f"/api/funds/donations/{other['donation_id']}/checkout", json=body)).json()
    assert r["status"] == "failed" and "Amount" in r["failure_reason"]


async def test_foreign_payments_are_refunded(client, razorpay):
    order = await donate(client)
    razorpay.payments["pay_1"] = payment(order["order_id"], international=True)
    body = {"payment_id": "pay_1", "order_id": order["order_id"],
            "signature": sign("test_secret", f"{order['order_id']}|pay_1".encode())}
    r = (await client.post(f"/api/funds/donations/{order['donation_id']}/checkout", json=body)).json()
    assert r["status"] == "refunded" and "FCRA" in r["failure_reason"] and razorpay.refunds == ["pay_1"]
    assert (await client.get("/api/funds/ledger")).json()["totals"]["received"] == 0


def webhook(order_id, event="payment.captured", **entity):
    return {"event": event, "created_at": 1765500000, "payload": {"payment": {"entity": {
        "id": "pay_1", "order_id": order_id, "status": "captured", "amount": 50000, "method": "card",
        "international": False} | entity}}}


async def test_webhooks_are_verified_and_processed_once(client, razorpay):
    order = await donate(client)
    body = json.dumps(webhook(order["order_id"])).encode()
    headers = {"x-razorpay-signature": sign("hook_secret", body), "x-razorpay-event-id": "evt_1",
               "content-type": "application/json"}
    assert (await client.post("/api/funds/webhooks/razorpay", content=body,
                              headers=headers | {"x-razorpay-signature": "forged"})).status_code == 400
    assert (await client.post("/api/funds/webhooks/razorpay", content=body, headers=headers)).json() == {
        "status": "ok"}
    assert (await client.post("/api/funds/webhooks/razorpay", content=body, headers=headers)).json() == {
        "status": "duplicate"}
    assert (await client.get(f"/api/funds/donations/{order['donation_id']}")).json()["status"] == "paid"
    assert (await client.get("/api/funds/ledger")).json()["totals"]["donations"] == 1

    refund = json.dumps(webhook(order["order_id"], event="refund.processed")).encode()
    await client.post("/api/funds/webhooks/razorpay", content=refund, headers=headers | {
        "x-razorpay-event-id": "evt_2", "x-razorpay-signature": sign("hook_secret", refund)})
    assert (await client.get("/api/funds/ledger")).json()["totals"]["received"] == 0


# ---------------------------------------------------------------- spending
async def test_spending_is_admin_only_append_only_and_public(client, admin, citizen):
    entry = {"spent_on": str(date.today()), "category": "hosting", "description": "Cloud server, December",
             "payee": "Example Cloud", "amount_rupees": 1499.5, "proof_url": "https://example.org/invoice.pdf"}
    assert (await client.post("/api/funds/admin/spending", json=entry)).status_code == 401
    assert (await client.post("/api/funds/admin/spending", json=entry, headers=citizen)).status_code == 403
    r = await client.post("/api/funds/admin/spending", json=entry, headers=admin)
    assert r.status_code == 201
    future = entry | {"spent_on": str(date.today() + timedelta(days=2))}
    assert (await client.post("/api/funds/admin/spending", json=future, headers=admin)).status_code == 422
    insecure = entry | {"proof_url": "http://example.org/x"}
    assert (await client.post("/api/funds/admin/spending", json=insecure, headers=admin)).status_code == 422

    order = await donate(client, amount_rupees=2000)
    await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")
    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["totals"]["spent"] == 1499.5 and ledger["totals"]["balance"] == 500.5
    assert ledger["spending"][0]["proof_url"] == "https://example.org/invoice.pdf"

    entry_id = r.json()["id"]
    assert (await client.post(f"/api/funds/admin/spending/{entry_id}/void", json={"reason": "x"},
                              headers=admin)).status_code == 422          # a reason is required
    v = await client.post(f"/api/funds/admin/spending/{entry_id}/void", json={"reason": "Duplicate entry"},
                          headers=admin)
    assert v.status_code == 200
    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["totals"]["spent"] == 0
    assert ledger["spending"][0]["voided"] and ledger["spending"][0]["void_reason"] == "Duplicate entry"
    assert "voided: Duplicate entry" in (await client.get("/api/funds/ledger.csv")).text


async def test_admins_see_donor_details(client, admin):
    order = await donate(client)
    await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")
    rows = (await client.get("/api/funds/admin/donations", headers=admin)).json()["items"]
    assert rows[0]["email"] == "kavya@example.org" and rows[0]["status"] == "paid"


def test_razorpay_mode_comes_from_the_key_and_live_needs_webhooks():
    assert Razorpay("rzp_test_abc", "s", None).mode == "test"
    assert Razorpay("rzp_test_abc", "s", None).webhooks is False
    assert Razorpay("rzp_live_abc", "s", "w").mode == "live"
    with pytest.raises(ValueError, match="WEBHOOK"):
        Razorpay("rzp_live_abc", "s", None)
    with pytest.raises(ValueError, match="rzp_test_"):
        Razorpay("abc", "s", None)


async def test_test_mode_without_webhooks_still_confirms_payments(client, monkeypatch):
    fake = FakeRazorpay(webhook_secret=None)
    monkeypatch.setattr(main, "provider", fake)
    assert (await client.get("/api/funds/config")).json()["mode"] == "test"
    order = await donate(client)
    fake.payments["pay_1"] = payment(order["order_id"])
    r = await client.post(f"/api/funds/donations/{order['donation_id']}/checkout", json={
        "payment_id": "pay_1", "order_id": order["order_id"],
        "signature": sign("test_secret", f"{order['order_id']}|pay_1".encode())})
    assert r.json()["status"] == "paid"
    assert (await client.post("/api/funds/webhooks/razorpay", content=b"{}")).status_code == 503


async def test_demo_test_and_live_money_never_share_a_ledger(client, admin, monkeypatch):
    demo_order = await donate(client)                                       # demo provider (default)
    await client.post(f"/api/funds/donations/{demo_order['donation_id']}/demo-pay")
    await client.post("/api/funds/admin/spending", headers=admin, json={
        "spent_on": str(date.today()), "category": "hosting", "description": "Pretend server", "payee": "Nobody",
        "amount_rupees": 100})
    assert (await client.get("/api/funds/ledger")).json()["totals"]["received"] == 500

    live = FakeRazorpay(key_id="rzp_live_key")
    monkeypatch.setattr(main, "provider", live)
    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["mode"] == "live" and ledger["totals"] == {
        "received": 0, "spent": 0, "balance": 0, "donations": 0, "donors": 0, "expenses": 0}
    assert ledger["spending"] == [] and "Pretend" not in (await client.get("/api/funds/ledger.csv")).text


async def test_ledger_entries_page_by_cursor_and_totals_cover_everything(client, admin):
    for amount in range(100, 2600, 100):  # 25 paid donations: more than the ledger's first page
        order = await donate(client, amount_rupees=amount)
        await client.post(f"/api/funds/donations/{order['donation_id']}/demo-pay")
    ledger = (await client.get("/api/funds/ledger")).json()
    assert ledger["totals"]["donations"] == 25 and ledger["totals"]["received"] == sum(range(100, 2600, 100))
    assert ledger["totals"]["donors"] == 1  # same email, any case
    assert len(ledger["donations"]) == 20 and ledger["donations_next_cursor"]
    receipts = [d["receipt_number"] for d in ledger["donations"]]
    cursor = ledger["donations_next_cursor"]
    while cursor:
        page = (await client.get("/api/funds/ledger/donations", params={"cursor": cursor, "limit": 2})).json()
        receipts += [d["receipt_number"] for d in page["items"]]
        cursor = page["next_cursor"]
    assert len(receipts) == len(set(receipts)) == 25

    first = (await client.get("/api/funds/admin/donations", params={"limit": 10}, headers=admin)).json()
    second = (await client.get("/api/funds/admin/donations", params={"limit": 10, "cursor": first["next_cursor"]},
                               headers=admin)).json()
    assert not {d["id"] for d in first["items"]} & {d["id"] for d in second["items"]}
    assert (await client.get("/api/funds/ledger/donations", params={"cursor": "junk"})).status_code == 400

    csv_text = (await client.get("/api/funds/ledger.csv")).text  # streamed
    assert csv_text.count("\n") == 26  # header + 25 donations
