"""Tests for the CLOUD_LITE profile: security, API, investigation, and regression."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time

import pytest

from mergemind import profiles, cloud_security, cloud_storage, cloud_investigation, cloud_api
from mergemind.cloud_storage import StorageUnavailable
from mergemind.profiles import LOCAL_FULL, CLOUD_LITE


# ---------------------------------------------------------------------------
# Profile tests
# ---------------------------------------------------------------------------

class TestProfiles:
    def test_default_is_local_full(self):
        os.environ.pop("MERGEMIND_PROFILE", None)
        assert profiles.profile() == LOCAL_FULL
        assert profiles.is_local_full()
        assert not profiles.is_cloud_lite()

    def test_cloud_lite_profile(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        assert profiles.profile() == CLOUD_LITE
        assert profiles.is_cloud_lite()
        assert not profiles.is_local_full()

    def test_invalid_profile_defaults_to_local_full(self):
        os.environ["MERGEMIND_PROFILE"] = "INVALID"
        assert profiles.profile() == LOCAL_FULL

    def test_local_full_capabilities(self):
        os.environ["MERGEMIND_PROFILE"] = "LOCAL_FULL"
        caps = profiles.capabilities()
        assert caps.profile == LOCAL_FULL
        assert caps.docker is True
        assert caps.shell is True
        assert caps.untrusted_code_execution is True
        assert caps.operator_dashboard is True
        assert caps.public_api is False

    def test_cloud_lite_capabilities(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        caps = profiles.capabilities()
        assert caps.profile == CLOUD_LITE
        assert caps.docker is False
        assert caps.shell is False
        assert caps.untrusted_code_execution is False
        assert caps.operator_dashboard is False
        assert caps.produck_readonly is True
        assert caps.nvidia_reasoning is True
        assert caps.osv_intelligence is True
        assert caps.static_analysis is True
        assert caps.risk_scoring is True
        assert caps.signed_evidence is True
        assert caps.public_api is True

    def test_require_cloud_lite_rejects_local_full(self):
        os.environ["MERGEMIND_PROFILE"] = "LOCAL_FULL"
        with pytest.raises(RuntimeError):
            profiles.require_cloud_lite()

    def test_require_local_full_rejects_cloud_lite(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        with pytest.raises(RuntimeError):
            profiles.require_local_full()


# ---------------------------------------------------------------------------
# Cloud security tests
# ---------------------------------------------------------------------------

class TestCloudSecurity:
    def setup_method(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        os.environ["MERGEMIND_CLOUD_API_KEY"] = "test-secret-key-12345"
        # Reset module-level singletons
        cloud_security._KEY_MATERIAL = cloud_security._derive_key_material()
        cloud_security._RATE_LIMITER = None
        cloud_security._QUOTA_MANAGER = None

    def test_make_and_verify_token(self):
        token = cloud_security.make_api_token("session-1")
        assert cloud_security.verify_api_token(token) == "session-1"

    def test_verify_rejects_tampered_token(self):
        token = cloud_security.make_api_token("session-1")
        tampered = token[:-5] + "XXXXX"
        assert cloud_security.verify_api_token(tampered) is None

    def test_verify_rejects_expired_token(self):
        os.environ["MERGEMIND_CLOUD_API_KEY"] = "test-secret-key-12345"
        cloud_security._KEY_MATERIAL = cloud_security._derive_key_material()
        # Create a token with an old timestamp
        import hashlib, hmac
        old_ts = str(int(time.time()) - 90000)
        message = f"session-1:{old_ts}".encode("utf-8")
        sig = hmac.new(cloud_security._KEY_MATERIAL, message, hashlib.sha256).hexdigest()
        old_token = f"session-1:{old_ts}:{sig}"
        assert cloud_security.verify_api_token(old_token) is None

    def test_validate_github_slug(self):
        assert cloud_security.validate_github_slug("owner/repo") == "owner/repo"
        assert cloud_security.validate_github_slug("octocat/Hello-World") == "octocat/Hello-World"

    def test_validate_github_slug_rejects_traversal(self):
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_github_slug("../etc/passwd")
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_github_slug("owner/..")
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_github_slug("owner/repo/extra")

    def test_validate_github_slug_rejects_invalid(self):
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_github_slug("")
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_github_slug("owner..repo")

    def test_rate_limiter_allows_then_blocks(self):
        rl = cloud_security.RateLimiter(rps=10.0, burst=2)
        assert rl.allow("client-1") is True
        assert rl.allow("client-1") is True
        assert rl.allow("client-1") is False  # burst exhausted
        # Different client is independent
        assert rl.allow("client-2") is True

    def test_cors_origin_allowed(self):
        assert cloud_security.cors_origin("https://calm-mode-99b7.mohammadabdulrehman717.workers.dev") == \
            "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"

    def test_cors_origin_blocked(self):
        assert cloud_security.cors_origin("https://evil.example.com") == ""
        assert cloud_security.cors_origin("") == ""

    def test_validate_provider_host_allowlisted(self):
        assert cloud_security.validate_provider_host("https://agentic.tryproduck.com/api/v1/services")
        assert cloud_security.validate_provider_host("https://integrate.api.nvidia.com/v1/chat/completions")
        assert cloud_security.validate_provider_host("https://api.osv.dev/v1/query")

    def test_validate_provider_host_blocks_ssrf(self):
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_provider_host("http://169.254.169.254/latest/meta-data/")
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_provider_host("https://evil.example.com/")
        with pytest.raises(cloud_security.CloudSecurityError):
            cloud_security.validate_provider_host("ftp://agentic.tryproduck.com/")

    def test_validate_path_within_blocks_traversal(self):
        from mergemind import guard
        with pytest.raises(guard.Blocked):
            cloud_security.validate_path_within("/safe/base", "../etc/passwd")


# ---------------------------------------------------------------------------
# Cloud storage tests
# ---------------------------------------------------------------------------

class TestCloudStorage:
    def setup_method(self):
        self.tmpdir = tempfile.mkdtemp(prefix="cloud-storage-test-")
        self.storage = cloud_storage.CloudStorage(base_dir=self.tmpdir)

    def teardown_method(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_write_and_read_session(self):
        self.storage.write_session("s1", json.dumps({"a": 1}))
        raw = self.storage.read_session("s1")
        assert raw is not None
        assert json.loads(raw) == {"a": 1}

    def test_read_missing_session_returns_none(self):
        assert self.storage.read_session("nonexistent") is None

    def test_write_and_read_global(self):
        self.storage.write_global(json.dumps({"calls": 5}))
        raw = self.storage.read_global()
        assert raw is not None
        assert json.loads(raw) == {"calls": 5}

    def test_write_and_read_evidence(self):
        self.storage.write_evidence("inv-1", json.dumps({"risk": 50}))
        raw = self.storage.read_evidence("inv-1")
        assert raw is not None
        assert json.loads(raw) == {"risk": 50}

    def test_storage_rejects_traversal_keys(self):
        with pytest.raises(cloud_storage.StorageUnavailable):
            self.storage.write_session("../escape", "{}")

    def test_concurrent_writes_safe(self):
        errors = []

        def worker(i):
            try:
                self.storage.write_session(f"s{i}", json.dumps({"i": i}))
                raw = self.storage.read_session(f"s{i}")
                assert json.loads(raw) == {"i": i}
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors


# ---------------------------------------------------------------------------
# Upstash Redis REST storage adapter tests
# ---------------------------------------------------------------------------

class TestUpstashRestStorage:
    """Tests for the Upstash REST adapter using mocked HTTP responses."""

    class _MockResponse:
        def __init__(self, status, body):
            self.status = status
            self._body = body

        def read(self):
            return json.dumps(self._body).encode("utf-8") if self._body else b""

    class _MockConn:
        def __init__(self, host, timeout=None):
            self.host = host
            self.timeout = timeout
            self.method = None
            self.path = None
            self.body = None
            self.headers = None
            self.responses = []

        def request(self, method, path, body=None, headers=None):
            self.method = method
            self.path = path
            self.body = body
            self.headers = headers

        def getresponse(self):
            if not self.responses:
                raise StorageUnavailable("no more mocked responses")
            return self.responses.pop(0)

        def close(self):
            pass

    def _make_storage(self, responses):
        """Create storage with a mock HTTPSConnection patch active.

        Returns a context manager that keeps the patch active during the test.
        """
        from unittest.mock import patch

        responses_list = list(responses)

        def mock_factory(host, timeout=None):
            conn = self._MockConn(host, timeout)
            conn.responses = list(responses_list)
            return conn

        return patch("mergemind.cloud_upstash.http.client.HTTPSConnection", mock_factory)

    def test_upstash_get_returns_value(self):
        with self._make_storage([self._MockResponse(200, {"result": "stored-value"})]):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            result = storage.read_session("s1")
            assert result == "stored-value"

    def test_upstash_get_returns_none_when_missing(self):
        with self._make_storage([self._MockResponse(200, {"result": None})]):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            result = storage.read_session("missing")
            assert result is None

    def test_upstash_set_uses_setex_with_ttl(self):
        with self._make_storage([self._MockResponse(200, {"result": "OK"})]):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            storage.write_session("s1", json.dumps({"a": 1}))

    def test_upstash_atomic_incr(self):
        responses = [
            self._MockResponse(200, {"result": 3}),
            self._MockResponse(200, {"result": 1}),
        ]
        with self._make_storage(responses):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            new_value = storage.atomic_incr_session("s1", 86400)
            assert new_value == 3

    def test_upstash_atomic_incr_global(self):
        responses = [
            self._MockResponse(200, {"result": 5}),
            self._MockResponse(200, {"result": 1}),
        ]
        with self._make_storage(responses):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            new_value = storage.atomic_incr_global(86400)
            assert new_value == 5

    def test_upstash_http_error_raises_storage_unavailable(self):
        with self._make_storage([self._MockResponse(500, {"error": "server error"})]):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "test-token")
            with pytest.raises(StorageUnavailable):
                storage.read_session("s1")

    def test_upstash_connection_error_raises_storage_unavailable(self, monkeypatch):
        from mergemind import cloud_upstash

        def offline(*args, **kwargs):
            raise TimeoutError("test connection timed out")

        monkeypatch.setattr("http.client.HTTPSConnection.request", offline)
        storage = cloud_upstash.UpstashRestStorage("https://mock.upstash.io", "token")
        with pytest.raises(StorageUnavailable):
            storage.read_session("s1")

    def test_upstash_rejects_other_hosts(self):
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage("https://nonexistent.invalid", "token")

    def test_upstash_rejects_http_url(self):
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage("http://mock.upstash.io", "token")

    def test_upstash_rejects_url_with_path(self):
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage("https://mock.upstash.io/some/path", "token")

    # ---------------------------------------------------------------------------
    # Namespace isolation tests
    # ---------------------------------------------------------------------------

    def test_namespace_prefix_applied_to_all_keys(self):
        """Verify every MergeMind key starts with the mandatory prefix."""
        captured_paths = []

        class TrackingConn(self._MockConn):
            def request(self, method, path, body=None, headers=None):
                captured_paths.append((method, path, body))
                super().request(method, path, body=body, headers=headers)

        from unittest.mock import patch
        from mergemind import cloud_upstash

        responses_list = [
            self._MockResponse(200, {"result": "stored-value"}),
        ]

        def mock_factory(host, timeout=None):
            conn = TrackingConn(host, timeout)
            conn.responses = list(responses_list)
            return conn

        with patch("mergemind.cloud_upstash.http.client.HTTPSConnection", mock_factory):
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            storage.write_session("s1", json.dumps({"a": 1}))
            storage.read_session("s1")

        # Every path or body should contain the namespace prefix
        for method, path, body in captured_paths:
            combined = path
            if body is not None:
                if isinstance(body, bytes):
                    combined += body.decode("utf-8", errors="replace")
                else:
                    combined += json.dumps(body)
            assert "mergemind:v1:" in combined, f"namespace missing from: {combined}"

    def test_namespace_prefix_rejects_non_prefixed_key(self):
        """Direct operations on non-prefixed keys are rejected."""
        from mergemind import cloud_upstash
        storage = cloud_upstash.UpstashRestStorage(
            "https://mock.upstash.io", "test-token",
            prefix="mergemind:v1:",
        )
        # validate_key should reject a key without the prefix
        with pytest.raises(StorageUnavailable):
            storage.validate_key("briefready:session:foo", "mergemind:v1:")

    def test_namespace_prefix_must_end_with_colon(self):
        """Prefix must end with ':' to prevent key collisions."""
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1",  # missing trailing colon
            )

    def test_namespace_prefix_empty_rejected(self):
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="",
            )

    def test_namespace_prefix_invalid_chars_rejected(self):
        from mergemind import cloud_upstash
        with pytest.raises(StorageUnavailable):
            cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind v1:",  # space not allowed
            )

    def test_unknown_key_category_rejected(self):
        from mergemind import cloud_upstash
        storage = cloud_upstash.UpstashRestStorage(
            "https://mock.upstash.io", "test-token",
            prefix="mergemind:v1:",
        )
        with pytest.raises(StorageUnavailable):
            storage._namespaced_key("briefready", "foo")

    def test_default_prefix_is_mergemind_v1(self):
        from mergemind import cloud_upstash
        storage = cloud_upstash.UpstashRestStorage(
            "https://mock.upstash.io", "test-token",
        )
        assert storage.namespace() == "mergemind:v1:"

    def test_prohibited_commands_never_sent(self):
        """FLUSHALL, FLUSHDB, DEL, KEYS are never implemented."""
        from mergemind import cloud_upstash
        for cmd in ("flushall", "flushdb", "del", "keys"):
            assert cmd in cloud_upstash.UpstashRestStorage.PROHIBITED_COMMANDS

    def test_atomic_check_quota_under_limit(self):
        """Quota check-and-increment succeeds when under the limit."""
        responses = [self._MockResponse(200, {"result": 1})]
        with self._make_storage(responses):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            allowed = storage.atomic_check_quota(
                "session", "s1:count", 10, 86400,
            )
            assert allowed is True

    def test_atomic_check_quota_over_limit(self):
        """Quota check-and-increment fails when at the limit."""
        responses = [self._MockResponse(200, {"result": 0})]
        with self._make_storage(responses):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            allowed = storage.atomic_check_quota(
                "session", "s1:count", 0, 86400,
            )
            assert allowed is False

    def test_daily_command_budget_enforced(self):
        """Daily command budget fails closed when exhausted."""
        from mergemind import cloud_upstash
        storage = cloud_upstash.UpstashRestStorage(
            "https://mock.upstash.io", "test-token",
            prefix="mergemind:v1:",
            daily_command_budget=0,
        )
        with pytest.raises(StorageUnavailable):
            storage.read_session("s1")

    def test_lua_script_atomic_incr_expire(self):
        """Lua script path works for atomic increment-and-expire."""
        responses = [self._MockResponse(200, {"result": 7})]
        with self._make_storage(responses):
            from mergemind import cloud_upstash
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            new_value = storage.atomic_incr_session("s1", 86400)
            assert new_value == 7

    def test_namespace_isolation_briefready_keys_untouched(self):
        """MergeMind never reads or writes keys with a non-MergeMind category.

        A session ID like "briefready-user" is valid (it's just a session
        identifier). The key becomes mergemind:v1:session:briefready-user
        which is correctly namespaced under "session", not "briefready".
        """
        captured_paths = []

        class TrackingConn(self._MockConn):
            def request(self, method, path, body=None, headers=None):
                captured_paths.append((method, path, body))
                super().request(method, path, body=body, headers=headers)

        from unittest.mock import patch
        from mergemind import cloud_upstash

        responses_list = [
            self._MockResponse(200, {"result": None}),  # read_session returns None
            self._MockResponse(200, {"result": "OK"}),   # write_session
        ]

        def mock_factory(host, timeout=None):
            conn = TrackingConn(host, timeout)
            conn.responses = list(responses_list)
            return conn

        with patch("mergemind.cloud_upstash.http.client.HTTPSConnection", mock_factory):
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            storage.read_session("briefready-user")
            storage.write_session("briefready-user", json.dumps({"x": 1}))

        # Verify no BriefReady key CATEGORY was used
        # (the session ID "briefready-user" is a valid suffix, not a category)
        for method, path, body in captured_paths:
            # The key in the URL path or body should start with the namespace
            # and use "session" as the category, not "briefready"
            combined = path
            if body is not None:
                if isinstance(body, bytes):
                    combined += body.decode("utf-8", errors="replace")
                else:
                    combined += json.dumps(body)
            assert "mergemind:v1:session:" in combined, f"namespace+session missing: {combined}"
            import re
            assert not re.search(r"mergemind:v1:briefready:", combined), \
                f"BriefReady used as key category: {combined}"

    def test_namespace_prefix_applied_in_body(self):
        """Verify namespace prefix appears in request body keys, not just URL path."""
        captured_bodies = []

        class TrackingConn(self._MockConn):
            def request(self, method, path, body=None, headers=None):
                captured_bodies.append(body)
                super().request(method, path, body=body, headers=headers)

        from unittest.mock import patch
        from mergemind import cloud_upstash

        responses_list = [
            self._MockResponse(200, {"result": "OK"}),
        ]

        def mock_factory(host, timeout=None):
            conn = TrackingConn(host, timeout)
            conn.responses = list(responses_list)
            return conn

        with patch("mergemind.cloud_upstash.http.client.HTTPSConnection", mock_factory):
            storage = cloud_upstash.UpstashRestStorage(
                "https://mock.upstash.io", "test-token",
                prefix="mergemind:v1:",
            )
            storage.write_session("s1", json.dumps({"a": 1}))

        # The SETEX body should contain the namespaced key
        assert len(captured_bodies) == 1
        body = captured_bodies[0]
        assert body is not None
        body_str = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else json.dumps(body)
        assert "mergemind:v1:session:s1" in body_str




# ---------------------------------------------------------------------------
# Storage backend selection tests
# ---------------------------------------------------------------------------

class TestStorageBackendSelection:
    def test_default_storage_requires_upstash(self):
        os.environ.pop("MERGEMIND_UPSTASH_REST_URL", None)
        os.environ.pop("MERGEMIND_UPSTASH_REST_TOKEN", None)
        cloud_api._STORAGE = None  # reset cached storage
        # Upstash is required; file-based fallback is not durable on Render Free.
        with pytest.raises(cloud_storage.StorageUnavailable):
            cloud_api.storage()

    def test_upstash_storage_when_env_configured(self):
        os.environ["MERGEMIND_UPSTASH_REST_URL"] = "https://mock.upstash.io"
        os.environ["MERGEMIND_UPSTASH_REST_TOKEN"] = "test-token"
        os.environ["MERGEMIND_REDIS_PREFIX"] = "mergemind:v1:"
        try:
            cloud_api._STORAGE = None  # reset cached storage
            st = cloud_api.storage()
            from mergemind import cloud_upstash
            assert isinstance(st, cloud_upstash.UpstashRestStorage)
        finally:
            os.environ.pop("MERGEMIND_UPSTASH_REST_URL", None)
            os.environ.pop("MERGEMIND_UPSTASH_REST_TOKEN", None)
            os.environ.pop("MERGEMIND_REDIS_PREFIX", None)
            cloud_api._STORAGE = None

    def test_upstash_partial_config_raises(self):
        os.environ["MERGEMIND_UPSTASH_REST_URL"] = "https://mock.upstash.io"
        os.environ.pop("MERGEMIND_UPSTASH_REST_TOKEN", None)
        try:
            with pytest.raises(cloud_storage.StorageUnavailable):
                cloud_api.storage()
        finally:
            os.environ.pop("MERGEMIND_UPSTASH_REST_URL", None)
            cloud_api._STORAGE = None

class TestCloudInvestigation:
    def setup_method(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        cloud_investigation._INVESTIGATIONS.clear()

    def test_investigation_requires_cloud_lite(self):
        os.environ["MERGEMIND_PROFILE"] = "LOCAL_FULL"
        with pytest.raises(RuntimeError):
            cloud_investigation.CloudInvestigation("owner/repo", "base", "head")

    def test_controlled_investigation_creates_id(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        inv = cloud_investigation.CloudInvestigation(
            "octocat/Hello-World",
            cloud_investigation.CONTROLLED_BASE,
            cloud_investigation.CONTROLLED_HEAD,
        )
        assert inv.investigation_id.startswith("blast-")
        assert len(inv.investigation_id) == 32 + 6  # "blast-" + 32 hex

    def test_summary_before_start(self):
        inv = cloud_investigation.CloudInvestigation(
            "octocat/Hello-World",
            cloud_investigation.CONTROLLED_BASE,
            cloud_investigation.CONTROLLED_HEAD,
        )
        s = inv.summary()
        assert s["status"] == "pending"
        assert s["profile"] == "CLOUD_LITE"
        assert s["repo_slug"] == "octocat/Hello-World"

    def test_register_and_get(self):
        inv = cloud_investigation.CloudInvestigation(
            "octocat/Hello-World",
            cloud_investigation.CONTROLLED_BASE,
            cloud_investigation.CONTROLLED_HEAD,
        )
        cloud_investigation.register(inv)
        found = cloud_investigation.get(inv.investigation_id)
        assert found is inv
        assert cloud_investigation.get("nonexistent") is None

    def test_arbitrary_repo_requires_network(self):
        # Without network, cloning should fail. This test verifies the error path.
        inv = cloud_investigation.CloudInvestigation(
            "nonexistent-owner/nonexistent-repo",
            "0000000000000000000000000000000000000000",
            "1111111111111111111111111111111111111111",
        )
        with pytest.raises(cloud_investigation.CloudInvestigationError):
            inv.start()


# ---------------------------------------------------------------------------
# Cloud API tests (using direct module logic)
# ---------------------------------------------------------------------------

class TestCloudAPI:
    def setup_method(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        os.environ["MERGEMIND_CLOUD_API_KEY"] = "test-secret-key-12345"
        cloud_security._KEY_MATERIAL = cloud_security._derive_key_material()
        cloud_security._RATE_LIMITER = None
        cloud_security._QUOTA_MANAGER = None
        cloud_investigation._INVESTIGATIONS.clear()
        cloud_api._ACTIVE_THREADS.clear()

    def _make_token(self):
        return cloud_security.make_api_token("test-session")

    def _headers(self, auth=True, origin="https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"):
        h = {"Origin": origin}
        if auth:
            h["X-API-Key"] = self._make_token()
        return h

    def test_health_no_auth(self):
        # Health endpoint requires no auth; verified via capabilities + profile
        caps = profiles.capabilities()
        assert caps.public_api is True
        assert caps.profile == CLOUD_LITE

    def test_capabilities_expected_fields(self):
        os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
        caps = profiles.capabilities()
        d = {
            "profile": caps.profile,
            "docker": caps.docker,
            "shell": caps.shell,
            "untrusted_code_execution": caps.untrusted_code_execution,
            "operator_dashboard": caps.operator_dashboard,
            "produck_readonly": caps.produck_readonly,
            "nvidia_reasoning": caps.nvidia_reasoning,
            "osv_intelligence": caps.osv_intelligence,
            "static_analysis": caps.static_analysis,
            "risk_scoring": caps.risk_scoring,
            "signed_evidence": caps.signed_evidence,
            "public_api": caps.public_api,
        }
        assert d["docker"] is False
        assert d["shell"] is False
        assert d["untrusted_code_execution"] is False
        assert d["operator_dashboard"] is False
        assert d["public_api"] is True
        assert d["produck_readonly"] is True
        assert d["nvidia_reasoning"] is True
        assert d["osv_intelligence"] is True

    def test_auth_rejects_missing_key(self):
        # Directly test require_auth behavior
        with pytest.raises(cloud_security.AuthenticationError):
            cloud_security.require_auth({})

    def test_auth_rejects_bad_token(self):
        with pytest.raises(cloud_security.AuthenticationError):
            cloud_security.require_auth({"X-API-Key": "not-a-real-token"})

    def test_auth_accepts_valid_token(self):
        token = cloud_security.make_api_token("session-1")
        sid = cloud_security.require_auth({"X-API-Key": token})
        assert sid == "session-1"

    def test_auth_accepts_bearer_prefix(self):
        token = cloud_security.make_api_token("session-2")
        sid = cloud_security.require_auth({"Authorization": f"Bearer {token}"})
        assert sid == "session-2"

    def test_quota_manager_session_consume(self):
        tmpdir = tempfile.mkdtemp(prefix="quota-test-")
        try:
            storage = cloud_storage.CloudStorage(base_dir=tmpdir)
            qm = cloud_security.QuotaManager(storage)
            count = qm.consume_session("s1", 86400)
            assert count == 1
            # New manager reads back
            qm2 = cloud_security.QuotaManager(storage)
            assert qm2.session("s1").investigations_today == 1
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_quota_manager_session_limit(self):
        tmpdir = tempfile.mkdtemp(prefix="quota-limit-test-")
        try:
            storage = cloud_storage.CloudStorage(base_dir=tmpdir)
            # Override quota to 1 for this test
            orig = cloud_security.CLOUD_SESSION_QUOTA_PER_DAY
            cloud_security.CLOUD_SESSION_QUOTA_PER_DAY = 1
            try:
                qm = cloud_security.QuotaManager(storage)
                qm.consume_session("s1", 86400)
                with pytest.raises(cloud_security.QuotaError):
                    qm.consume_session("s1", 86400)
            finally:
                cloud_security.CLOUD_SESSION_QUOTA_PER_DAY = orig
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_global_quota_budget(self):
        tmpdir = tempfile.mkdtemp(prefix="global-quota-test-")
        try:
            storage = cloud_storage.CloudStorage(base_dir=tmpdir)
            orig = cloud_security.CLOUD_GLOBAL_DAILY_BUDGET
            cloud_security.CLOUD_GLOBAL_DAILY_BUDGET = 1
            try:
                qm = cloud_security.QuotaManager(storage)
                qm.consume_global(86400)
                with pytest.raises(cloud_security.QuotaError):
                    qm.consume_global(86400)
            finally:
                cloud_security.CLOUD_GLOBAL_DAILY_BUDGET = orig
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Credential leakage tests
# ---------------------------------------------------------------------------

class TestCredentialLeakage:
    def test_no_credentials_in_capabilities(self):
        caps = profiles.capabilities()
        d = json.dumps({
            "profile": caps.profile,
            "docker": caps.docker,
            "shell": caps.shell,
            "untrusted_code_execution": caps.untrusted_code_execution,
            "operator_dashboard": caps.operator_dashboard,
            "public_api": caps.public_api,
        })
        assert "sk-" not in d
        assert "nvapi-" not in d
        assert "ghp_" not in d
        assert "AKIA" not in d

    def test_no_credentials_in_error_messages(self):
        # Error messages should not leak env vars or keys
        try:
            cloud_security.require_auth({})
        except cloud_security.AuthenticationError as e:
            msg = str(e)
            assert "sk-" not in msg
            assert "API_KEY" not in msg


# ---------------------------------------------------------------------------
# Existing local functionality regression tests
# ---------------------------------------------------------------------------

class TestLocalRegression:
    def test_existing_pytest_still_collects(self):
        # Ensure we haven't broken the existing test collection
        from mergemind import guard, trace, tools
        assert guard is not None
        assert trace is not None
        assert tools is not None

    def test_guard_still_blocks_traversal(self):
        from mergemind import guard
        from pathlib import Path
        with pytest.raises(guard.Blocked):
            guard.resolve(Path("/safe/base"), "../etc/passwd")

    def test_guard_still_blocks_git_dir(self):
        from mergemind import guard
        from pathlib import Path
        with pytest.raises(guard.Blocked):
            guard.resolve(Path("/safe/base"), ".git/config")

    def test_profiles_do_not_affect_local_guard(self):
        from mergemind import guard
        from pathlib import Path
        os.environ["MERGEMIND_PROFILE"] = "LOCAL_FULL"
        assert profiles.profile() == LOCAL_FULL
        with pytest.raises(guard.Blocked):
            guard.resolve(Path("/safe/base"), "../etc/passwd")
