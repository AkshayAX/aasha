"""JWT helpers. user-service issues tokens; every service verifies them locally."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_base_settings

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    nickname: str
    token: str
    role: str = "citizen"   # citizen | admin

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def create_access_token(user_id: UUID, nickname: str, role: str = "citizen") -> str:
    s = get_base_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "nick": nickname,
        "role": role,
        "iat": now,
        "exp": now + timedelta(hours=s.jwt_ttl_hours),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str) -> CurrentUser:
    s = get_base_settings()
    try:
        payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
        return CurrentUser(id=UUID(payload["sub"]), nickname=payload["nick"], token=token,
                           role=payload.get("role", "citizen"))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc


async def optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> CurrentUser | None:
    return decode_token(creds.credentials) if creds else None


async def require_user(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login required")
    return user


async def require_admin(user: CurrentUser = Depends(require_user)) -> CurrentUser:
    """Admin endpoints. The role is in the signed token; it is granted with `python -m app.cli grant-admin`."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user
