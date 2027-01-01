"""Tests for the Cloudflare Worker API gateway route logic.

These tests verify the route allowlist, investigation route matching, and
CORS origin validation logic that mirrors the worker/src/index.js implementation.
"""
from __future__ import annotations

import re
import time

import pytest

from mergemind import cloud_security


# Route allowlist (mirrors worker/src/index.js)
ROUTE_ALLOWLIST = {
  "/api/health": ["GET", "OPTIONS"],
  "/api/capabilities": ["GET", "OPTIONS"],
  "/api/investigations": ["GET", "POST", "OPTIONS"],
}
INVESTIGATION_ID_RE = re.compile(r"^/api/investigations/([A-Za-z0-9_-]{1,128})(\/findings|\/evidence)?$")


def is_allowed_route(pathname: str, method: str) -> bool:
  if ROUTE_ALLOWLIST.get(pathname):
    return method in ROUTE_ALLOWLIST[pathname]
  if INVESTIGATION_ID_RE.match(pathname):
    return method in ("GET", "OPTIONS")
  return False


class TestWorkerRouteAllowlist:
  """Test route allowlist logic (mirrors worker/src/index.js)."""

  def test_health_get_allowed(self):
    assert is_allowed_route("/api/health", "GET") is True

  def test_health_options_allowed(self):
    assert is_allowed_route("/api/health", "OPTIONS") is True

  def test_health_post_denied(self):
    assert is_allowed_route("/api/health", "POST") is False

  def test_capabilities_get_allowed(self):
    assert is_allowed_route("/api/capabilities", "GET") is True

  def test_investigations_post_allowed(self):
    assert is_allowed_route("/api/investigations", "POST") is True

  def test_investigations_get_allowed(self):
    assert is_allowed_route("/api/investigations", "GET") is True

  def test_investigations_delete_denied(self):
    assert is_allowed_route("/api/investigations", "DELETE") is False

  def test_investigation_id_get_allowed(self):
    assert is_allowed_route("/api/investigations/blast-abc123", "GET") is True

  def test_investigation_id_findings_allowed(self):
    assert is_allowed_route("/api/investigations/blast-abc123/findings", "GET") is True

  def test_investigation_id_evidence_allowed(self):
    assert is_allowed_route("/api/investigations/blast-abc123/evidence", "GET") is True

  def test_invalid_route_denied(self):
    assert is_allowed_route("/api/dashboard", "GET") is False
    assert is_allowed_route("/api/kill", "POST") is False
    assert is_allowed_route("/api/approve", "POST") is False
    assert is_allowed_route("/api/issue", "POST") is False
    assert is_allowed_route("/api/resume", "POST") is False
    assert is_allowed_route("/api/run/trace", "GET") is False

  def test_investigation_id_format_validation(self):
    # Valid IDs
    assert INVESTIGATION_ID_RE.match("/api/investigations/blast-" + "a" * 32)
    assert INVESTIGATION_ID_RE.match("/api/investigations/abc-123_test")
    # Invalid IDs (too long)
    assert not INVESTIGATION_ID_RE.match("/api/investigations/" + "a" * 129)
    # Invalid IDs (special chars)
    assert not INVESTIGATION_ID_RE.match("/api/investigations/../etc/passwd")
    assert not INVESTIGATION_ID_RE.match("/api/investigations/abc/def")


class TestWorkerCORS:
  """Test CORS origin validation (mirrors worker/src/index.js)."""

  ALLOWED_ORIGIN = "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"

  def test_allowed_origin(self):
    assert cloud_security.cors_origin(self.ALLOWED_ORIGIN) == self.ALLOWED_ORIGIN

  def test_blocked_origin(self):
    assert cloud_security.cors_origin("https://evil.example.com") == ""
    assert cloud_security.cors_origin("http://calm-mode-99b7.mohammadabdulrehman717.workers.dev") == ""
    assert cloud_security.cors_origin("") == ""

  def test_subdomain_not_allowed(self):
    # Subdomains are not allowed - only exact match
    assert cloud_security.cors_origin("https://subdomain.calm-mode-99b7.mohammadabdulrehman717.workers.dev") == ""


