"""user-service: registration, OTP login, profiles and reputation."""
import hmac
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, create_access_token, require_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Database
from aasha_common.demo import DEMO_USERS

from . import otp, rewards
from .models import OtpChallenge, OtpSend, User
from .schemas import (
    AuthOut,
    MeOut,
    MePatch,
    OtpSentOut,
    PhoneIn,
    PublicUserOut,
    RegisterIn,
    VerifyIn,
)

log = logging.getLogger(__name__)


class Settings(BaseServiceSettings):
    service_name: str = "user-service"
    # Login codes (app/otp.py). mock / log are development-only; production uses sns.
    otp_provider: Literal["mock", "log", "sns"] = "mock"
    otp_mock_code: str = "123456"
    otp_secret: str | None = None          # key for code / phone hashes; defaults to JWT_SECRET
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 3
    otp_resend_seconds: int = 30
    otp_per_phone_hour: int = 5
    otp_per_phone_day: int = 10
    otp_per_ip_hour: int = 20
    otp_test_numbers: str = ""            # comma-separated +91 numbers that use OTP_TEST_CODE and get no SMS
    otp_test_code: str = "123456"
    otp_webotp_domain: str | None = None   # adds "@domain #code" so Android Chrome can fill the code
    sms_region: str = "ap-south-1"
    sms_sender_id: str = "AASHA"           # DLT-registered header in India
    sms_entity_id: str | None = None       # TRAI DLT principal entity id
    sms_template_id: str | None = None     # TRAI DLT content template id

    @property
    def test_numbers(self) -> set[str]:
        numbers = {n.strip() for n in self.otp_test_numbers.split(",") if n.strip()}
        if not numbers and self.is_dev and self.seed_demo_data:
            numbers = {u["phone"] for u in DEMO_USERS}   # the demo accounts, development only
        return numbers


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
otp_sender = otp.build_sender(settings.otp_provider, is_dev=settings.is_dev, region=settings.sms_region,
                              sender_id=settings.sms_sender_id, entity_id=settings.sms_entity_id,
                              template_id=settings.sms_template_id, webotp_domain=settings.otp_webotp_domain)
OTP_SECRET = settings.otp_secret or settings.jwt_secret


def _hash(phone: str, code: str) -> str:
    return otp.digest(OTP_SECRET, "code", phone, code)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await db.dispose()


app = create_app(settings, title="Aasha user-service", lifespan=lifespan, ready_checks={"database": db.ping})
router = APIRouter(prefix="/api/users")
internal = APIRouter(prefix="/internal")  # not routed by the public gateway


def _client_ip(request: Request) -> str:
    """The caller's IP as seen by the gateway (first X-Forwarded-For hop; the gateway sets it)."""
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown"))


def _too_many(detail: str, retry_after: int) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail, headers={"Retry-After": str(max(1, retry_after))})


async def _check_limits(session: AsyncSession, phone_hash: str, ip_hash: str) -> None:
    now = datetime.now(UTC)

    async def count(column, value, since):
        return await session.scalar(select(func.count()).select_from(OtpSend).where(
            column == value, OtpSend.created_at >= since, OtpSend.status == "sent")) or 0

    last = await session.scalar(select(func.max(OtpSend.created_at)).where(
        OtpSend.phone_hash == phone_hash, OtpSend.status == "sent"))
    if last and (wait := settings.otp_resend_seconds - int((now - last).total_seconds())) > 0:
        raise _too_many(f"Please wait {wait} seconds before asking for another code.", wait)
    if await count(OtpSend.phone_hash, phone_hash, now - timedelta(hours=1)) >= settings.otp_per_phone_hour:
        raise _too_many("Too many codes requested for this number. Try again in an hour.", 3600)
    if await count(OtpSend.phone_hash, phone_hash, now - timedelta(days=1)) >= settings.otp_per_phone_day:
        raise _too_many("Too many codes requested for this number today. Try again tomorrow.", 86400)
    if await count(OtpSend.ip_hash, ip_hash, now - timedelta(hours=1)) >= settings.otp_per_ip_hour:
        raise _too_many("Too many codes requested from this network. Try again later.", 3600)


