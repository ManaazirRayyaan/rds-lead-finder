from __future__ import annotations

import hmac
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, Response
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AccountProfile, CRMUser

COOKIE_NAME = "rds_session"
ALGORITHM = "HS256"
AUDIENCE = "rds-lead-finder"
ISSUER = "rds-lead-finder-api"
MAX_FAILED_LOGINS = 5
LOGIN_WINDOW_SECONDS = 15 * 60

password_hash = PasswordHash.recommended()
_failed_logins: dict[str, deque[float]] = defaultdict(deque)
_failed_logins_lock = threading.Lock()


def _configured() -> None:
    if not get_settings().auth_configured:
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured on the server. Set ADMIN_PASSWORD_HASH and SESSION_SECRET.",
        )


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_login_limit(request: Request) -> None:
    now = time.monotonic()
    key = _client_key(request)
    with _failed_logins_lock:
        attempts = _failed_logins[key]
        while attempts and attempts[0] <= now - LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= MAX_FAILED_LOGINS:
            retry_after = max(1, int(LOGIN_WINDOW_SECONDS - (now - attempts[0])))
            raise HTTPException(
                status_code=429,
                detail="Too many failed sign-in attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )


def record_failed_login(request: Request) -> None:
    with _failed_logins_lock:
        _failed_logins[_client_key(request)].append(time.monotonic())


def clear_failed_logins(request: Request) -> None:
    with _failed_logins_lock:
        _failed_logins.pop(_client_key(request), None)


def authenticate(username: str, password: str, db: Session | None = None) -> bool:
    _configured()
    settings = get_settings()
    username_ok = hmac.compare_digest(username.strip(), settings.admin_username.strip())
    profile = db.get(AccountProfile, settings.admin_username.strip()) if db and username_ok else None
    try:
        password_ok = password_hash.verify(password, (profile.password_hash_override if profile and profile.password_hash_override else settings.admin_password_hash))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The server password hash is invalid.") from exc
    if username_ok:
        return password_ok
    if db is None:
        return False
    user = db.scalar(select(CRMUser).where(CRMUser.username == username.strip(), CRMUser.active.is_(True)))
    if not user:
        return False
    try:
        return password_hash.verify(password, user.password_hash)
    except Exception:
        return False


def create_session_token(username: str, db: Session | None = None) -> str:
    _configured()
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=max(1, min(settings.session_hours, 168)))
    profile = db.get(AccountProfile, username) if db else None
    return jwt.encode(
        {
            "sub": username,
            "iat": now,
            "exp": expires,
            "jti": token_urlsafe(18),
            "ver": profile.session_version if profile else 0,
            "aud": AUDIENCE,
            "iss": ISSUER,
        },
        settings.session_secret,
        algorithm=ALGORITHM,
    )


def session_username(token: str, db: Session | None = None) -> str | None:
    settings = get_settings()
    if not settings.auth_configured:
        return None
    try:
        payload = jwt.decode(
            token,
            settings.session_secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["sub", "iat", "exp", "jti"]},
        )
    except InvalidTokenError:
        return None
    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        return None
    if db:
        profile = db.get(AccountProfile, username)
        if payload.get("ver", 0) != (profile.session_version if profile else 0):
            return None
    return username


def require_user(rds_session: str = Cookie(default="", alias=COOKIE_NAME), db: Session = Depends(get_db)) -> str:
    username = session_username(rds_session, db)
    if not username:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    if not hmac.compare_digest(username, get_settings().admin_username.strip()):
        user = db.scalar(select(CRMUser).where(CRMUser.username == username, CRMUser.active.is_(True)))
        if not user:
            raise HTTPException(status_code=401, detail="Sign in to continue.")
    return username


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    max_age = max(1, min(settings.session_hours, 168)) * 60 * 60
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=COOKIE_NAME,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
