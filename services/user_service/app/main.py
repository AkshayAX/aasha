"""user-service: registration, OTP login, profiles and reputation."""
import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, create_access_token, require_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Base, Database
from aasha_common.demo import DEMO_USERS

from .models import OtpChallenge, ReputationEvent, User
from .otp import get_otp_sender
from .schemas import (
    AuthOut, MeOut, MePatch, OtpSentOut, PhoneIn, PublicUserOut, RegisterIn, ReputationIn, VerifyIn,
)


class Settings(BaseServiceSettings):
    service_name: str = "user-service"
    otp_provider: str = "mock"
    otp_mock_code: str = "123456"
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
otp_sender = get_otp_sender(settings.otp_provider, settings.otp_mock_code)


def _hash(phone: str, code: str) -> str:
    return hmac.new(settings.jwt_secret.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


async def _seed(session: AsyncSession) -> None:
    for u in DEMO_USERS:
        if await session.get(User, u["id"]) is None:
            session.add(User(
                id=u["id"], phone=u["phone"], real_name=u["real_name"], nickname=u["nickname"],
                nickname_key=u["nickname"].lower(), preferred_language=u["language"], reputation=20,
            ))
    await session.commit()


async def startup(app: FastAPI) -> None:
    await db.wait_until_ready()
    await db.create_tables(Base.metadata, lock_id=1001)
    if settings.seed_demo_data:
        async with db.session_factory() as s:
            await _seed(s)


async def shutdown(app: FastAPI) -> None:
    await db.dispose()


app = create_app(settings, title="Aasha user-service", on_startup=startup, on_shutdown=shutdown)
router = APIRouter(prefix="/api/users")
internal = APIRouter(prefix="/internal")  # not routed by the public gateway


async def _issue_challenge(session: AsyncSession, phone: str, purpose: str, payload: dict | None) -> OtpSentOut:
    code = otp_sender.generate()
    challenge = await session.get(OtpChallenge, phone) or OtpChallenge(phone=phone)
    challenge.code_hash = _hash(phone, code)
    challenge.purpose = purpose
    challenge.payload = payload
    challenge.attempts = 0
    challenge.expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.otp_ttl_minutes)
    session.add(challenge)
    await session.commit()
    await otp_sender.send(phone, code)
    return OtpSentOut(provider=otp_sender.name, demo_code=code if otp_sender.reveals_code else None)


@router.post("/auth/register", response_model=OtpSentOut)
async def register(body: RegisterIn, session: AsyncSession = Depends(db.session)) -> OtpSentOut:
    if await session.scalar(select(User.id).where(User.phone == body.phone)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This number is already registered. Please log in.")
    if await session.scalar(select(User.id).where(User.nickname_key == body.nickname.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "That nickname is taken")
    payload = {"real_name": body.real_name.strip(), "nickname": body.nickname,
               "preferred_language": body.preferred_language}
    return await _issue_challenge(session, body.phone, "register", payload)


@router.post("/auth/login", response_model=OtpSentOut)
async def login(body: PhoneIn, session: AsyncSession = Depends(db.session)) -> OtpSentOut:
    if not await session.scalar(select(User.id).where(User.phone == body.phone)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Number not registered. Please sign up first.")
    return await _issue_challenge(session, body.phone, "login", None)


@router.post("/auth/verify", response_model=AuthOut)
async def verify(body: VerifyIn, session: AsyncSession = Depends(db.session)) -> AuthOut:
    ch = await session.get(OtpChallenge, body.phone)
    if ch is None or ch.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "OTP expired. Request a new one.")
    if ch.attempts >= settings.otp_max_attempts:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Request a new OTP.")
    if not hmac.compare_digest(ch.code_hash, _hash(body.phone, body.code.strip())):
        ch.attempts += 1
        await session.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Incorrect OTP")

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
    user.last_login_at = datetime.now(timezone.utc)
    await session.delete(ch)
    await session.commit()
    await session.refresh(user)
    return AuthOut(access_token=create_access_token(user.id, user.nickname), user=MeOut.model_validate(user))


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


@router.get("/leaderboard", response_model=list[PublicUserOut])
async def leaderboard(limit: int = 10, session: AsyncSession = Depends(db.session)):
    rows = await session.scalars(select(User).order_by(User.reputation.desc()).limit(min(limit, 50)))
    return list(rows)


@router.get("/profile/{nickname}", response_model=PublicUserOut)
async def public_profile(nickname: str, session: AsyncSession = Depends(db.session)):
    user = await session.scalar(select(User).where(User.nickname_key == nickname.lower()))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    return user


@internal.post("/users/{user_id}/reputation", status_code=204)
async def add_reputation(user_id: uuid.UUID, body: ReputationIn, session: AsyncSession = Depends(db.session)):
    """Called by issue-service when a user does something reputation-worthy."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    session.add(ReputationEvent(user_id=user_id, delta=body.delta, reason=body.reason, ref=body.ref))
    user.reputation = max(0, (user.reputation or 0) + body.delta)
    await session.commit()


@router.get("/stats")
async def stats(session: AsyncSession = Depends(db.session)) -> dict:
    return {"users": await session.scalar(select(func.count(User.id)))}


app.include_router(router)
app.include_router(internal)