async def _issue_challenge(session: AsyncSession, request: Request, phone: str, purpose: str,
                           payload: dict | None) -> OtpSentOut:
    """Rate-limit, send the code, then store its hash. A failed send stores nothing (the user just retries)."""
    phone_hash = otp.digest(OTP_SECRET, "phone", phone)
    ip_hash = otp.digest(OTP_SECRET, "ip", _client_ip(request))
    # one request per phone at a time: concurrent requests can't slip past the limits
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"otp:{phone_hash}"})
    # Test numbers (demo accounts, store reviewers) send no SMS and cost nothing, so they are not limited;
    # their logins don't count against the network's budget for real numbers either.
    test = phone in settings.test_numbers
    if not test:
        await _check_limits(session, phone_hash, ip_hash)

    code = settings.otp_test_code if test else (settings.otp_mock_code if isinstance(otp_sender, otp.MockSender)
                                                else otp.new_code())
    try:
        sent = otp.Sent("test") if test else await otp_sender.send(phone, code, settings.otp_ttl_minutes)
    except otp.DeliveryError as exc:
        session.add(OtpSend(phone_hash=phone_hash, ip_hash=ip_hash, purpose=purpose, provider=otp_sender.name,
                            status="failed", error=str(exc)[:64]))
        await session.commit()
        log.warning("OTP delivery failed (%s) for %s", exc, otp.mask(phone))
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "We couldn't send the SMS right now. Please try again in a minute.") from exc

    now = datetime.now(UTC)
    challenge = await session.get(OtpChallenge, phone) or OtpChallenge(phone=phone)
    challenge.code_hash, challenge.purpose, challenge.payload = _hash(phone, code), purpose, payload
    challenge.attempts, challenge.sent_at = 0, now
    challenge.expires_at = now + timedelta(minutes=settings.otp_ttl_minutes)
    session.add(challenge)
    session.add(OtpSend(phone_hash=phone_hash, ip_hash=ip_hash, purpose=purpose, provider=sent.provider,
                        status="test" if test else "sent", message_id=sent.message_id))
    await session.commit()
    return OtpSentOut(provider=sent.provider, masked_phone=otp.mask(phone),
                      demo_code=code if (test and settings.is_dev) or sent.reveal else None,
                      expires_in=settings.otp_ttl_minutes * 60, resend_after=settings.otp_resend_seconds)


@router.get("/auth/options")
async def auth_options() -> dict:
    """What the login screen may show. Demo numbers are listed only in development."""
    demo = sorted(n.removeprefix("+91") for n in settings.test_numbers) if settings.is_dev else []
    return {"sms": otp_sender.name == "sns", "demo_numbers": demo,
            "demo_code": settings.otp_test_code if demo else None}


