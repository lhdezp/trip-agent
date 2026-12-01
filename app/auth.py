"""Session cookie signing and login throttling for the web UI."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict

SESSION_COOKIE_NAME = "trip_agent_session"
SESSION_MAX_AGE_SECONDS = 7 * 24 * 60 * 60

_TOKEN_VERSION = "v1"
_LOGIN_LIMIT = 5
_LOGIN_WINDOW_SECONDS = 300


def _signing_key(secret: str) -> bytes:
    # Domain separation: the cookie key is not the API secret itself.
    return hashlib.sha256(
        f"trip-agent-session-{_TOKEN_VERSION}:{secret}".encode("utf-8")
    ).digest()


def secret_matches(candidate: str, secret: str) -> bool:
    """Compare the candidate secret in constant time."""
    if not secret:
        return False
    return secrets.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8"))


def issue_session_token(secret: str, *, now: float | None = None) -> str:
    """Return a stateless `<expiry>.<signature>` session token."""
    expires_at = int((time.time() if now is None else now) + SESSION_MAX_AGE_SECONDS)
    payload = str(expires_at)
    signature = hmac.new(
        _signing_key(secret), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def session_token_is_valid(
    token: str | None, secret: str, *, now: float | None = None
) -> bool:
    """Validate signature and expiry of a session token."""
    if not token or not secret:
        return False
    try:
        payload, signature = token.split(".", 1)
        expires_at = int(payload)
    except (AttributeError, TypeError, ValueError):
        return False
    if expires_at <= int(time.time() if now is None else now):
        return False
    expected = hmac.new(
        _signing_key(secret), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return secrets.compare_digest(signature, expected)


class LoginThrottle:
    """In-memory failed-login limiter (per process)."""

    def __init__(
        self,
        limit: int = _LOGIN_LIMIT,
        window_seconds: int = _LOGIN_WINDOW_SECONDS,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        entries = [stamp for stamp in self._failures.get(key, []) if stamp > cutoff]
        if entries:
            self._failures[key] = entries
        else:
            self._failures.pop(key, None)
        return entries

    def is_blocked(self, key: str, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        return len(self._prune(key, current)) >= self.limit

    def record_failure(self, key: str, *, now: float | None = None) -> None:
        current = time.time() if now is None else now
        entries = self._prune(key, current)
        entries.append(current)
        self._failures[key] = entries

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


LOGIN_THROTTLE = LoginThrottle()
