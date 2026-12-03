"""Passwörter, Sitzungen, CSRF und Login-Drosselung."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AuthSession, User

# Argon2id, 64 MiB Speicher, 3 Durchläufe – deutlich über OWASP-Mindestempfehlung
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)
# Wird geprüft, wenn es den Benutzer nicht gibt -> gleiche Antwortzeit, kein Benutzer-Raten
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

COOKIE_NAME = "__Host-zeit" if settings.cookie_secure else "zeit_session"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- Passwörter

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(user: User | None, password: str) -> bool:
    if user is None or not user.password_hash:
        try:
            _hasher.verify(_DUMMY_HASH, password)
        except VerificationError:
            pass
        return False
    try:
        return _hasher.verify(user.password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(user: User) -> bool:
    return bool(user.password_hash) and _hasher.check_needs_rehash(user.password_hash)


def password_problems(password: str, user: User | None = None) -> list[str]:
    problems = []
    if len(password) < settings.password_min_length:
        problems.append(f"Mindestens {settings.password_min_length} Zeichen")
    if len(password) > 256:
        problems.append("Höchstens 256 Zeichen")
    classes = sum([
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c.isdigit() for c in password),
        any(not c.isalnum() for c in password),
    ])
    if classes < 3:
        problems.append("Mindestens 3 von: Kleinbuchstaben, Großbuchstaben, Ziffern, Sonderzeichen")
    if user is not None:
        low = password.lower()
        for part in (user.username, user.first_name, user.last_name):
            if part and len(part) >= 3 and part.lower() in low:
                problems.append("Darf keinen Namen oder Benutzernamen enthalten")
                break
    return problems


def generate_initial_password() -> str:
    """Einmal-Passwort für neue Konten / Reset (muss beim ersten Login geändert werden)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    core = "".join(secrets.choice(alphabet) for _ in range(14))
    return f"{core[:7]}-{core[7:]}!"


# ---------------------------------------------------------------- Sitzungen

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User, ip: str | None, user_agent: str | None,
                   *, mfa_pending: bool = False) -> str:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(AuthSession(
        token_hash=_token_hash(token),
        user_id=user.id,
        csrf_token=secrets.token_urlsafe(32),
        created_at=now,
        last_seen=now,
        ip=ip,
        user_agent=(user_agent or "")[:255],
        mfa_pending=mfa_pending,
    ))
    return token


def load_session(db: Session, token: str | None) -> AuthSession | None:
    if not token or len(token) > 100:
        return None
    sess = db.get(AuthSession, _token_hash(token))
    if sess is None:
        return None
    now = utcnow()
    max_age = timedelta(minutes=5) if sess.mfa_pending else timedelta(hours=settings.session_max_hours)
    if (now - sess.last_seen > timedelta(minutes=settings.session_idle_minutes)
            or now - sess.created_at > max_age):
        db.delete(sess)
        db.commit()
        return None
    if now - sess.last_seen > timedelta(seconds=60):
        sess.last_seen = now
        db.commit()
    return sess


def destroy_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _token_hash(token)))


def destroy_all_sessions(db: Session, user_id: int, except_token: str | None = None) -> None:
    q = delete(AuthSession).where(AuthSession.user_id == user_id)
    if except_token:
        q = q.where(AuthSession.token_hash != _token_hash(except_token))
    db.execute(q)


def purge_expired_sessions(db: Session) -> None:
    now = utcnow()
    db.execute(delete(AuthSession).where(
        (AuthSession.last_seen < now - timedelta(minutes=settings.session_idle_minutes))
        | (AuthSession.created_at < now - timedelta(hours=settings.session_max_hours))
    ))


def csrf_valid(sess: AuthSession, submitted: str | None) -> bool:
    return bool(submitted) and hmac.compare_digest(sess.csrf_token, str(submitted))


# ---------------------------------------------------------------- Login-Drosselung

class IpRateLimiter:
    """Einfacher Zähler je IP (zusätzlich zur Kontosperre in der Datenbank)."""

    def __init__(self, max_attempts: int = 20, window_seconds: int = 300):
        self.max = max_attempts
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(ip, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.max:
                return False
            q.append(now)
            if len(self._hits) > 10_000:  # Speicher begrenzen
                self._hits = {k: v for k, v in self._hits.items() if v}
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = IpRateLimiter()


def find_user_for_login(db: Session, login: str) -> User | None:
    login = login.strip().lower()
    if "\\" in login:  # FIRMA\benutzer -> benutzer (Windows-Schreibweise)
        login = login.split("\\", 1)[1]
    if not login or len(login) > 254:
        return None
    # eindeutige Reihenfolge: Benutzername vor E-Mail vor AD-Anmeldename
    for cond in (User.username == login, User.email == login, func.lower(User.ad_upn) == login):
        user = db.scalar(select(User).where(cond))
        if user is not None:
            return user
    return None