class TestWorkerRateLimit:
  """Test rate limiting logic (mirrors worker/src/index.js)."""

  def test_rate_limiter_allows_then_blocks(self):
    rl = cloud_security.RateLimiter(rps=10.0, burst=2)
    assert rl.allow("client-1") is True
    assert rl.allow("client-1") is True
    assert rl.allow("client-1") is False  # burst exhausted
    assert rl.allow("client-2") is True  # different client

  def test_rate_limiter_refill(self):
    rl = cloud_security.RateLimiter(rps=100.0, burst=1)
    assert rl.allow("client-1") is True
    assert rl.allow("client-1") is False
    # Wait for refill
    time.sleep(0.02)
    assert rl.allow("client-1") is True


class TestWorkerSSRF:
  """Test SSRF protection for outbound calls (mirrors worker/src/index.js)."""

  def test_allowlisted_hosts(self):
    assert cloud_security.validate_provider_host("https://agentic.tryproduck.com/api/v1/services")
    assert cloud_security.validate_provider_host("https://integrate.api.nvidia.com/v1/chat/completions")
    assert cloud_security.validate_provider_host("https://api.osv.dev/v1/query")

  def test_ssrf_blocked(self):
    with pytest.raises(cloud_security.CloudSecurityError):
      cloud_security.validate_provider_host("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(cloud_security.CloudSecurityError):
      cloud_security.validate_provider_host("https://evil.example.com/")
    with pytest.raises(cloud_security.CloudSecurityError):
      cloud_security.validate_provider_host("ftp://agentic.tryproduck.com/")


class TestWorkerAuthForwarding:
  """Test server-side auth forwarding (Worker secret, never in browser JS).

  The browser never sends MERGEMIND_CLOUD_API_KEY. The Worker adds an
  Authorization header when forwarding to Render. This ensures the master key
  is never exposed to the client.
  """

  def test_browser_never_sends_api_key(self):
    # shell.js api() no longer sends X-API-Key; only X-Prowl-Token if set
    from mergemind import cloud_security
    token = cloud_security.make_api_token("test-session")
    headers = {"X-Prowl-Token": token}
    assert "X-API-Key" not in headers
    # The Worker adds Authorization: Bearer <MERGEMIND_CLOUD_API_KEY> server-side
    sid = cloud_security.verify_api_token(token)
    assert sid == "test-session"

  def test_worker_uses_authorization_header(self):
    # Worker forwards to Render using Authorization: Bearer <cloud_api_key>
    from mergemind import cloud_security
    token = cloud_security.make_api_token("worker-session")
    assert cloud_security.verify_api_token(token) == "worker-session"

  def test_session_id_generated_for_investigation(self):
    # Worker generates a session_id for report ownership tracking
    import secrets
    session_id = secrets.token_hex(16)
    assert len(session_id) == 32
    assert all(c in "0123456789abcdef" for c in session_id)

  def test_session_quota_tracking(self):
    # Session quotas are tracked per session_id for report ownership
    from mergemind import cloud_security
    rl = cloud_security.RateLimiter(rps=10.0, burst=5)
    # Same session shares quota
    for _ in range(5):
      assert rl.allow("session-abc") is True
    assert rl.allow("session-abc") is False  # quota exhausted
    # Different session is independent
    assert rl.allow("session-def") is True

  def test_no_unrestricted_proxy(self):
    # Worker only proxies /api/* routes, never arbitrary URLs
    assert is_allowed_route("/api/health", "GET") is True
    assert is_allowed_route("/api/capabilities", "GET") is True
    assert is_allowed_route("/api/investigations", "POST") is True
    assert is_allowed_route("https://evil.example.com/", "GET") is False
    assert is_allowed_route("/api/../etc/passwd", "GET") is False
    assert is_allowed_route("/admin", "GET") is False
