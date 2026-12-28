from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Any
from uuid import UUID, uuid4

import jwt
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth import RefreshToken, User


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def create_refresh_token(
    db: Session,
    user_id: UUID,
    family_id: UUID | None = None,
) -> tuple[str, RefreshToken]:
    raw_token = token_urlsafe(48)
    record = RefreshToken(
        family_id=family_id or uuid4(),
        user_id=user_id,
        token_hash=hash_refresh_token(raw_token),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
    )
    db.add(record)
    db.flush()
    return raw_token, record


def create_access_token(user: User, family_id: UUID) -> str:
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode(
        {
            "sub": str(user.id),
            "sid": str(family_id),
            "ver": user.token_version,
            "iat": now,
            "exp": expires,
            "type": "access",
            "jti": str(uuid4()),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    payload = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "iat", "sub", "sid", "ver"]},
    )
    if payload.get("type") != "access":
        raise InvalidTokenError("Wrong token type")
    return payload


def active_refresh_family(db: Session, family_id: UUID) -> bool:
    now = datetime.now(UTC)
    return (
        db.scalar(
            select(RefreshToken.id).where(
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
        )
        is not None
    )
