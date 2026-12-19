from __future__ import annotations

import hashlib
import hmac
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import Request

from .config import Settings
from .errors import DataTwinError
from .models import AuthSession, User, utcnow

PASSWORD_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
_DUMMY_HASH = PASSWORD_HASHER.hash("datatwin-invalid-login-sentinel")


@dataclass(frozen=True, slots=True)
class Identity:
    user_id: str | None
    username: str
    role: str


class LoginLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 900) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            attempts = [
                stamp for stamp in self._attempts.get(key, []) if now - stamp < self.window_seconds
            ]
            self._attempts[key] = attempts
            if len(attempts) >= self.max_attempts:
                raise DataTwinError(
                    "LOGIN_RATE_LIMITED",
                    "Too many sign-in attempts. Wait before trying again.",
                    status_code=429,
                )

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._attempts.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt="datatwin-session-v1")


def session_cookie_name(settings: Settings) -> str:
    return "datatwin_session" if settings.mode == "hosted" else "datatwin_local_session"


def decode_session_cookie(cookie: str, settings: Settings) -> str | None:
    try:
        payload = _serializer(settings).loads(cookie, max_age=settings.session_ttl_hours * 3600)
    except BadSignature:
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("sid"), str):
        return None
    return payload["sid"]


def csrf_for_session(session_id: str, settings: Settings) -> str:
    return hmac.new(
        settings.secret_key.encode("utf-8"), f"csrf:{session_id}".encode(), hashlib.sha256
    ).hexdigest()


def verify_csrf(request: Request, settings: Settings) -> bool:
    supplied = request.headers.get("x-datatwin-csrf", "")
    if not supplied:
        return False
    if settings.mode == "local":
        return hmac.compare_digest(supplied, request.app.state.local_csrf_token)
    cookie = request.cookies.get(session_cookie_name(settings), "")
    session_id = decode_session_cookie(cookie, settings) if cookie else None
    if session_id is None:
        return False
    return hmac.compare_digest(supplied, csrf_for_session(session_id, settings))


def get_identity(request: Request, db: Session) -> Identity:
    settings: Settings = request.app.state.settings
    if settings.mode == "local":
        return Identity(user_id=None, username="local", role="local")
    cookie = request.cookies.get(session_cookie_name(settings), "")
    session_id = decode_session_cookie(cookie, settings) if cookie else None
    if session_id is None:
        raise DataTwinError(
            "AUTHENTICATION_REQUIRED",
            "Sign in is required to access this resource.",
            status_code=401,
        )
    auth_session = db.get(AuthSession, session_id)
    if auth_session is None or auth_session.revoked:
        raise DataTwinError(
            "AUTHENTICATION_REQUIRED", "Your session has expired. Sign in again.", status_code=401
        )
    expiry = auth_session.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=utcnow().tzinfo)
    if expiry <= utcnow():
        raise DataTwinError(
            "AUTHENTICATION_REQUIRED", "Your session has expired. Sign in again.", status_code=401
        )
    user = db.get(User, auth_session.user_id)
    if user is None or not user.active:
        raise DataTwinError("AUTHENTICATION_REQUIRED", "This account is inactive.", status_code=401)
    return Identity(user_id=user.id, username=user.username, role=user.role)


def optional_identity(request: Request, db: Session) -> Identity | None:
    settings: Settings = request.app.state.settings
    if settings.mode == "local":
        return Identity(user_id=None, username="local", role="local")
    cookie = request.cookies.get(session_cookie_name(settings), "")
    session_id = decode_session_cookie(cookie, settings) if cookie else None
    if session_id is None:
        return None
    auth_session = db.get(AuthSession, session_id)
    if auth_session is None or auth_session.revoked:
        return None
    expiry = auth_session.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=utcnow().tzinfo)
    if expiry <= utcnow():
        return None
    user = db.get(User, auth_session.user_id)
    if user is None or not user.active:
        return None
    return Identity(user_id=user.id, username=user.username, role=user.role)


def login(
    request: Request,
    db: Session,
    settings: Settings,
    username: str,
    password: str,
) -> tuple[User, AuthSession, str]:
    if settings.mode != "hosted":
        raise DataTwinError(
            "AUTH_NOT_ENABLED", "Sign-in is only enabled in hosted mode.", status_code=404
        )
    peer = request.client.host if request.client else "unknown"
    limiter: LoginLimiter = request.app.state.login_limiter
    limiter.check(peer)
    normalized = username.strip().casefold()
    user = db.scalar(select(User).where(User.username == normalized))
    stored_hash = user.password_hash if user else _DUMMY_HASH
    valid = False
    try:
        valid = PASSWORD_HASHER.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        valid = False
    if user is None or not user.active or not valid:
        limiter.record_failure(peer)
        raise DataTwinError(
            "INVALID_CREDENTIALS", "The username or password is incorrect.", status_code=401
        )
    limiter.clear(peer)
    session = AuthSession(
        id=str(uuid.uuid4()),
        user_id=user.id,
        expires_at=utcnow() + timedelta(hours=settings.session_ttl_hours),
        revoked=False,
    )
    db.add(session)
    db.flush()
    cookie = _serializer(settings).dumps({"sid": session.id})
    return user, session, cookie


def create_user(db: Session, username: str, password: str, *, role: str = "admin") -> User:
    normalized = username.strip().casefold()
    if len(normalized) < 3 or len(normalized) > 160 or any(ord(char) < 32 for char in normalized):
        raise DataTwinError(
            "INVALID_USERNAME", "The username must be 3 to 160 printable characters."
        )
    if len(password) < 14:
        raise DataTwinError(
            "WEAK_PASSWORD", "The initial password must contain at least 14 characters."
        )
    if db.scalar(select(User.id).where(User.username == normalized)):
        raise DataTwinError(
            "USERNAME_EXISTS", "That username is already registered.", status_code=409
        )
    user = User(
        username=normalized, password_hash=PASSWORD_HASHER.hash(password), role=role, active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
