"""One-time login codes: generation, delivery and the safeguards around them.

Delivery (OTP_PROVIDER):
* sns:  SMS through Amazon SNS (transactional route). For Indian numbers set the TRAI DLT ids (SMS_ENTITY_ID,
        SMS_TEMPLATE_ID); the message text must match the registered template.
* mock: fixed code shown in the UI, nothing sent      (development only)
* log:  random code written to the service log         (development only)

Test numbers (OTP_TEST_NUMBERS) always use OTP_TEST_CODE and send nothing, with any provider: demo accounts and app
reviewers. Codes are random (secrets), stored only as an HMAC, valid OTP_TTL_MINUTES, OTP_MAX_ATTEMPTS tries.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)


class DeliveryError(Exception):
    """The SMS could not be sent; the user should try again (nothing was stored)."""


@dataclass(frozen=True)
class Sent:
    provider: str
    message_id: str | None = None
    reveal: str | None = None   # mock provider only: the UI may show the code


class Sender(Protocol):
    name: str

    async def send(self, phone: str, code: str, ttl_minutes: int) -> Sent: ...


def message(code: str, ttl_minutes: int, webotp_domain: str | None) -> str:
    # Keep this text identical to the DLT-registered template ({#var#} = the code).
    text = (f"{code} is your Aasha verification code. It expires in {ttl_minutes} minutes. "
            f"Do not share it with anyone. -Aasha")
    if webotp_domain:   # lets Android Chrome fill the code automatically (WebOTP)
        text += f"\n\n@{webotp_domain} #{code}"
    return text


def mask(phone: str) -> str:
    return f"{phone[:3]} {phone[3:5]}xxx xx{phone[-3:]}" if len(phone) >= 13 else "xxxx"


class MockSender:
    name = "mock"

    async def send(self, phone: str, code: str, ttl_minutes: int) -> Sent:
        log.info("mock OTP for %s", mask(phone))
        return Sent(self.name, reveal=code)


class LogSender:
    name = "log"

    async def send(self, phone: str, code: str, ttl_minutes: int) -> Sent:
        log.warning("OTP for %s: %s", mask(phone), code)
        return Sent(self.name)


class SnsSender:
    name = "sns"

    def __init__(self, region: str, sender_id: str, entity_id: str | None, template_id: str | None,
                 webotp_domain: str | None, max_price_usd: str = "0.50") -> None:
        import boto3
        from botocore.config import Config

        # SNS Publish is not idempotent: no automatic retries, short timeouts (a retry after a timed-out but
        # accepted request would send the SMS twice). The user can ask for a new code.
        self.client = boto3.client("sns", region_name=region, config=Config(
            connect_timeout=3, read_timeout=6, retries={"max_attempts": 1, "mode": "standard"}))
        self.attributes = {
            "AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"},
            "AWS.SNS.SMS.SenderID": {"DataType": "String", "StringValue": sender_id[:11]},
            "AWS.SNS.SMS.MaxPrice": {"DataType": "Number", "StringValue": max_price_usd},
        }
        if entity_id:
            self.attributes["AWS.MM.SMS.EntityId"] = {"DataType": "String", "StringValue": entity_id}
        if template_id:
            self.attributes["AWS.MM.SMS.TemplateId"] = {"DataType": "String", "StringValue": template_id}
        self.webotp_domain = webotp_domain

    async def send(self, phone: str, code: str, ttl_minutes: int) -> Sent:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            r = await asyncio.to_thread(self.client.publish, PhoneNumber=phone,
                                        Message=message(code, ttl_minutes, self.webotp_domain),
                                        MessageAttributes=self.attributes)
        except ClientError as exc:   # the error code only: SNS messages quote the phone number
            raise DeliveryError(exc.response.get("Error", {}).get("Code", "ClientError")) from exc
        except BotoCoreError as exc:
            raise DeliveryError(type(exc).__name__) from exc
        log.info("OTP SMS sent to %s", mask(phone))
        return Sent(self.name, message_id=r.get("MessageId"))


class TestNumbers:
    """Fixed code, nothing sent: for demo accounts and store reviewers (OTP_TEST_NUMBERS)."""
    name = "test"

    def __init__(self, numbers: set[str], code: str) -> None:
        self.numbers, self.code = numbers, code

    def __contains__(self, phone: str) -> bool:
        return phone in self.numbers


def build_sender(provider: str, *, is_dev: bool, region: str, sender_id: str, entity_id: str | None,
                 template_id: str | None, webotp_domain: str | None) -> Sender:
    if provider == "sns":
        return SnsSender(region, sender_id, entity_id, template_id, webotp_domain)
    if not is_dev:
        raise RuntimeError(f"OTP_PROVIDER={provider} sends no real SMS and is refused outside development")
    return MockSender() if provider == "mock" else LogSender()


def new_code(length: int = 6) -> str:
    return f"{secrets.randbelow(10 ** length):0{length}d}"


def digest(secret: str, *parts: str) -> str:
    """Keyed hash (codes, and blind indexes of phones / IPs for rate limits): useless without the server secret."""
    return hmac.new(secret.encode(), ":".join(parts).encode(), hashlib.sha256).hexdigest()
