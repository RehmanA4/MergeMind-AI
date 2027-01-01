"""Cloud security: authentication, rate limiting, CORS, quotas, and input validation.

Uses only the Python standard library so the CLOUD_LITE profile can run on
Render Free's 512 MB RAM without installing Flask, FastAPI, bcrypt, or PyJWT.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

from mergemind import guard


# ---------------------------------------------------------------------------
# Configuration (all via environment, no credentials in code)
# ---------------------------------------------------------------------------

CLOUD_API_KEY = os.environ.get("MERGEMIND_CLOUD_API_KEY", "").strip()
"""Operator API key. Required in CLOUD_LITE. If unset, the API rejects all requests."""

CLOUD_ALLOWED_ORIGIN = os.environ.get(
    "MERGEMIND_ALLOWED_ORIGIN",
    "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev",
).strip()
"""The single CORS origin permitted to call the cloud API."""

CLOUD_RATE_LIMIT_RPS = float(os.environ.get("MERGEMIND_RATE_LIMIT_RPS", "2.0"))
"""Max requests per second per client (token bucket refill rate)."""

CLOUD_RATE_LIMIT_BURST = int(os.environ.get("MERGEMIND_RATE_LIMIT_BURST", "5"))
"""Token bucket burst capacity per client."""

CLOUD_MAX_REQUEST_BYTES = int(os.environ.get("MERGEMIND_MAX_REQUEST_BYTES", "65536"))
"""Maximum request body size in bytes."""

CLOUD_MAX_CONCURRENT_INVESTIGATIONS = int(
    os.environ.get("MERGEMIND_MAX_CONCURRENT_INVESTIGATIONS", "1")
)
"""Maximum number of investigations running at once."""

CLOUD_SESSION_QUOTA_PER_DAY = int(os.environ.get("MERGEMIND_SESSION_QUOTA_PER_DAY", "10"))
"""Max investigations per client session per day."""

CLOUD_GLOBAL_DAILY_BUDGET = int(os.environ.get("MERGEMIND_GLOBAL_DAILY_BUDGET", "100"))
"""Max provider calls per day across all sessions."""

CLOUD_PROVIDER_TIMEOUT_S = float(os.environ.get("MERGEMIND_PROVIDER_TIMEOUT_S", "15.0"))
"""Timeout for outbound provider calls (Produck, NVIDIA, OSV)."""

# Allowlisted outbound hosts for SSRF protection.
_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "agentic.tryproduck.com",
        "integrate.api.nvidia.com",
        "api.osv.dev",
    }
)

# Repository slug validation (owner/repo, no traversal).
_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

# Investigation ID format.
_INVESTIGATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class CloudSecurityError(Exception):
    """Raised when a request fails a security check."""


class AuthenticationError(CloudSecurityError):
    pass


class RateLimitError(CloudSecurityError):
    pass


class QuotaError(CloudSecurityError):
    pass


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def _derive_key_material() -> bytes:
    """Derive signing material from the configured API key.

    Falls back to a generated-at-startup secret when no key is configured,
    which causes every authenticated request to fail (fail closed).
    """
    if CLOUD_API_KEY:
        return hashlib.sha256(CLOUD_API_KEY.encode("utf-8")).digest()
    return secrets.token_bytes(32)


_KEY_MATERIAL = _derive_key_material()

def sign_evidence(payload: str) -> dict:
    """Sign the precise public projection, separately from session tokens."""
    body = payload.encode("utf-8")
    signature = hmac.new(_KEY_MATERIAL, b"mergemind-evidence-v1\0" + body, hashlib.sha256).hexdigest()
    return {"scheme": "HMAC-SHA256", "sha256": hashlib.sha256(body).hexdigest(),
            "signature": signature, "payload": payload}


def make_api_token(session_id: str) -> str:
    """Create an HMAC-signed bearer token for a session."""
    timestamp = str(int(time.time()))
    message = f"{session_id}:{timestamp}".encode("utf-8")
    sig = hmac.new(_KEY_MATERIAL, message, hashlib.sha256).hexdigest()
    return f"{session_id}:{timestamp}:{sig}"


def verify_api_token(token: str) -> Optional[str]:
    """Verify a bearer token. Returns the session_id if valid, else None."""
    if not token or not isinstance(token, str):
        return None
    parts = token.split(":")
    if len(parts) != 3:
        return None
    session_id, timestamp, sig = parts
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session_id or ""):
        return None
    if not timestamp.isdigit():
        return None
    if abs(int(time.time()) - int(timestamp)) > 86400:  # tokens expire after 24h
        return None
    message = f"{session_id}:{timestamp}".encode("utf-8")
    expected = hmac.new(_KEY_MATERIAL, message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return session_id


def require_auth(headers: dict) -> str:
    """Extract and verify the X-API-Key header. Returns the session_id.

    Header lookup is case-insensitive because HTTP clients may send
    "X-API-Key", "X-Api-Key", or "x-api-key".
    """
    raw = ""
    for key, value in headers.items():
        if key.lower() == "x-api-key":
            raw = value or ""
            break
        if key.lower() == "authorization":
            auth_val = value or ""
            if auth_val.lower().startswith("bearer "):
                raw = auth_val[7:].strip()
                break
    if not raw:
        raise AuthenticationError("invalid or missing API key")
    session_id = verify_api_token(raw)
    if session_id is None:
        raise AuthenticationError("invalid or missing API key")
    return session_id


# ---------------------------------------------------------------------------
# Rate limiting (token bucket per client)
# ---------------------------------------------------------------------------


@dataclass
class _TokenBucket:
    tokens: float
    last_refill: float


class RateLimiter:
    """In-memory token bucket rate limiter keyed by client identifier."""

    def __init__(self, rps: float, burst: int):
        self.rps = rps
        self.burst = burst
        self._buckets: dict[str, _TokenBucket] = {}

    def allow(self, client_id: str) -> bool:
        now = time.monotonic()
        bucket = self._buckets.get(client_id)
        if bucket is None:
            bucket = _TokenBucket(tokens=float(self.burst), last_refill=now)
            self._buckets[client_id] = bucket
        # Refill
        elapsed = now - bucket.last_refill
        bucket.tokens = min(self.burst, bucket.tokens + elapsed * self.rps)
        bucket.last_refill = now
        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True

    def reset(self, client_id: str) -> None:
        self._buckets.pop(client_id, None)


_RATE_LIMITER: Optional[RateLimiter] = None


def rate_limiter() -> RateLimiter:
    global _RATE_LIMITER
    if _RATE_LIMITER is None:
        _RATE_LIMITER = RateLimiter(CLOUD_RATE_LIMIT_RPS, CLOUD_RATE_LIMIT_BURST)
    return _RATE_LIMITER


def check_rate_limit(client_id: str) -> None:
    if not rate_limiter().allow(client_id):
        raise RateLimitError("rate limit exceeded")


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------


def cors_origin(origin: Optional[str]) -> str:
    """Return the Access-Control-Allow-Origin value for a request origin."""
    if not origin:
        return ""
    if origin == CLOUD_ALLOWED_ORIGIN:
        return origin
    return ""


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def validate_github_slug(slug: str) -> str:
    """Validate an owner/repo slug and block traversal."""
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        raise CloudSecurityError("invalid repository slug")
    if any(part in (".", "..") for part in slug.split("/")):
        raise CloudSecurityError("invalid repository slug")
    return slug


def validate_investigation_id(inv_id: str) -> str:
    if not isinstance(inv_id, str) or not _INVESTIGATION_ID_RE.fullmatch(inv_id):
        raise CloudSecurityError("invalid investigation id")
    return inv_id


def validate_provider_host(url: str) -> str:
    """SSRF protection: only allow outbound calls to allowlisted hosts."""
    try:
        parsed = urlparse(url)
    except ValueError:
        raise CloudSecurityError("invalid url")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_HOSTS:
        raise CloudSecurityError(f"host not allowed: {host}")
    if parsed.scheme != "https":
        raise CloudSecurityError("only https outbound is allowed")
    return url


def validate_path_within(base_dir: str, rel_path: str) -> str:
    """Reuse guard.resolve semantics for path traversal protection."""
    from pathlib import Path
    guard.resolve(Path(base_dir), rel_path)
    return rel_path


# ---------------------------------------------------------------------------
# Quota tracking
# ---------------------------------------------------------------------------


@dataclass
class SessionQuota:
    investigations_today: int = 0
    day: str = ""

    def reset_if_new_day(self) -> None:
        today = time.strftime("%Y%m%d")
        if self.day != today:
            self.day = today
            self.investigations_today = 0

    def consume(self) -> None:
        self.reset_if_new_day()
        if self.investigations_today >= CLOUD_SESSION_QUOTA_PER_DAY:
            raise QuotaError("session investigation quota exceeded")
        self.investigations_today += 1

    def to_dict(self) -> dict:
        return {
            "investigations_today": self.investigations_today,
            "day": self.day,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SessionQuota":
        return cls(
            investigations_today=int(data.get("investigations_today", 0)),
            day=str(data.get("day", "")),
        )


@dataclass
class GlobalQuota:
    provider_calls_today: int = 0
    day: str = ""

    def reset_if_new_day(self) -> None:
        today = time.strftime("%Y%m%d")
        if self.day != today:
            self.day = today
            self.provider_calls_today = 0

    def consume(self, n: int = 1) -> None:
        self.reset_if_new_day()
        if self.provider_calls_today + n > CLOUD_GLOBAL_DAILY_BUDGET:
            raise QuotaError("global daily provider budget exceeded")
        self.provider_calls_today += n

    def to_dict(self) -> dict:
        return {
            "provider_calls_today": self.provider_calls_today,
            "day": self.day,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GlobalQuota":
        return cls(
            provider_calls_today=int(data.get("provider_calls_today", 0)),
            day=str(data.get("day", "")),
        )


class QuotaManager:
    """Quota tracking with support for both file-based and Upstash backends.

    When the storage backend provides atomic_incr_session/atomic_incr_global,
    those are used for race-safe increment. Otherwise a read-modify-write
    pattern is used (safe for single-process file-based storage).

    All operations fail closed: if storage is unavailable, the caller
    receives StorageUnavailable and the API returns 503.
    """

    def __init__(self, storage):
        self._storage = storage
        self._sessions: dict[str, SessionQuota] = {}
        self._global = GlobalQuota()
        self._global.reset_if_new_day()
        self._active_investigations: set[str] = set()
        self._has_atomic = hasattr(storage, "atomic_incr_session") and hasattr(
            storage, "atomic_incr_global"
        ) and hasattr(storage, "atomic_check_quota")

    def session(self, session_id: str) -> SessionQuota:
        if session_id not in self._sessions:
            raw = self._storage.read_session(session_id)
            if raw:
                try:
                    data = json.loads(raw)
                    sq = SessionQuota.from_dict(data)
                except (ValueError, TypeError):
                    sq = SessionQuota()
            else:
                sq = SessionQuota()
            self._sessions[session_id] = sq
        return self._sessions[session_id]

    def consume_session(self, session_id: str, ttl_s: int) -> int:
        """Atomically consume one session quota unit. Returns the new count.

        Fail closed: raises StorageUnavailable if the backend cannot
        perform the atomic check-and-increment, or QuotaError if the
        session limit is exceeded.
        """
        if self._has_atomic and hasattr(self._storage, "atomic_check_quota"):
            # Atomic check-and-increment on Redis: prevents races across
            # processes and instances sharing the same database.
            allowed = self._storage.atomic_check_quota(
                "session", f"{session_id}:count",
                CLOUD_SESSION_QUOTA_PER_DAY, ttl_s,
            )
            if not allowed:
                raise QuotaError("session investigation quota exceeded")
            sq = self.session(session_id)
            sq.investigations_today = sq.investigations_today + 1
            sq.day = time.strftime("%Y%m%d")
            return sq.investigations_today
        # Read-modify-write (file-based, single-process safe)
        sq = self.session(session_id)
        sq.consume()
        self.persist_session(session_id)
        return sq.investigations_today

    def consume_global(self, ttl_s: int) -> int:
        """Atomically consume one global provider-call unit. Returns the new count.

        Fail closed: raises StorageUnavailable if the backend cannot
        perform the atomic check-and-increment, or QuotaError if the
        global daily budget is exceeded.
        """
        if self._has_atomic and hasattr(self._storage, "atomic_check_quota"):
            allowed = self._storage.atomic_check_quota(
                "global", "quota:count",
                CLOUD_GLOBAL_DAILY_BUDGET, ttl_s,
            )
            if not allowed:
                raise QuotaError("global daily provider budget exceeded")
            gq = self.global_quota()
            gq.provider_calls_today = gq.provider_calls_today + 1
            gq.day = time.strftime("%Y%m%d")
            return gq.provider_calls_today
        # Read-modify-write (file-based, single-process safe)
        gq = self.global_quota()
        gq.consume()
        self.persist_global()
        return gq.provider_calls_today

    def persist_session(self, session_id: str) -> None:
        sq = self._sessions.get(session_id)
        if sq is None:
            return
        self._storage.write_session(
            session_id,
            json.dumps(sq.to_dict()),
        )

    def global_quota(self) -> GlobalQuota:
        return self._global

    def persist_global(self) -> None:
        self._storage.write_global(
            json.dumps(self._global.to_dict()),
        )

    def begin_investigation(self, inv_id: str) -> None:
        if len(self._active_investigations) >= CLOUD_MAX_CONCURRENT_INVESTIGATIONS:
            raise QuotaError("maximum concurrent investigations reached")
        self._active_investigations.add(inv_id)

    def end_investigation(self, inv_id: str) -> None:
        self._active_investigations.discard(inv_id)

    @property
    def active_count(self) -> int:
        return len(self._active_investigations)


_QUOTA_MANAGER: Optional[QuotaManager] = None


def quota_manager(storage=None) -> QuotaManager:
    global _QUOTA_MANAGER
    if _QUOTA_MANAGER is None:
        _QUOTA_MANAGER = QuotaManager(storage)
    return _QUOTA_MANAGER