@router.post("/auth/register", response_model=OtpSentOut)
async def register(body: RegisterIn, request: Request, session: AsyncSession = Depends(db.session)) -> OtpSentOut:
    if await session.scalar(select(User.id).where(User.phone == body.phone)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This number is already registered. Please log in.")
    if await session.scalar(select(User.id).where(User.nickname_key == body.nickname.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "That nickname is taken")
    payload = {"real_name": body.real_name.strip(), "nickname": body.nickname,
               "preferred_language": body.preferred_language}
    return await _issue_challenge(session, request, body.phone, "register", payload)


@router.post("/auth/login", response_model=OtpSentOut)
async def login(body: PhoneIn, request: Request, session: AsyncSession = Depends(db.session)) -> OtpSentOut:
    if not await session.scalar(select(User.id).where(User.phone == body.phone)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Number not registered. Please sign up first.")
    return await _issue_challenge(session, request, body.phone, "login", None)


@router.post("/auth/verify", response_model=AuthOut)
async def verify(body: VerifyIn, session: AsyncSession = Depends(db.session)) -> AuthOut:
    ch = await session.get(OtpChallenge, body.phone)
    if ch is None or ch.expires_at < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code has expired. Ask for a new one.")
    if not hmac.compare_digest(ch.code_hash, _hash(body.phone, body.code.strip())):
        ch.attempts += 1
        left = settings.otp_max_attempts - ch.attempts
        if left <= 0:   # the code is burnt: guessing needs a new SMS each time, which the send limits cap
            await session.delete(ch)
            await session.commit()
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong codes. Ask for a new one.")
        await session.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")

    if ch.purpose == "register":
        p = ch.payload or {}
        if await session.scalar(select(User.id).where(User.nickname_key == p["nickname"].lower())):
            raise HTTPException(status.HTTP_409_CONFLICT, "That nickname was just taken")
        user = User(phone=body.phone, real_name=p["real_name"], nickname=p["nickname"],
                    nickname_key=p["nickname"].lower(), preferred_language=p.get("preferred_language", "en"))
        session.add(user)
    else:
        user = await session.scalar(select(User).where(User.phone == body.phone))
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    user.last_login_at = datetime.now(UTC)
    await session.delete(ch)
    await session.commit()
    await session.refresh(user)
    return AuthOut(access_token=create_access_token(user.id, user.nickname, user.role),
                   user=MeOut.model_validate(user))


async def _load_me(session: AsyncSession, me: CurrentUser) -> User:
    user = await session.get(User, me.id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account no longer exists")
    return user


@router.get("/me", response_model=MeOut)
async def get_me(me: CurrentUser = Depends(require_user), session: AsyncSession = Depends(db.session)):
    return await _load_me(session, me)


@router.patch("/me", response_model=MeOut)
async def patch_me(body: MePatch, me: CurrentUser = Depends(require_user),
                   session: AsyncSession = Depends(db.session)):
    user = await _load_me(session, me)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    await session.commit()
    return user


@router.get("/leaderboard")
async def leaderboard(period: Literal["week", "month", "all"] = "all",
                      state: str | None = Query(None, max_length=4, description="LGD state code, e.g. 29"),
                      limit: int = Query(10, ge=1, le=50), session: AsyncSession = Depends(db.session)) -> list[dict]:
    """Points earned this week / month (IST) or ever, across India or in one state."""
    return await rewards.leaderboard(session, period, state, limit)


@router.get("/me/rewards")
async def my_rewards(me: CurrentUser = Depends(require_user), session: AsyncSession = Depends(db.session)) -> dict:
    """Points, level, badges with progress, and the recent points history with what each was for."""
    return await rewards.summary(session, await _load_me(session, me), with_history=True)


@router.get("/profile/{nickname}/rewards")
async def public_rewards(nickname: str, session: AsyncSession = Depends(db.session)) -> dict:
    user = await session.scalar(select(User).where(User.nickname_key == nickname.lower()))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    return await rewards.summary(session, user, with_history=False)


@router.get("/profile/{nickname}", response_model=PublicUserOut)
async def public_profile(nickname: str, session: AsyncSession = Depends(db.session)):
    user = await session.scalar(select(User).where(User.nickname_key == nickname.lower()))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    return user


class EventIn(BaseModel):
    id: uuid.UUID
    type: str = Field(max_length=48)
    occurred_at: datetime
    payload: dict


class EventBatchIn(BaseModel):
    events: list[EventIn] = Field(max_length=500)


@internal.post("/events")
async def receive_events(body: EventBatchIn, session: AsyncSession = Depends(db.session)) -> dict:
    """Domain events from issue-service's outbox, in order. Each is applied once (inbox), so redelivery is safe."""
    counts: dict[str, int] = {}
    for e in body.events:
        result = await rewards.apply_event(session, {"id": str(e.id), "type": e.type,
                                                     "occurred_at": e.occurred_at.isoformat(), "payload": e.payload})
        counts[result] = counts.get(result, 0) + 1
    return counts


@router.get("/stats")
async def stats(session: AsyncSession = Depends(db.session)) -> dict:
    return {"users": await session.scalar(select(func.count(User.id)))}


app.include_router(router)
app.include_router(internal)
