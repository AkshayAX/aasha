import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aasha_common.languages import DEFAULT, validate_language

_PHONE = re.compile(r"^[6-9]\d{9}$")
_NICK = re.compile(r"^[A-Za-z0-9_.]{3,24}$")


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not _PHONE.match(digits):
        raise ValueError("Enter a valid 10-digit Indian mobile number")
    return "+91" + digits


class PhoneIn(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalize_phone(v)


class RegisterIn(PhoneIn):
    real_name: str = Field(min_length=2, max_length=120)
    nickname: str
    preferred_language: str = DEFAULT

    @field_validator("preferred_language")
    @classmethod
    def _lang(cls, v: str) -> str:
        return validate_language(v)

    @field_validator("nickname")
    @classmethod
    def _nick(cls, v: str) -> str:
        v = v.strip()
        if not _NICK.match(v):
            raise ValueError("Nickname: 3-24 letters, digits, _ or .")
        return v


class VerifyIn(PhoneIn):
    code: str = Field(min_length=4, max_length=8)


class OtpSentOut(BaseModel):
    sent: bool = True
    provider: str                  # sns | test | mock | log
    masked_phone: str
    expires_in: int                # seconds
    resend_after: int              # seconds before another code may be requested
    demo_code: str | None = None   # development only (mock provider, demo test numbers)


class PublicUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    nickname: str
    reputation: int
    created_at: datetime


class MeOut(PublicUserOut):
    id: uuid.UUID
    role: str = "citizen"
    phone: str
    real_name: str
    preferred_language: str


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: MeOut


class MePatch(BaseModel):
    real_name: str | None = Field(default=None, min_length=2, max_length=120)
    preferred_language: str | None = None

    @field_validator("preferred_language")
    @classmethod
    def _lang(cls, v: str | None) -> str | None:
        return validate_language(v) if v is not None else None
