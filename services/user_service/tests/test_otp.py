"""Login codes: random and hashed, limited tries, resend cooldown, per-phone / per-IP caps, delivery failures,
test numbers, and no fake providers outside development."""
import pytest
from sqlalchemy import update

from app import main, otp
from app.models import OtpSend


class FakeSms:
    """Stands in for SNS: records what would be sent."""
    name = "sns"

    def __init__(self, fail: bool = False):
        self.sent, self.fail = [], fail

    async def send(self, phone, code, ttl_minutes):
        if self.fail:
            raise otp.DeliveryError("Throttling")
        self.sent.append((phone, code))
        return otp.Sent("sns", message_id="msg-1")


@pytest.fixture
def sms(monkeypatch):
    fake = FakeSms()
    monkeypatch.setattr(main, "otp_sender", fake)
    monkeypatch.setattr(main.settings, "otp_resend_seconds", 0)
    return fake


async def _register(client, phone="9876543210", headers=None):
    return await client.post("/api/users/auth/register", headers=headers or {}, json={
        "phone": phone, "nickname": "ravi_rides", "real_name": "Ravi Kumar", "preferred_language": "kn"})


async def test_real_codes_are_random_hidden_and_work_once(client, sms):
    r = (await _register(client)).json()
    assert r["provider"] == "sns" and r["demo_code"] is None and r["masked_phone"] == "+91 98xxx xx210"
    assert r["expires_in"] == 600
    phone, code = sms.sent[0]
    assert phone == "+919876543210" and len(code) == 6 and code.isdigit()
    ok = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": code})
    assert ok.status_code == 200
    again = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": code})
    assert again.status_code == 400                      # used up


async def test_three_wrong_codes_burn_the_challenge(client, sms):
    await _register(client)
    code = sms.sent[0][1]
    wrong = "000000" if code != "000000" else "111111"
    r1 = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": wrong})
    assert r1.status_code == 400 and "2 tries left" in r1.text
    await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": wrong})
    r3 = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": wrong})
    assert r3.status_code == 429
    late = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": code})
    assert late.status_code == 400                       # even the right code is dead now


async def test_resend_cooldown_and_hourly_cap(client, sms, monkeypatch):
    monkeypatch.setattr(main.settings, "otp_resend_seconds", 30)
    assert (await _register(client)).status_code == 200
    r = await _register(client)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) <= 30
    monkeypatch.setattr(main.settings, "otp_resend_seconds", 0)
    for _ in range(main.settings.otp_per_phone_hour - 1):
        assert (await _register(client)).status_code == 200
    capped = await _register(client)
    assert capped.status_code == 429 and "an hour" in capped.text and len(sms.sent) == main.settings.otp_per_phone_hour


async def test_per_ip_cap_across_numbers(client, sms, monkeypatch):
    monkeypatch.setattr(main.settings, "otp_per_ip_hour", 3)
    ip = {"x-forwarded-for": "203.0.113.7"}
    for i in range(3):
        assert (await _register(client, phone=f"98765432{i:02d}", headers=ip)).status_code == 200
    assert (await _register(client, phone="9876543299", headers=ip)).status_code == 429
    other = {"x-forwarded-for": "198.51.100.1"}
    assert (await _register(client, phone="9876543299", headers=other)).status_code == 200


async def test_a_failed_sms_stores_nothing_and_is_logged(client, monkeypatch):
    monkeypatch.setattr(main, "otp_sender", FakeSms(fail=True))
    r = await _register(client)
    assert r.status_code == 503 and "couldn't send" in r.text
    assert (await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
            ).status_code == 400
    async with main.db.session_factory() as s:
        rows = (await s.execute(update(OtpSend).values(status=OtpSend.status).returning(
            OtpSend.status, OtpSend.error))).all()
    assert rows == [("failed", "Throttling")]


async def test_test_numbers_get_the_fixed_code_and_no_sms(client, sms, monkeypatch):
    monkeypatch.setattr(main.settings, "otp_test_numbers", "+919876543210")
    r = (await _register(client)).json()
    assert r["provider"] == "test" and sms.sent == []
    ok = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
    assert ok.status_code == 200


async def test_test_numbers_are_never_rate_limited(client, sms, monkeypatch):
    monkeypatch.setattr(main.settings, "otp_test_numbers", "+919876543210")
    monkeypatch.setattr(main.settings, "otp_resend_seconds", 30)
    await _register(client)
    signed_up = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
    assert signed_up.status_code == 200
    for _ in range(main.settings.otp_per_ip_hour + 5):  # past every per-phone and per-network cap
        r = await client.post("/api/users/auth/login", json={"phone": "9876543210"})
        assert r.status_code == 200, r.text
    ok = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
    assert ok.status_code == 200 and sms.sent == []
    # demo logins don't use up the network's budget for real numbers
    real = await client.post("/api/users/auth/register", json={"phone": "9123456780", "real_name": "Asha K",
                                                              "nickname": "asha_k", "preferred_language": "en"})
    assert real.status_code == 200, real.text


def test_fake_providers_are_refused_outside_development():
    with pytest.raises(RuntimeError, match="outside development"):
        otp.build_sender("mock", is_dev=False, region="ap-south-1", sender_id="AASHA", entity_id=None,
                         template_id=None, webotp_domain=None)


def test_sms_text_and_dlt_attributes():
    text = otp.message("482913", 10, "aasha.example.org")
    assert text.startswith("482913 is your Aasha verification code") and text.endswith("@aasha.example.org #482913")
    sender = otp.SnsSender("ap-south-1", "AASHA", "1101234567890", "1107000000000", None)
    assert sender.attributes["AWS.MM.SMS.EntityId"]["StringValue"] == "1101234567890"
    assert sender.attributes["AWS.SNS.SMS.SMSType"]["StringValue"] == "Transactional"


async def test_login_options_list_demo_numbers_only_in_development(client, monkeypatch):
    monkeypatch.setattr(main.settings, "otp_test_numbers", "+919000000001,+919000000002")
    dev = (await client.get("/api/users/auth/options")).json()
    assert dev["demo_numbers"] == ["9000000001", "9000000002"] and dev["demo_code"] == "123456"
    monkeypatch.setattr(main.settings, "environment", "production")
    prod = (await client.get("/api/users/auth/options")).json()
    assert prod["demo_numbers"] == [] and prod["demo_code"] is None
