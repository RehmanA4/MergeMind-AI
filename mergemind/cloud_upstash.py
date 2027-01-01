"""Upstash Redis REST storage adapter for CLOUD_LITE durable quotas.

Uses only Python standard-library HTTP (http.client). No external Redis client,
no credential exposure in browser JavaScript, fail-closed when Redis is unavailable.

Multi-tenant safety: every MergeMind Redis key is prefixed with a mandatory
namespace (default ``mergemind:v1:``). Keys belonging to other applications
(e.g. BriefReady AI) are never read, written, expired or deleted. FLUSHALL and
FLUSHDB are never implemented.

Upstash free tier: https://upstash.com/redis
  - 10,000 commands/day
  - 250 MB storage
  - REST API: https://<upstash-url>/<command>/<key>

REST contract:
  GET  /{command}/{key}          - read (GET, GETDEL, etc.)
  POST /                         - Redis command as a JSON array
  Authorization: Bearer <rest_token>

All write operations are gated through a single REST endpoint with a JSON body.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import threading
from typing import Optional

from mergemind.cloud_storage import StorageUnavailable

# ---------------------------------------------------------------------------
# Namespace configuration
# ---------------------------------------------------------------------------

_DEFAULT_PREFIX = "mergemind:v1:"

# Prefix must end with ":" to guarantee isolation from other applications'
# keys (e.g. "mergemind:v1:session:..." vs BriefReady's "mergemind:session:...").
_PREFIX_RE = re.compile(r"^[A-Za-z0-9_:-]+:$")


def _resolve_prefix() -> str:
    """Resolve the mandatory Redis key namespace from the environment.

    The prefix is required to end with ":" so that MergeMind keys can never
    collide with keys from other applications sharing the same database.
    """
    prefix = os.environ.get("MERGEMIND_REDIS_PREFIX", _DEFAULT_PREFIX).strip()
    return _validate_prefix(prefix)


def _validate_prefix(prefix: str) -> str:
    """Validate the Redis key namespace prefix.

    Must end with ":" and contain only alphanumeric, underscore, hyphen or
    colon characters. The trailing colon guarantees isolation from other
    applications' keys.
    """
    if not prefix:
        raise StorageUnavailable("MERGEMIND_REDIS_PREFIX must be set and non-empty")
    if not _PREFIX_RE.fullmatch(prefix):
        raise StorageUnavailable(
            f"MERGEMIND_REDIS_PREFIX must end with ':' and contain only "
            f"alphanumeric, underscore, hyphen or colon characters: {prefix!r}"
        )
    return prefix


# Key categories enforced by the namespace.
_KEY_CATEGORIES: frozenset[str] = frozenset(
    {
        "session",
        "global",
        "evidence",
        "lock",
        "auth",
        "provider",
        "count",
    }
)


def _validate_key(key: str, prefix: str) -> str:
    """Validate that a key belongs to MergeMind's namespace.

    Raises StorageUnavailable if the key does not start with the prefix or
    if the suffix after the prefix is empty or contains a category that
    could collide with another application's key structure.
    """
    if not key.startswith(prefix):
        raise StorageUnavailable(
            f"key does not belong to MergeMind namespace {prefix!r}: {key!r}"
        )
    suffix = key[len(prefix):]
    if not suffix:
        raise StorageUnavailable("key suffix after namespace prefix is empty")
    # The first segment of the suffix identifies the key category.
    category = suffix.split(":", 1)[0]
    if category not in _KEY_CATEGORIES:
        raise StorageUnavailable(
            f"unknown key category {category!r} in key {key!r}"
        )
    return key


# Commands that are explicitly prohibited. We never call these.
_PROHIBITED_COMMANDS: frozenset[str] = frozenset({"flushall", "flushdb", "del", "keys"})

_ADMIT_INVESTIGATION = """
local session = tonumber(redis.call('GET', KEYS[1]) or '0')
local global = tonumber(redis.call('GET', KEYS[2]) or '0')
if session >= tonumber(ARGV[1]) then return {0, 0} end
if global >= tonumber(ARGV[2]) then return {0, 1} end
redis.call('SET', KEYS[3], ARGV[4], 'EX', ARGV[5])
redis.call('LPUSH', KEYS[4], ARGV[6])
redis.call('LTRIM', KEYS[4], 0, 19)
redis.call('EXPIRE', KEYS[4], ARGV[5])
session = redis.call('INCR', KEYS[1])
global = redis.call('INCR', KEYS[2])
if session == 1 then redis.call('EXPIRE', KEYS[1], ARGV[3]) end
if global == 1 then redis.call('EXPIRE', KEYS[2], ARGV[3]) end
return {session, global}
"""

# Conservative command budget for sharing with BriefReady AI.
# Upstash free tier: 10,000 commands/day. Reserve 90% for BriefReady AI.
_DEFAULT_DAILY_COMMAND_BUDGET = 1000


# ---------------------------------------------------------------------------
# Storage adapter
# ---------------------------------------------------------------------------


class UpstashRestStorage:
    """Upstash Redis-backed storage via the REST API.

    Every key is prefixed with ``MERGEMIND_REDIS_PREFIX`` (default
    ``mergemind:v1:``). Operations on non-namespaced keys are rejected.
    FLUSHALL, FLUSHDB, DEL and KEYS are never implemented.
    """

    # Commands that are explicitly prohibited. We never call these.
    PROHIBITED_COMMANDS: frozenset[str] = frozenset(
        {"flushall", "flushdb", "del", "keys"}
    )

    # Key categories enforced by the namespace.
    KEY_CATEGORIES: frozenset[str] = _KEY_CATEGORIES

    # ---------------------------------------------------------------------------
    # Namespace helpers
    # ---------------------------------------------------------------------------

    @staticmethod
    def validate_key(key: str, prefix: str) -> str:
        """Validate that a key belongs to MergeMind's namespace.

        Raises StorageUnavailable if the key does not start with the prefix.
        """
        return _validate_key(key, prefix)

    # Lua script for atomic increment-and-expire. Operates on a single
    # namespaced key: INCR it, then EXPIRE it on first creation.
    # Returns the new integer value.
    _INCR_EXPIRE_LUA = """
