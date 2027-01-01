"""Secure public API server for the CLOUD_LITE profile.

Built exclusively on the Python standard library (http.server, threading,
hmac, hashlib, json) so it fits within Render Free's 512 MB RAM without
installing Flask, FastAPI, or other heavy frameworks.

The existing operator dashboard (dashboard.py) is NOT exposed. This is a
separate, minimal API with authentication, rate limiting, CORS restrictions,
quota enforcement, and input validation.

Endpoints:
  GET    /health                         - public, no auth
  GET    /capabilities                   - public, no auth
  POST   /investigations                 - auth required, rate limited
  GET    /investigations/{id}            - auth required
  GET    /investigations/{id}/findings   - auth required
  GET    /investigations/{id}/evidence   - auth required
  OPTIONS  /*                            - CORS preflight
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from mergemind import cloud_security, cloud_storage, cloud_investigation, profiles

# ---------------------------------------------------------------------------
# Storage backend selection
# ---------------------------------------------------------------------------


def _build_storage():
    """Select the durable storage backend based on environment variables.

    If MERGEMIND_UPSTASH_REST_URL and MERGEMIND_UPSTASH_REST_TOKEN are set,
    use the Upstash REST adapter (fail-closed). Upstash is required for all
    persistent quotas and investigation records on Render Free, which has no
    persistent disk.
    """
    rest_url = os.environ.get("MERGEMIND_UPSTASH_REST_URL", "").strip()
    rest_token = os.environ.get("MERGEMIND_UPSTASH_REST_TOKEN", "").strip()
    prefix = os.environ.get("MERGEMIND_REDIS_PREFIX", "").strip() or None
    daily_budget = int(os.environ.get("MERGEMIND_REDIS_DAILY_BUDGET", "1000"))

    if not rest_url or not rest_token:
        raise cloud_storage.StorageUnavailable(
            "Upstash is required for persistent quotas and investigation records. "
            "Set MERGEMIND_UPSTASH_REST_URL and MERGEMIND_UPSTASH_REST_TOKEN."
        )

    from mergemind import cloud_upstash
    return cloud_upstash.UpstashRestStorage(
        rest_url,
        rest_token,
        prefix=prefix,
        daily_command_budget=daily_budget,
    )


_STORAGE = None
_STORAGE_LOCK = threading.Lock()


def storage():
    global _STORAGE
    with _STORAGE_LOCK:
        if _STORAGE is None:
            _STORAGE = _build_storage()
        return _STORAGE


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

API_HOST = os.environ.get("MERGEMIND_API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("MERGEMIND_API_PORT", "8080"))

# Maximum concurrent investigation threads.
_MAX_INVESTIGATION_THREADS = int(
    os.environ.get("MERGEMIND_MAX_INVESTIGATION_THREADS", "1")
)
_investigation_semaphore = threading.BoundedSemaphore(_MAX_INVESTIGATION_THREADS)

# Track active investigation threads for status reporting.
_ACTIVE_THREADS: dict[str, threading.Thread] = {}
_ACTIVE_THREADS_LOCK = threading.Lock()
_REPORT_LEASE_SECONDS = 600
_ID = re.compile(r"blast-[a-f0-9]{32}")
_REPORT_ROUTE = re.compile(r"/investigations/(blast-[a-f0-9]{32})(?:/(findings|evidence))?")
_ERROR_CODES = {400: "invalid_request", 401: "unauthorized", 404: "not_found", 405: "method_not_allowed",
                409: "not_completed", 413: "payload_too_large", 429: "rate_limited", 503: "storage_unavailable"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _json_response(handler, code: int, body: dict, origin: str = "", cors: bool = True):
    if code >= 400:
        body = {"code": _ERROR_CODES.get(code, "unavailable"), **body}
    payload = json.dumps(body, ensure_ascii=True).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(payload)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    if cors and origin:
        allowed = cloud_security.cors_origin(origin)
        if allowed:
            handler.send_header("Access-Control-Allow-Origin", allowed)
            handler.send_header("Access-Control-Allow-Headers", "X-API-Key, Content-Type")
            handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.end_headers()
    handler.wfile.write(payload)


def _error_response(handler, code: int, message: str, origin: str = "", exc=None):
    _json_response(handler, code, {"error": message, "type": exc.__class__.__name__ if exc else "error"}, origin=origin)


def _read_body(handler) -> bytes:
    value = handler.headers.get("Content-Length", "0")
    if not re.fullmatch(r"[0-9]{1,10}", value) or handler.headers.get("Transfer-Encoding"):
        raise ValueError("invalid body framing")
    length = int(value)
    if length > cloud_security.CLOUD_MAX_REQUEST_BYTES:
        raise cloud_security.CloudSecurityError("request body too large")
    return handler.rfile.read(length)


def _client_id(handler) -> str:
    # Use the client IP as the rate-limit key. X-Forwarded-For is not trusted
    # because there is no reverse proxy in the threat model for this API.
    return handler.client_address[0] if handler.client_address else "unknown"


def _require_auth(handler) -> str:
    origin = handler.headers.get("Origin", "")
    try:
        session_id = cloud_security.require_auth(dict(handler.headers))
        return session_id
    except cloud_security.AuthenticationError as exc:
        _error_response(handler, 401, "authentication required", origin=origin, exc=exc)
        raise


# ---------------------------------------------------------------------------
# Request handler
# ---------------------------------------------------------------------------

class CloudAPIHandler(BaseHTTPRequestHandler):
    """Single-threaded request handler; ThreadingHTTPServer creates one per connection."""

    server_version = "MergeMind-CloudAPI/1.0"

    def log_message(self, *args):
        # Suppress default request logging to avoid leaking request details.
        pass

    def send_error(self, code, message=None, explain=None):
        if code == 501:
            code = 405
        _json_response(self, code, {"error": "method not allowed" if code == 405 else "invalid request"})

    # -- routing ----------------------------------------------------------

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        path = urlparse(self.path).path.rstrip("/")
        if path not in {"/health", "/capabilities", "/investigations"} and not _REPORT_ROUTE.fullmatch(path):
            _json_response(self, 404, {"error": "not found"}, origin=origin)
            return
        allowed = cloud_security.cors_origin(origin)
        self.send_response(204)
        if allowed:
            self.send_header("Access-Control-Allow-Origin", allowed)
            self.send_header("Access-Control-Allow-Headers", "X-API-Key, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        origin = self.headers.get("Origin", "")
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        if path == "/health":
            self._handle_health(origin)
            return
        if path == "/capabilities":
            self._handle_capabilities(origin)
            return

        match = _REPORT_ROUTE.fullmatch(path)
        if path != "/investigations" and not match:
            _json_response(self, 404, {"error": "not found"}, origin=origin)
            return
        try:
            session_id = _require_auth(self)
        except cloud_security.AuthenticationError:
            return

        try:
            store = storage()
            if path == "/investigations":
                ids = [item for item in store.list_investigations(session_id) if _ID.fullmatch(item)]
                _json_response(self, 200, {"investigations": ids}, origin=origin)
                return
            identifier, section = match.groups()
            raw = store.read_evidence(identifier)
            record = json.loads(raw) if raw is not None else None
            if not record or record["owner"] != session_id:
                _json_response(self, 404, {"error": "investigation not found"}, origin=origin)
                return
            summary = record["summary"]
            if summary["status"] in {"pending", "running"} and time.time() > record["lease_until"]:
                summary = {**summary, "status": "failed", "error": "The investigation was interrupted."}
            if section is None:
                _json_response(self, 200, summary, origin=origin)
            elif summary["status"] != "completed":
                _json_response(self, 409, {"error": "investigation not completed"}, origin=origin)
            else:
                _json_response(self, 200, record[section], origin=origin)
        except (cloud_storage.StorageUnavailable, ValueError, KeyError, TypeError):
            _json_response(self, 503, {"error": "investigation storage unavailable"}, origin=origin)

    def do_POST(self):
        origin = self.headers.get("Origin", "")
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        if path == "/investigations":
            try:
                session_id = _require_auth(self)
            except cloud_security.AuthenticationError:
                return
            self._handle_create_investigation(session_id, origin)
            return

        code = 405 if path in {"/health", "/capabilities"} or _REPORT_ROUTE.fullmatch(path) else 404
        _json_response(self, code, {"error": "method not allowed" if code == 405 else "not found"}, origin=origin)

    # -- endpoint handlers ------------------------------------------------

    def _handle_health(self, origin: str):
        # Health check includes storage availability (fail closed).
        storage_ok = True
        try:
            storage().probe()
        except cloud_storage.StorageUnavailable:
            storage_ok = False
        _json_response(self, 200, {
            "status": "ok" if storage_ok else "degraded",
            "profile": profiles.profile(),
            "version": "0.1.0-cloud-lite",
            "storage": "ok" if storage_ok else "unavailable",
        }, origin=origin)

    def _handle_capabilities(self, origin: str):
        caps = profiles.capabilities()
        _json_response(self, 200, {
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
            "session_owned_reports": caps.profile == "CLOUD_LITE",
            "contract_version": 1,
            "gateway_auth_configured": bool(cloud_security.CLOUD_API_KEY),
            "providers_configured": {
                "produck": bool(os.getenv("PRODUCK_API_KEY", "").strip()),
                "model": bool(os.getenv("NVIDIA_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()),
            },
            "public_api": caps.public_api,
            "max_concurrent_investigations": cloud_security.CLOUD_MAX_CONCURRENT_INVESTIGATIONS,
            "session_quota_per_day": cloud_security.CLOUD_SESSION_QUOTA_PER_DAY,
            "global_daily_budget": cloud_security.CLOUD_GLOBAL_DAILY_BUDGET,
        }, origin=origin)

    @staticmethod
    def _findings(inv):
        report = inv.report or {}
        findings = []
        security = report.get("security", {})
        for advisory in security.get("advisories", []):
            findings.append({
                "id": advisory.get("id"),
                "status": advisory.get("status"),
                "package": advisory.get("package"),
                "ecosystem": advisory.get("ecosystem"),
                "severity": advisory.get("severity"),
                "fixed_versions": advisory.get("fixed_versions", []),
                "application_impact": advisory.get("application_impact"),
                "head": advisory.get("head", []),
                "base": advisory.get("base", []),
            })
        risk = report.get("risk", {})
        readiness = report.get("readiness", {})
        return {
            "investigation_id": inv.investigation_id,
            "risk_score": risk.get("score"),
            "risk_level": risk.get("level"),
            "readiness": readiness.get("status"),
            "findings": findings,
        }

    @staticmethod
    def _evidence(inv, findings):
        report = inv.report or {}
        # Return a filtered public projection: no private paths, no credentials.
        external = report.get("external_evidence", {})
        security = report.get("security", {})
        model = report.get("model_reasoning", {})
        evidence = {
            "investigation_id": inv.investigation_id,
            "mode": report.get("mode"),
            "external_evidence": {
                "status": external.get("status"),
                "operations": [
                    {"operation": o.get("operation"), "status": o.get("status"), "evidence_id": o.get("evidence_id"),
                     "upstream_status": o.get("upstream_status")}
                    for o in external.get("operations", [])
                ],
            },
            "security": {
                "status": security.get("status"),
                "advisories": findings["findings"],
                "lookups": [
                    {"evidence_id": l.get("evidence_id"), "operation": l.get("operation"),
                     "package": l.get("package"), "version": l.get("version"),
                     "status": l.get("status")}
                    for l in security.get("lookups", [])
                ],
            },
            "risk": report.get("risk", {}),
            "readiness": report.get("readiness", {}),
            "model_reasoning": {key: model[key] for key in ("status", "http_status", "served_model", "findings")
                                if key in model},
        }
        payload = json.dumps(evidence, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        return {**evidence, "signed_export": cloud_security.sign_evidence(payload)}

    def _handle_create_investigation(self, session_id: str, origin: str):
        # Rate limit
        try:
            cloud_security.check_rate_limit(_client_id(self))
        except cloud_security.RateLimitError as exc:
            _error_response(self, 429, "rate limit exceeded", origin=origin, exc=exc)
            return

        # Parse request body
        try:
            body = _read_body(self)
        except ValueError:
            _json_response(self, 400, {"error": "invalid body framing"}, origin=origin)
            return
        except cloud_security.CloudSecurityError as exc:
            _error_response(self, 413, "request body too large", origin=origin, exc=exc)
            return

        try:
            data = json.loads(body) if body else {}
        except (ValueError, json.JSONDecodeError):
            _json_response(self, 400, {"error": "invalid JSON body"}, origin=origin)
            return

        if not isinstance(data, dict):
            _json_response(self, 400, {"error": "request body must be a JSON object"}, origin=origin)
            return
        if data.keys() - {"repo_slug", "base", "head"}:
            _json_response(self, 400, {"error": "unsupported investigation fields"}, origin=origin)
            return

        repo_slug = data.get("repo_slug", "octocat/Hello-World")
        base = data.get("base")
        head = data.get("head")

        try:
            cloud_security.validate_github_slug(repo_slug)
        except cloud_security.CloudSecurityError as exc:
            _json_response(self, 400, {"error": str(exc)}, origin=origin)
            return

        # Default to controlled fixture if base/head not provided.
        if base is None and head is None and repo_slug == cloud_investigation.CONTROLLED_REPO_SLUG:
            base = cloud_investigation.CONTROLLED_BASE
            head = cloud_investigation.CONTROLLED_HEAD
        elif not all(isinstance(value, str) and re.fullmatch(r"[a-fA-F0-9]{40}", value) for value in (base, head)):
            _json_response(self, 400, {"error": "base and head must be pinned commit SHAs"}, origin=origin)
            return

        # Concurrency check
        if not _investigation_semaphore.acquire(blocking=False):
            _json_response(self, 429, {"error": "maximum concurrent investigations reached", "code": "busy"}, origin=origin)
            return

        # Create and start investigation in a background thread.
        inv = cloud_investigation.CloudInvestigation(
            repo_slug=repo_slug, base=base, head=head, owner_session=session_id,
        )
        record = {"owner": session_id, "lease_until": time.time() + _REPORT_LEASE_SECONDS,
                  "summary": inv.summary()}
        admitted = False
        try:
            store = storage()
            ttl = max(1, int(os.environ.get("MERGEMIND_QUOTA_TTL_S", "86400")))
            session_count, global_count = store.admit_investigation(
                session_id, inv.investigation_id, json.dumps(record), cloud_security.CLOUD_SESSION_QUOTA_PER_DAY,
                cloud_security.CLOUD_GLOBAL_DAILY_BUDGET, ttl)
            if not session_count:
                quota = "global_quota" if global_count else "session_quota"
                _json_response(self, 429, {"error": "investigation quota exceeded", "code": quota}, origin=origin)
                return

            def run():
                with _ACTIVE_THREADS_LOCK:
                    _ACTIVE_THREADS[inv.investigation_id] = threading.current_thread()
                try:
                    record["summary"] = {**inv.summary(), "status": "running"}
                    store.write_evidence(inv.investigation_id, json.dumps(record))
                    inv.start()
                    record["findings"] = self._findings(inv)
                    record["evidence"] = self._evidence(inv, record["findings"])
                    record["summary"] = inv.summary()
                    store.write_evidence(inv.investigation_id, json.dumps(record))
                except Exception:
                    record.pop("findings", None)
                    record.pop("evidence", None)
                    record["summary"] = {**inv.summary(), "status": "failed", "error": "The investigation could not complete."}
                    try:
                        store.write_evidence(inv.investigation_id, json.dumps(record))
                    except cloud_storage.StorageUnavailable:
                        pass  # Readers treat stale running records as interrupted after the lease.
                finally:
                    with _ACTIVE_THREADS_LOCK:
                        _ACTIVE_THREADS.pop(inv.investigation_id, None)
                    _investigation_semaphore.release()

            threading.Thread(target=run, daemon=True, name=f"cloud-{inv.investigation_id}").start()
            admitted = True
        except cloud_storage.StorageUnavailable as exc:
            _error_response(self, 503, "investigation storage unavailable", origin=origin, exc=exc)
            return
        finally:
            if not admitted:
                _investigation_semaphore.release()

        _json_response(self, 202, {
            "investigation_id": inv.investigation_id,
            "status": "accepted",
            "message": "investigation started",
            "session_quota_remaining": max(0, cloud_security.CLOUD_SESSION_QUOTA_PER_DAY - session_count),
            "global_quota_remaining": max(0, cloud_security.CLOUD_GLOBAL_DAILY_BUDGET - global_count),
        }, origin=origin)


def cloud_investigation_profiles_active() -> int:
    with _ACTIVE_THREADS_LOCK:
        return len(_ACTIVE_THREADS)


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

def serve(host: str = API_HOST, port: int = API_PORT):
    """Start the cloud API server. Requires CLOUD_LITE profile."""
    profiles.require_cloud_lite()

    # Verify storage is available before accepting traffic (fail closed).
    try:
        storage()
    except cloud_storage.StorageUnavailable as exc:
        print(f"cloud API: storage unavailable, refusing to start: {exc}")
        raise

    server = ThreadingHTTPServer((host, port), CloudAPIHandler)
    print(f"cloud API: http://{host}:{port} (profile={profiles.profile()})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return server
