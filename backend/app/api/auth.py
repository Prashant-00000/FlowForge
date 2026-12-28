from datetime import UTC, datetime
from hashlib import sha256
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.redis import redis_client
from app.models.auth import RefreshToken, User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdate,
    RegisterRequest,
    UserResponse,
)
from app.security.dependencies import AuthContext, api_error, get_current_auth
from app.security.passwords import hash_password, password_hasher, verify_password
from app.security.tokens import create_access_token, create_refresh_token, hash_refresh_token
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["authentication"])
REFRESH_COOKIE = "flowforge_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
DUMMY_PASSWORD_HASH = hash_password("timing-equalization-password")
RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


def _public_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        created_at=user.created_at,
    )


def _auth_response(user: User, family_id: UUID) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user, family_id),
        expires_in=settings.access_token_minutes * 60,
        user=_public_user(user),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.environment.lower() in {"prod", "production"},
        samesite="strict",
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.environment.lower() in {"prod", "production"},
        samesite="strict",
    )


def _audit_auth_failure(db: Session, request: Request, email: str, action: str) -> None:
    record_audit(
        db,
        request,
        action,
        "user",
        metadata={"email": email},
    )
    db.commit()


def _check_login_limit(request: Request, email: str, db: Session) -> None:
    client_ip = request.client.host if request.client else "unknown"
    email_key = sha256(email.encode("utf-8")).hexdigest()
    ip_key = sha256(client_ip.encode("utf-8")).hexdigest()
    try:
        email_attempts = cast(
            int,
            redis_client.eval(
                RATE_LIMIT_SCRIPT,
                1,
                f"flowforge:login:email:{email_key}",
                str(settings.login_rate_window_seconds),
            )
        )
        ip_attempts = cast(
            int,
            redis_client.eval(
                RATE_LIMIT_SCRIPT,
                1,
                f"flowforge:login:ip:{ip_key}",
                str(settings.login_rate_window_seconds),
            )
        )
    except RedisError as exc:
        raise api_error(503, "rate_limiter_unavailable", "Authentication is temporarily unavailable") from exc
    if max(email_attempts, ip_attempts) > settings.login_rate_limit:
        _audit_auth_failure(db, request, email, "auth.login_rate_limited")
        raise api_error(429, "login_rate_limited", "Too many login attempts; try again later")


def _issue_session(db: Session, user: User, family_id: UUID | None = None) -> tuple[str, UUID]:
    raw_refresh, refresh_record = create_refresh_token(db, user.id, family_id)
    return raw_refresh, refresh_record.family_id


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise api_error(409, "email_exists", "An account with this email already exists") from exc

    raw_refresh, family_id = _issue_session(db, user)
    record_audit(
        db,
        request,
        "auth.register",
        "user",
        actor_user_id=user.id,
        resource_id=user.id,
    )
    db.commit()
    db.refresh(user)
    _set_refresh_cookie(response, raw_refresh)
    return _auth_response(user, family_id)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    _check_login_limit(request, payload.email, db)
    user = db.scalar(select(User).where(User.email == payload.email))
    valid_password = verify_password(
        user.password_hash if user is not None else DUMMY_PASSWORD_HASH,
        payload.password,
    )
    if user is None or not user.is_active or not valid_password:
        _audit_auth_failure(db, request, payload.email, "auth.login_failed")
        raise api_error(401, "invalid_credentials", "Email or password is incorrect")

    if password_hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    raw_refresh, family_id = _issue_session(db, user)
    record_audit(
        db,
        request,
        "auth.login_succeeded",
        "user",
        actor_user_id=user.id,
        resource_id=user.id,
    )
    db.commit()
    _set_refresh_cookie(response, raw_refresh)
    return _auth_response(user, family_id)


@router.post("/refresh", response_model=AuthResponse)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    origin = request.headers.get("origin")
    if origin not in settings.cors_origins:
        raise api_error(403, "origin_not_allowed", "Refresh requests must come from an allowed origin")
    raw_token = request.cookies.get(REFRESH_COOKIE)
    if not raw_token:
        _clear_refresh_cookie(response)
        raise api_error(401, "refresh_required", "A refresh session is required")

    token_hash = hash_refresh_token(raw_token)
    token_record = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )
    now = datetime.now(UTC)
    if token_record is None:
        _clear_refresh_cookie(response)
        raise api_error(401, "invalid_refresh", "Refresh token is invalid or expired")
    if token_record.revoked_at is not None:
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_record.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        db.commit()
        _clear_refresh_cookie(response)
        raise api_error(401, "refresh_reuse", "Refresh token reuse detected; session revoked")
    if token_record.expires_at <= now:
        token_record.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response)
        raise api_error(401, "invalid_refresh", "Refresh token is invalid or expired")

    user = db.get(User, token_record.user_id)
    if user is None or not user.is_active:
        token_record.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response)
        raise api_error(401, "invalid_session", "Session is no longer active")

    token_record.revoked_at = now
    next_raw_token, next_record = create_refresh_token(db, user.id, token_record.family_id)
    token_record.replaced_by_id = next_record.id
    record_audit(
        db,
        request,
        "auth.refresh",
        "session",
        actor_user_id=user.id,
        resource_id=token_record.family_id,
    )
    db.commit()
    _set_refresh_cookie(response, next_raw_token)
    return _auth_response(user, token_record.family_id)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> Response:
    now = datetime.now(UTC)
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.family_id == current.family_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    record_audit(
        db,
        request,
        "auth.logout",
        "session",
        actor_user_id=current.user.id,
        resource_id=current.family_id,
    )
    db.commit()
    _clear_refresh_cookie(response)
    response.status_code = 204
    return response


@router.get("/me", response_model=UserResponse)
def me(current: AuthContext = Depends(get_current_auth)) -> UserResponse:
    return _public_user(current.user)


@router.patch("/me", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdate,
    request: Request,
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> UserResponse:
    current.user.full_name = payload.full_name
    record_audit(
        db,
        request,
        "auth.profile_updated",
        "user",
        actor_user_id=current.user.id,
        resource_id=current.user.id,
        metadata={"full_name": payload.full_name},
    )
    db.commit()
    db.refresh(current.user)
    return _public_user(current.user)


@router.post("/change-password", response_model=AuthResponse)
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    response: Response,
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> AuthResponse:
    user = current.user
    if not verify_password(user.password_hash, payload.current_password):
        raise api_error(400, "current_password_incorrect", "Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise api_error(400, "password_unchanged", "New password must differ from current password")

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    raw_refresh, family_id = _issue_session(db, user)
    record_audit(
        db,
        request,
        "auth.password_changed",
        "user",
        actor_user_id=user.id,
        resource_id=user.id,
    )
    db.commit()
    _set_refresh_cookie(response, raw_refresh)
    return _auth_response(user, family_id)