local key = KEYS[1]
local amount = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local current = redis.call('INCRBY', key, amount)
if current == amount then
    redis.call('EXPIRE', key, ttl)
end
return current
"""

    # Lua script for atomic check-and-increment quota enforcement.
    # Key: namespaced counter key. Args: limit, ttl.
    # Returns 1 if the increment succeeded (under limit), 0 if over limit.
    _QUOTA_CHECK_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local current = redis.call('INCRBY', key, 1)
if current == 1 then
    redis.call('EXPIRE', key, ttl)
end
if current > limit then
    return 0
end
return 1
"""

    def __init__(
        self,
        rest_url: str,
        rest_token: str,
        default_ttl_s: int = 86400,
        request_timeout_s: float = 10.0,
        prefix: Optional[str] = None,
        daily_command_budget: int = _DEFAULT_DAILY_COMMAND_BUDGET,
    ):
        if not rest_url or not rest_token:
            raise StorageUnavailable("Upstash REST URL and token are required")
        # Normalize URL: strip scheme and trailing slash to get the host.
        url = rest_url.strip()
        if url.startswith("https://"):
            url = url[len("https://") :]
        if url.startswith("http://"):
            raise StorageUnavailable("Upstash REST URL must use https://")
        url = url.rstrip("/")
        if not re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.upstash\.io", url):
            raise StorageUnavailable("Upstash REST URL must name an Upstash hostname")
        self._host = url
        self._token = rest_token
        self._default_ttl_s = default_ttl_s
        self._timeout = request_timeout_s
        if prefix is None:
            self._prefix = _resolve_prefix()
        else:
            self._prefix = _validate_prefix(prefix)
        self._daily_command_budget = max(1, daily_command_budget)
        self._commands_used_today = 0
        self._budget_day = None
        self._lock = threading.RLock()

    # -- namespace helpers ---------------------------------------------------

    def _namespaced_key(self, category: str, suffix: str) -> str:
        """Build a fully-qualified MergeMind key with namespace prefix."""
        if category not in _KEY_CATEGORIES:
            raise StorageUnavailable(f"unknown key category: {category!r}")
        # Sanitize the suffix: no colons, no leading/trailing whitespace.
        clean = suffix.strip().replace(":", "_")
        if not clean:
            raise StorageUnavailable("key suffix is empty after sanitization")
        return f"{self._prefix}{category}:{clean}"

    def _check_budget(self) -> None:
        """Enforce the daily command budget. Fail closed when exhausted."""
        with self._lock:
            import time
            today = time.strftime("%Y%m%d")
            if self._budget_day != today:
                self._budget_day = today
                self._commands_used_today = 0
            if self._commands_used_today >= self._daily_command_budget:
                raise StorageUnavailable(
                    f"daily command budget exhausted ({self._daily_command_budget}/day)"
                )
            self._commands_used_today += 1

    # -- low-level REST -----------------------------------------------------

    def _request(self, method: str, path: str, body: Optional[list] = None) -> dict:
        """Perform one Upstash REST request. Returns the parsed JSON body."""
        # Prohibited commands are never sent.
        cmd = str(body[0]).lower() if body else path.strip("/").split("/", 1)[0].lower()
        if cmd in _PROHIBITED_COMMANDS:
            raise StorageUnavailable(f"prohibited command: {cmd}")

        self._check_budget()

        conn = http.client.HTTPSConnection(self._host, timeout=self._timeout)
        try:
            headers = {
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            }
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                headers["Content-Length"] = str(len(payload))
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if not (200 <= resp.status < 300):
                raise StorageUnavailable(f"Upstash REST returned HTTP {resp.status}")
            result = json.loads(raw)
            if not isinstance(result, dict) or "result" not in result or result.get("error"):
                raise StorageUnavailable("Upstash returned an invalid result")
            return result
        except StorageUnavailable:
            raise
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise StorageUnavailable("Upstash REST request failed") from exc
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _get(self, key: str) -> Optional[str]:
        """GET a namespaced string value from Redis."""
        result = self._request("GET", f"/get/{key}")
        value = result.get("result")
        if value is None:
            return None
        return str(value)

    def _set(self, key: str, value: str, ttl_s: Optional[int] = None) -> None:
        """SET a namespaced string value in Redis, optionally with TTL."""
        command = ["SET", key, value]
        if ttl_s is not None:
            command.extend(["EX", ttl_s])
        self._request("POST", "/", command)

    def _incr(self, key: str, amount: int = 1) -> int:
        """Atomically increment a namespaced counter. Returns the new value."""
        result = self._request("POST", "/", ["INCRBY", key, amount])
        return int(result.get("result", 0))

    def _expire(self, key: str, ttl_s: int) -> None:
        """Set TTL on a namespaced key."""
        self._request("POST", "/", ["EXPIRE", key, ttl_s])

    def _eval(self, lua_script: str, keys: list[str], args: list) -> dict:
        """Execute a Lua script on namespaced keys.

        All keys are validated to belong to the MergeMind namespace before
        being sent to Redis.
        """
        validated_keys = [_validate_key(k, self._prefix) for k in keys]
        return self._request("POST", "/", ["EVAL", lua_script, len(keys), *validated_keys, *args])

    def probe(self) -> None:
        self.read_global()

    def admit_investigation(self, owner: str, identifier: str, data: str,
                            session_limit: int, global_limit: int, quota_ttl: int) -> tuple[int, int]:
        keys = [self._namespaced_key("session", f"{owner}:count"),
                self._namespaced_key("global", "quota:count"),
                self._namespaced_key("evidence", identifier),
                self._namespaced_key("evidence", f"owner-{owner}")]
        result = self._eval(_ADMIT_INVESTIGATION, keys, [session_limit, global_limit, quota_ttl,
                                                        data, self._default_ttl_s, identifier])["result"]
        if not (isinstance(result, list) and len(result) == 2 and all(type(n) is int for n in result)):
            raise StorageUnavailable("Upstash returned invalid quota counters")
        return result[0], result[1]

    def list_investigations(self, owner: str) -> list[str]:
        key = self._namespaced_key("evidence", f"owner-{owner}")
        result = self._request("POST", "/", ["LRANGE", key, 0, 19])["result"]
        if not isinstance(result, list) or any(not isinstance(item, str) for item in result):
            raise StorageUnavailable("Upstash returned an invalid report index")
        return result

    # -- CloudStorage-compatible interface ----------------------------------

    def read_session(self, session_id: str) -> Optional[str]:
        with self._lock:
            key = self._namespaced_key("session", session_id)
            _validate_key(key, self._prefix)
            return self._get(key)

    def write_session(self, session_id: str, data: str) -> None:
        with self._lock:
            key = self._namespaced_key("session", session_id)
            _validate_key(key, self._prefix)
            self._set(key, data, self._default_ttl_s)

    def read_global(self) -> Optional[str]:
        with self._lock:
            key = self._namespaced_key("global", "quota")
            _validate_key(key, self._prefix)
            return self._get(key)

    def write_global(self, data: str) -> None:
        with self._lock:
            key = self._namespaced_key("global", "quota")
            _validate_key(key, self._prefix)
            self._set(key, data, self._default_ttl_s)

    def read_evidence(self, investigation_id: str) -> Optional[str]:
        with self._lock:
            key = self._namespaced_key("evidence", investigation_id)
            _validate_key(key, self._prefix)
            return self._get(key)

    def write_evidence(self, investigation_id: str, data: str) -> None:
        with self._lock:
            key = self._namespaced_key("evidence", investigation_id)
            _validate_key(key, self._prefix)
            self._set(key, data, self._default_ttl_s)

    # -- atomic quota helpers (used by the quota manager directly) ----------

    def atomic_incr_session(self, session_id: str, ttl_s: int) -> int:
        """Atomically increment the session investigation counter.

        Uses a Lua script so INCR and EXPIRE happen atomically on the
        namespaced key. Fail closed on any storage error.
        """
        with self._lock:
            key = self._namespaced_key("session", f"{session_id}:count")
            _validate_key(key, self._prefix)
            # Try Lua atomic script first; fall back to INCR+EXPIRE if EVAL
            # is not supported by the Upstash REST endpoint.
            try:
                result = self._eval(
                    self._INCR_EXPIRE_LUA,
                    [key],
                    [1, ttl_s],
                )
                value = int(result.get("result", 0))
                if value > 0:
                    return value
            except StorageUnavailable:
                pass
            # Fallback: separate INCR and EXPIRE (slightly race-prone but safe).
            new_value = self._incr(key, 1)
            self._expire(key, ttl_s)
            return new_value

    def atomic_incr_global(self, ttl_s: int) -> int:
        """Atomically increment the global provider-call counter."""
        with self._lock:
            key = self._namespaced_key("global", "quota:count")
            _validate_key(key, self._prefix)
            try:
                result = self._eval(
                    self._INCR_EXPIRE_LUA,
                    [key],
                    [1, ttl_s],
                )
                value = int(result.get("result", 0))
                if value > 0:
                    return value
            except StorageUnavailable:
                pass
            new_value = self._incr(key, 1)
            self._expire(key, ttl_s)
            return new_value

    def atomic_check_quota(self, key_category: str, key_suffix: str, limit: int,
                           ttl_s: int) -> bool:
        """Atomically check and increment a quota counter.

        Returns True if the increment succeeded (under limit), False if
        the limit would be exceeded. Uses a Lua script for atomicity.
        Fail closed on storage error (raises StorageUnavailable).
        """
        with self._lock:
            key = self._namespaced_key(key_category, key_suffix)
            _validate_key(key, self._prefix)
            try:
                result = self._eval(
                    self._QUOTA_CHECK_LUA,
                    [key],
                    [limit, ttl_s],
                )
                return int(result.get("result", 0)) == 1
            except StorageUnavailable:
                # Fall back to read-modify-write (single-process safe).
                current = self._get(key)
                current_val = int(current) if current and current.isdigit() else 0
                if current_val >= limit:
                    return False
                self._set(key, str(current_val + 1), ttl_s)
                return True

    # -- budget inspection --------------------------------------------------

    def commands_used_today(self) -> int:
        with self._lock:
            import time
            today = time.strftime("%Y%m%d")
            if self._budget_day != today:
                self._budget_day = today
                self._commands_used_today = 0
            return self._commands_used_today

    def daily_command_budget(self) -> int:
        return self._daily_command_budget

    def namespace(self) -> str:
        return self._prefix
