"""Typed, read-only Produck REST client shared by the CLI, dashboard and future analyses."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import math
import os
import re
import time
from urllib.parse import quote

from mergemind.produck import transport
from mergemind.produck.policy import (
    ALLOWLIST, Operation, ProduckError, check_arguments, operation, read_parameters, validate_values,
)
from mergemind.produck.redaction import Redactor
from mergemind.trace import Cancelled, Trace, assert_live, epoch

_PREFIX = "/api/v1"
_RETRYABLE = {408, 429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3
_ROUTER_TIMEOUT = 15.0
_ATTEMPT_TIMEOUT = 7.0
_MAX_RETRY_WAIT = 3.0
_AUTH_POLICY = {"public", "managed", "instant"}
_AUTH_STATUS = {"public", "connect_required", "connected", "ready", "instant", "unavailable", "configured"}


def execution_mode() -> str:
    return "replay" if os.environ.get("PROWL_BACKEND", "").strip().lower() == "replay" else "live"


@dataclass(frozen=True)
class Execution:
    provider: str
    operation: str
    route_id: str
    mode: str
    upstream_status: int
    duration_ms: int
    body_truncated: bool
    evidence_refs: tuple[str, ...]
    body: dict | list = field(repr=False)
    request_ids: tuple[str, ...] = ()


def _retry_seconds(value) -> float | None:
    if not isinstance(value, str) or len(value) > 100:
        return None
    try:
        delta = float(value)
    except ValueError:
        try:
            instant = parsedate_to_datetime(value)
            delta = (instant - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return min(max(0.0, delta), 86_400.0) if math.isfinite(delta) else None


def _error(status: int, data: dict, retry_after: float | None, *, upstream: bool = False) -> ProduckError:
    router_error = None
    if status == 429:
        code = "rate_limited"
    elif not upstream and status in (401, 403):
        if data.get("error") == "unauthenticated_access":
            code = "provider_connection_required"
            router_error = "unauthenticated_access"
        else:
            code = "router_auth_failed"
    else:
        code = "provider_failure" if upstream else "router_failure"
    return ProduckError(code, retry_after=retry_after, router_error=router_error,
                        **{"upstream_status" if upstream else "status": status})


def _decode(body: bytes) -> dict:
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        raise ProduckError("malformed_response") from None
    if not isinstance(result, dict):
        raise ProduckError("malformed_response")
    return result


def _sleep(delay: float, run_epoch: int) -> None:
    until = time.monotonic() + delay
    while (remaining := until - time.monotonic()) > 0:
        assert_live(run_epoch, "Produck retry")
        time.sleep(min(remaining, 0.02))


def _check_body(name: str, body, path: dict) -> None:
    list_ops = {"github.pulls", "github.pull_files", "github.pull_commits", "github.issues",
                "sentry.organizations", "sentry.issues"}
    if name in list_ops:
        valid = isinstance(body, list) and all(isinstance(row, dict) for row in body)
    else:
        valid = isinstance(body, dict)
    if valid and name == "github.repository":
        returned = body.get("full_name")
        valid = isinstance(returned, str) and returned.casefold() == f"{path['owner']}/{path['repo']}".casefold()
    if valid and name == "github.pull":
        valid = type(body.get("number")) is int and body["number"] == path["pull_number"]
    if valid and name == "github.commit":
        sha = body.get("sha")
        valid = isinstance(sha, str) and sha.casefold().startswith(path["ref"].casefold())
    if valid and name == "github.compare":
        valid = isinstance(body.get("commits"), list)
    if valid and name == "vercel.deployment":
        valid = body.get("id") == path["idOrUrl"]
    envelopes = {"github.actions_runs": "workflow_runs", "github.actions_jobs": "jobs", "vercel.deployments": "deployments"}
    if valid and name in envelopes:
        rows = body.get(envelopes[name])
        valid = isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
    if not valid:
        raise ProduckError("malformed_response")


class Client:
    def __init__(self, key: str | None, *, mode: str = "live", request=transport.request):
        if mode not in {"live", "replay"}:
            raise ValueError("invalid Produck mode")
        self.mode = mode
        self._key = key.strip() if key else ""
        self._redactor = Redactor(self._key)
        self._request = request
        self._osv_schema_checked = False

    @classmethod
    def from_environment(cls, *, mode: str | None = None):
        return cls(os.environ.get("PRODUCK_API_KEY"), mode=execution_mode() if mode is None else mode)

    @property
    def configured(self) -> bool:
        return bool(self._key)

    def _api(self, method: str, path: str, payload: dict | None, run_epoch: int, *,
             provider_call: bool = False, request_ids: list[str] | None = None) -> dict:
        assert_live(run_epoch, "Produck API")
        if self.mode == "replay":
            raise ProduckError("replay_no_live_io")
        if not self.configured:
            raise ProduckError("missing_api_key")
        if not re.fullmatch(r"[!-~]{1,1024}", self._key):
            raise ProduckError("invalid_api_key")
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self._key}"}
        raw = None
        if payload is not None:
            raw = json.dumps(payload, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        deadline = time.monotonic() + _ROUTER_TIMEOUT
        for attempt in range(_MAX_ATTEMPTS):
            assert_live(run_epoch, "Produck API")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProduckError("timeout")
            try:
                res = self._request(method, _PREFIX + path, headers, raw,
                                    min(remaining, _ATTEMPT_TIMEOUT), run_epoch)
            except TimeoutError:
                error, retryable = ProduckError("timeout"), True
            except transport.ResponseTooLarge:
                raise ProduckError("response_too_large") from None
            except transport.TransportBusy:
                raise ProduckError("router_busy") from None
            except (OSError, http.client.HTTPException):
                error, retryable = ProduckError("network_error"), True
            except ValueError:
                raise ProduckError("network_error") from None
            else:
                if (request_ids is not None and (request_id := getattr(res, "request_id", None))
                        and self._redactor.text(request_id) == request_id):
                    request_ids.append(request_id)
                assert_live(run_epoch, "Produck API")
                if 200 <= res.status < 300:
                    doc = _decode(res.body)
                    if not provider_call:
                        return doc
                    upstream = doc.get("status")
                    if type(upstream) is not int or not 100 <= upstream <= 599:
                        raise ProduckError("malformed_response")
                    if 200 <= upstream < 300:
                        return doc
                    remote_headers = doc.get("headers")
                    retry = next((v for k, v in remote_headers.items() if k.casefold() == "retry-after"), None) if isinstance(remote_headers, dict) else None
                    error, retryable = _error(upstream, {}, _retry_seconds(retry), upstream=True), upstream in _RETRYABLE
                else:
                    try:
                        doc = _decode(res.body)
                    except ProduckError:
                        doc = {}
                    error = _error(res.status, doc, _retry_seconds(res.retry_after))
                    retryable = res.status in _RETRYABLE
            delay = error.retry_after if error.retry_after is not None else 0.25 * (2 ** attempt)
            if not retryable or attempt + 1 == _MAX_ATTEMPTS or delay > _MAX_RETRY_WAIT or time.monotonic() + delay >= deadline:
                raise error from None
            _sleep(delay, run_epoch)
        raise AssertionError("retry loop exhausted")

    def services(self, *, run_epoch: int | None = None) -> list[dict]:
        run_epoch = epoch() if run_epoch is None else run_epoch
        rows = self._api("GET", "/services", None, run_epoch).get("services")
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows):
            raise ProduckError("malformed_response")
        return self._redactor.json([
            {key: row[key] for key in ("id", "name", "category", "auth_mode", "route_count") if key in row}
            for row in rows
        ])

    def _search(self, provider: str, query: str, run_epoch: int, request_ids=None) -> list[dict]:
        if (not isinstance(provider, str) or not re.fullmatch(r"[a-z0-9-]{1,64}", provider)
            or not isinstance(query, str) or not query.strip() or len(query) > 240
            or self._redactor.text(query) != query or self._redactor.text(provider) != provider):
            raise ProduckError("invalid_arguments")
        document = self._api("POST", "/search", {"provider": provider, "query": query}, run_epoch, request_ids=request_ids)
        candidates = document.get("candidates")
        if not isinstance(candidates, list) or any(not isinstance(row, dict) for row in candidates):
            raise ProduckError("malformed_response")
        return candidates

    def discover(self, provider: str, query: str, *, run_epoch: int | None = None) -> list[dict]:
        run_epoch = epoch() if run_epoch is None else run_epoch
        rows = self._search(provider, query, run_epoch)
        allowed = {op.route_id for op in ALLOWLIST.values()}
        return self._redactor.json([
            {**{k: row[k] for k in ("routeId", "method", "path", "summary") if isinstance(row.get(k), str)},
             "allowlisted": isinstance(row.get("routeId"), str) and row["routeId"] in allowed}
            for row in rows
        ])

    def _inspect(self, op: Operation, run_epoch: int, request_ids=None) -> dict:
        candidates = self._search(op.provider, op.search, run_epoch, request_ids)
        if not any((row.get("routeId"), row.get("method"), row.get("path")) == (op.route_id, "GET", op.path)
                   for row in candidates):
            raise ProduckError("route_not_discovered")
        document = self._api("GET", "/routes/" + quote(op.route_id, safe=""), None, run_epoch, request_ids=request_ids)
        policy = document.get("auth_policy")
        status = document.get("auth_status")
        if not isinstance(policy, str) or policy not in _AUTH_POLICY:
            raise ProduckError("schema_mismatch")
        return {"provider": op.provider, "route_id": op.route_id, "method": "GET", "path": op.path,
                "auth_policy": policy, "auth_status": status if isinstance(status, str) and status in _AUTH_STATUS else "unknown",
                "parameters": read_parameters(op, document)}

    def inspect(self, name: str, *, run_epoch: int | None = None) -> dict:
        run_epoch = epoch() if run_epoch is None else run_epoch
        return self._redactor.json(self._inspect(operation(name), run_epoch))

    def execute(self, name: str, path: dict, *, query: dict | None = None,
                trace: Trace, run_epoch: int, public_only: bool = False) -> Execution:
        """Resolve and execute a named GET capability, recording only sanitized evidence."""
        start = time.monotonic()
        status, provider, operation_name, code, refs = "failed", None, None, None, ()
        router_status = upstream_status = None
        request_ids = []

        def elapsed():
            return round((time.monotonic() - start) * 1000)
        try:
            op = operation(name)
            provider, operation_name = op.provider, name
            path = path.copy() if isinstance(path, dict) else path
            query = {} if query is None else query.copy() if isinstance(query, dict) else query
            check_arguments(op, path, query)
            if any(isinstance(value, str) and self._redactor.text(value) != value
                   for value in (*path.values(), *query.values())):
                raise ProduckError("invalid_arguments")
            route = self._inspect(op, run_epoch, request_ids)
            if public_only and route["auth_policy"] != "public":
                raise ProduckError("route_not_public")
            validate_values(route["parameters"], path, query)
            arguments = {"route_id": op.route_id, "path_params": path}
            if query:
                arguments["query"] = query
            document = self._api("POST", "/call", arguments, run_epoch, provider_call=True, request_ids=request_ids)
            upstream_status = document["status"]
            truncated, body = document.get("body_truncated"), document.get("body")
            if document.get("route_id") != op.route_id or type(truncated) is not bool:
                raise ProduckError("malformed_response")
            _check_body(name, body, path)
            body = self._redactor.json(body)
            assert_live(run_epoch, "Produck evidence")
            resolved = op.path.format_map(path)
            refs = tuple(self._redactor.text(ref) for ref in (op.route_id, f"{provider}:GET:{resolved}"))
            status = "partial" if truncated else "ok"
            return Execution(provider, name, op.route_id, self.mode, upstream_status, elapsed(), truncated, refs, body,
                             tuple(request_ids))
        except Cancelled as exc:
            status, code = "cancelled", exc.code
            raise
        except ProduckError as exc:
            code = exc.code
            router_status, upstream_status = exc.status, exc.upstream_status or upstream_status
            raise
        finally:
            trace.log("produck_execution", provider=provider, operation=operation_name, mode=self.mode,
                      status=status, code=code, router_status=router_status, upstream_status=upstream_status,
                      duration_ms=elapsed(), evidence_refs=refs, request_ids=request_ids)

    def lookup_osv(self, ecosystem: str, package: str, version: str, *, trace: Trace, run_epoch: int) -> Execution:
        """The only POST capability is OSV's public, read-only exact-version query."""
        route_id = "osv:post:/v1/query"
        op = "osv.query"
        ids = []
        status, code, upstream = "failed", None, None
        started = time.monotonic()
        ref = f"osv:{ecosystem}:{package}@{version}"
        refs = ()
        try:
            if (not all(isinstance(item, str) for item in (ecosystem, package, version)) or len(package) > 214
                    or ecosystem not in {"PyPI", "npm"} or not re.fullmatch(r"(?:@[a-zA-Z0-9_.-]+/)?[A-Za-z0-9][A-Za-z0-9_.-]{0,199}", package)
                    or not re.fullmatch(r"[0-9][A-Za-z0-9_.+!-]{0,79}", version)
                    or self._redactor.text(ref) != ref):
                raise ProduckError("invalid_arguments")
            if not self._osv_schema_checked:
                candidates = self._search("osv", "query vulnerabilities by package and version", run_epoch, ids)
                if not any(row.get("routeId") == route_id and row.get("method") == "POST"
                           and row.get("path") == "/v1/query" for row in candidates if isinstance(row, dict)):
                    raise ProduckError("route_not_discovered")
                metadata = self._api("GET", "/routes/" + quote(route_id, safe=""), None, run_epoch, request_ids=ids)
                schema = metadata.get("schema")
                parameters = schema.get("parameters") if isinstance(schema, dict) else None
                if ((metadata.get("routeId"), metadata.get("providerId"), metadata.get("method"),
                     metadata.get("path"), metadata.get("auth_policy")) != (route_id, "osv", "POST", "/v1/query", "public")
                        or metadata.get("deprecated") is True or not isinstance(schema, dict)
                        or parameters is not None and (not isinstance(parameters, list)
                        or any(not isinstance(param, dict) or param.get("required") for param in parameters))):
                    raise ProduckError("schema_mismatch")
                self._osv_schema_checked = True
            doc = self._api("POST", "/call", {"route_id": route_id, "body": {
                "package": {"ecosystem": ecosystem, "name": package}, "version": version,
            }}, run_epoch, provider_call=True, request_ids=ids)
            upstream = doc["status"]
            data, truncation = doc.get("body"), doc.get("body_truncated")
            if (doc.get("route_id") != route_id or not isinstance(data, dict) or type(truncation) is not bool
                    or set(data) - {"vulns", "next_page_token", "nextPageToken"}
                    or not isinstance(data.get("vulns", []), list)
                    or not all(isinstance(row, dict) for row in data.get("vulns", []))):
                raise ProduckError("malformed_response")
            partial = truncation or bool(data.get("next_page_token") or data.get("nextPageToken"))
            assert_live(run_epoch, "OSV evidence")
            refs = (ref, route_id)
            status = "partial" if partial else "ok"
            return Execution("osv", op, route_id, self.mode, upstream, round((time.monotonic() - started) * 1000),
                             partial, refs, self._redactor.json(data), tuple(ids))
        except ProduckError as exc:
            code = exc.code
            upstream = exc.upstream_status or upstream
            raise
        except Cancelled as exc:
            status, code = "cancelled", exc.code
            raise
        finally:
            trace.log("produck_execution", provider="osv", operation=op, mode=self.mode, status=status, code=code,
                      upstream_status=upstream, request_ids=ids, evidence_refs=refs,
                      duration_ms=round((time.monotonic() - started) * 1000))
