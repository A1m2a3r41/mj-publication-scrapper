"""Sign-in for the dashboard: password hashing, sessions and a throttle against password guessing.

  * Passwords are hashed with scrypt (standard library) and a random salt; only the hash is stored.
  * A sign-in is a session with two random tokens, each in an HttpOnly, SameSite=Strict cookie:
      - an access token (ACCESS_MINUTES, default 10), sent with every request;
      - a refresh token (REFRESH_MINUTES, default 30), sent only to /api/auth/*, that buys a new pair of tokens.
        It can be used once: each renewal replaces it. Presenting a replaced one again (after a short grace for
        two tabs renewing at the same moment) means it was copied, and ends the session.
    A session never lasts longer than SESSION_HOURS (default 12). Only SHA-256 hashes of the tokens are stored,
    so a copy of the database or of users.json cannot be used to sign in.
  * After MAX_FAILURES wrong passwords for one user name (or 4x that from one address) within LOCK_SECONDS,
    sign-in is refused for LOCK_SECONDS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from .config import ACCESS_MINUTES, REFRESH_MINUTES, SESSION_HOURS

ACCESS_COOKIE = "mj_access"
REFRESH_COOKIE = "mj_refresh"
REFRESH_PATH = "/api/auth"        # the refresh token is sent to the sign-in endpoints only
LEGACY_COOKIE = "mj_session"      # before access/refresh tokens: cleared at sign-in and sign-out
REUSE_GRACE_S = 30                # a just-replaced refresh token is still accepted (without renewal) this long
MIN_PASSWORD = 8
MAX_PASSWORD = 200
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._@-]{1,63}")
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
_N, _R, _P = 2 ** 14, 8, 1


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def normalize_username(name: str) -> str:
    return (name or "").strip().lower()


def check_username(name: str) -> str:
    name = normalize_username(name)
    if not USERNAME_RE.fullmatch(name):
        raise AuthError("User names are 2-64 characters: letters, digits and . _ @ - (not starting with a symbol).")
    return name


def check_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError(f"Passwords must have at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AuthError(f"Passwords can have at most {MAX_PASSWORD} characters.")
    return password


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(dk)
        got = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(expected))
        return hmac.compare_digest(got, expected)
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def burn_time(password: str) -> None:
    """Same work as a real check, so an unknown user name answers as slowly as a wrong password."""
    verify_password(password, _DUMMY_HASH)


def new_token() -> tuple[str, str]:
    """(token for the cookie, hash to store)."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def new_session_id() -> str:
    return secrets.token_urlsafe(16)


def session_end() -> datetime:
    """When a session that starts now must end, however active it is."""
    return now_utc() + timedelta(hours=SESSION_HOURS)


def token_expiries(session_ends: datetime) -> tuple[datetime, datetime]:
    """(access token, refresh token) expiry for tokens issued now, never past the end of the session."""
    now = now_utc()
    return (min(now + timedelta(minutes=ACCESS_MINUTES), session_ends),
            min(now + timedelta(minutes=REFRESH_MINUTES), session_ends))


def issue_tokens(session_ends: datetime) -> dict:
    """A new access/refresh token pair: the tokens (for the cookies) and what the store keeps (hashes)."""
    access, access_hash = new_token()
    refresh, refresh_hash = new_token()
    access_exp, refresh_exp = token_expiries(session_ends)
    return {"access": access, "refresh": refresh, "access_hash": access_hash, "refresh_hash": refresh_hash,
            "access_expires": access_exp, "refresh_expires": refresh_exp}


def session_info(session: dict) -> dict:
    """What the page needs to know to renew its tokens in time (no secrets)."""
    now = now_utc()
    left = lambda t: max(int((t - now).total_seconds()), 0)  # noqa: E731  (the page's clock may be off)
    return {"access_expires_at": _iso(session["access_expires"]), "refresh_expires_at": _iso(session["refresh_expires"]),
            "session_expires_at": _iso(session["expires_at"]), "access_expires_in": left(session["access_expires"]),
            "refresh_expires_in": left(session["refresh_expires"]), "session_expires_in": left(session["expires_at"]),
            "access_minutes": ACCESS_MINUTES, "refresh_minutes": REFRESH_MINUTES}


def public_user(user: dict) -> dict:
    return {"id": user["id"], "username": user["username"], "is_admin": bool(user.get("is_admin")),
            "created_at": _iso(user.get("created_at")), "last_login_at": _iso(user.get("last_login_at"))}


def _iso(v) -> str | None:
    if v is None:
        return None
    return v.isoformat(timespec="seconds") if isinstance(v, datetime) else str(v)


class Throttle:
    """Counts failed sign-ins in memory (per user name and per client address)."""

    def __init__(self) -> None:
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        hits = [t for t in self._fails.get(key, []) if now - t < LOCK_SECONDS]
        if hits:
            self._fails[key] = hits
        else:
            self._fails.pop(key, None)
        return hits

    def check(self, username: str, ip: str) -> None:
        now = time.time()
        with self._lock:
            if (len(self._recent(f"u:{username}", now)) >= MAX_FAILURES
                    or len(self._recent(f"ip:{ip}", now)) >= 4 * MAX_FAILURES):
                raise AuthError("Too many failed sign-ins. Wait 15 minutes and try again.", 429)

    def fail(self, username: str, ip: str) -> None:
        now = time.time()
        with self._lock:
            for key in (f"u:{username}", f"ip:{ip}"):
                self._fails.setdefault(key, []).append(now)

    def succeed(self, username: str) -> None:
        with self._lock:
            self._fails.pop(f"u:{username}", None)
