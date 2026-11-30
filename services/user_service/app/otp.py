"""Pluggable OTP delivery. Select with OTP_PROVIDER=mock|log.

- mock: fixed code (OTP_MOCK_CODE, default 123456) and the UI shows it — demo friendly.
- log:  random 6-digit code written to the service log.
Add an SMS gateway by implementing `OtpSender` and registering it in `get_otp_sender`.
"""
import logging
import secrets
from abc import ABC, abstractmethod

log = logging.getLogger(__name__)


class OtpSender(ABC):
    name: str
    reveals_code: bool = False  # whether the API may echo the code back (demo only)

    @abstractmethod
    def generate(self) -> str: ...

    @abstractmethod
    async def send(self, phone: str, code: str) -> None: ...


class MockOtpSender(OtpSender):
    name = "mock"
    reveals_code = True

    def __init__(self, code: str) -> None:
        self.code = code

    def generate(self) -> str:
        return self.code

    async def send(self, phone: str, code: str) -> None:
        log.info("mock OTP for %s****: %s", phone[:5], code)


class LogOtpSender(OtpSender):
    name = "log"

    def generate(self) -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    async def send(self, phone: str, code: str) -> None:
        log.warning("OTP for %s: %s", phone, code)


def get_otp_sender(provider: str, mock_code: str) -> OtpSender:
    match provider.lower():
        case "log":
            return LogOtpSender()
        case _:
            return MockOtpSender(mock_code)
