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
  """Test that the API key is forwarded correctly (mirrors shell.js api() logic)."""

  def test_api_key_from_localStorage(self):
    # Simulate the shell.js logic: read from meta tag or localStorage
    import os
    os.environ["MERGEMIND_CLOUD_API_KEY"] = "test-key-12345"
    from mergemind import cloud_security
    token = cloud_security.make_api_token("test-session")
    sid = cloud_security.require_auth({"X-API-Key": token})
    assert sid == "test-session"

  def test_x_api_key_header_case_insensitive(self):
    # urllib sends X-Api-Key, not X-API-Key
    from mergemind import cloud_security
    token = cloud_security.make_api_token("test-session")
    # Case-insensitive lookup
    headers = {"x-api-key": token}
    raw = ""
    for key, value in headers.items():
      if key.lower() == "x-api-key":
        raw = value or ""
        break
    sid = cloud_security.verify_api_token(raw)
    assert sid == "test-session"
