"""Hosted Produck wire contract, policy and integration with the operator runtime."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from mergemind import trace
from mergemind.produck import client as module, transport
from mergemind.produck.client import Client
from mergemind.produck.policy import ALLOWLIST, STATUS_OPERATIONS, ProduckError
from mergemind.produck.status import ProviderStatus
from mergemind.web import dashboard

KEY = "test-hosted-bearer-credential-example"
REPO = {"owner": "octocat", "repo": "Hello-World"}


def reply(data, status=200, retry_after=None):
    return transport.Response(status, json.dumps(data).encode(), retry_after)


def route(op):
    def parameter(name, where, *, kind="string"):
        return {"name": name, "in": where, "required": where == "path", "schema": {"type": kind}}

    def kind(name):
        return "integer" if name in {"pull_number", "run_id", "page", "per_page", "limit"} else "string"

    return {"routeId": op.route_id, "providerId": op.provider, "method": "GET", "path": op.path,
            "auth_policy": "public", "auth_status": "public",
            "schema": {"parameters": [
                *[parameter(name, "path", kind=kind(name)) for name in sorted(op.path_names)],
                *[parameter(name, "query", kind=kind(name)) for name in op.query],
            ], "requestBody": None}}


class Router:
    def __init__(self, name="github.repository", body=None):
        self.op = ALLOWLIST[name]
        self.meta = route(self.op)
        self.candidate = {k: self.meta[k] for k in ("routeId", "method", "path")}
        self.body = {"full_name": "octocat/Hello-World"} if body is None else body
        self.calls = []
        self.truncated = False

    def __call__(self, method, path, headers, data, timeout, run_epoch):
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert timeout > 0
        self.calls.append((method, path, json.loads(data) if data else None))
        if path.endswith("/search"):
            return reply({"candidates": [self.candidate]})
        if "/routes/" in path:
            return reply(self.meta)
        if path.endswith("/call"):
            return reply({"route_id": self.op.route_id, "status": 200, "body": self.body,
                          "body_truncated": self.truncated, "headers": {"Set-Cookie": f"secret={KEY}"}})
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def live_epoch(monkeypatch):
    monkeypatch.delenv("PRODUCK_API_KEY", raising=False)
    trace.clear_kill()
    yield trace.epoch()
    trace.clear_kill()


def test_environment_auth_and_missing_key(monkeypatch, live_epoch):
    seen = []

    def get(method, path, headers, data, timeout, run_epoch):
        seen.append((method, path, headers.get("Authorization"), data, run_epoch))
        return reply({"services": [{"id": "github", "api_key": KEY}]})

    with pytest.raises(ProduckError, match="missing_api_key"):
        Client(None, request=get).services(run_epoch=live_epoch)
    monkeypatch.setenv("PRODUCK_API_KEY", KEY)
    client = Client.from_environment()
    client._request = get
    assert client.services(run_epoch=live_epoch) == [{"id": "github"}]
    assert seen == [("GET", "/api/v1/services", f"Bearer {KEY}", None, live_epoch)]


def test_replay_never_dispatches_or_substitutes(live_epoch):
    router = Router()
    client = Client(KEY, mode="replay", request=router)
    audit = trace.Trace("produck-replay")
    with pytest.raises(ProduckError, match="replay_no_live_io"):
        client.execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
    assert not router.calls
    assert ProviderStatus(client).get()["router"] == "replay"
    assert json.loads(audit.path.read_text())["code"] == "replay_no_live_io"


def test_wire_contract_audit_and_credentials(live_epoch, capsys):
    router = Router(body={"full_name": "octocat/Hello-World", "nested": {
        "apiKey": KEY, "buildEnv": {"VARIABLE": "unrecognizable-secret"}, "message": f"token={KEY}",
        "links": ["https://example.test/demo?private=opaque-signature"],
        "flags": [["password", "short-secret"]],
    }})
    audit = trace.Trace("produck-success")
    result = Client(KEY, request=router).execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
    assert [req[:2] for req in router.calls] == [
        ("POST", "/api/v1/search"),
        ("GET", "/api/v1/routes/github%3Aget%3A%2Frepos%2F%7Bowner%7D%2F%7Brepo%7D"),
        ("POST", "/api/v1/call"),
    ]
    assert router.calls[-1][2] == {"route_id": router.op.route_id, "path_params": REPO}
    protected = result.body["nested"]
    assert protected["apiKey"] == protected["buildEnv"] == "[redacted]"
    assert protected["links"] == ["https://example.test/demo"]
    assert protected["flags"] == [["password", "[redacted]"]]
    raw = audit.path.read_text()
    record = json.loads(raw)
    assert record["kind"] == "produck_execution" and record["status"] == "ok"
    assert record["provider"] == "github" and record["operation"] == "github.repository"
    assert record["duration_ms"] >= 0 and record["evidence_refs"]
    assert trace.verify_chain(audit.path, strict=True)["ok"]
    assert all(KEY not in value for value in (raw, repr(result), json.dumps(result.body), capsys.readouterr().out))


def test_query_schema_and_partial_result(live_epoch):
    router = Router("github.pulls", [])
    router.truncated = True
    audit = trace.Trace("produck-partial")
    result = Client(KEY, request=router).execute("github.pulls", REPO, query={"per_page": 1},
                                                trace=audit, run_epoch=live_epoch)
    assert result.body_truncated and not result.body
    assert router.calls[-1][2]["query"] == {"per_page": 1}
    assert json.loads(audit.path.read_text())["status"] == "partial"


@pytest.mark.parametrize(("name", "path", "query", "error"), [
    ("github.merge", REPO, {}, "operation_denied"),
    ("github.repository", {"owner": "a/b", "repo": "r"}, {}, "invalid_arguments"),
    ("github.repository", REPO, {"headers": {}}, "invalid_arguments"),
    ("github.pulls", REPO, {"per_page": True}, "invalid_arguments"),
    ("github.pulls", REPO, {"per_page": 500}, "invalid_arguments"),
    ("github.repository", {"owner": "a", "repo": KEY}, {}, "invalid_arguments"),
])
def test_no_dispatch_outside_local_policy(name, path, query, error, live_epoch):
    router = Router()
    audit = trace.Trace("produck-denied")
    with pytest.raises(ProduckError, match=error):
        Client(KEY, request=router).execute(name, path, query=query, trace=audit, run_epoch=live_epoch)
    assert not router.calls
    assert KEY not in audit.path.read_text()


def test_search_cannot_authorize_route_substitution(live_epoch):
    router = Router()
    router.candidate["routeId"] = "github:delete:/repos/{owner}/{repo}"
    with pytest.raises(ProduckError, match="route_not_discovered"):
        Client(KEY, request=router).inspect("github.repository", run_epoch=live_epoch)
    assert len(router.calls) == 1


@pytest.mark.parametrize("bad", ["method", "body", "parameters"])
def test_schema_change_fails_closed(bad, live_epoch):
    router = Router()
    if bad == "method":
        router.meta["method"] = "POST"
    elif bad == "body":
        router.meta["schema"]["requestBody"] = {"required": True}
    else:
        router.meta["schema"]["parameters"][0]["schema"]["type"] = "array"
    with pytest.raises(ProduckError, match="schema_mismatch"):
        Client(KEY, request=router).execute("github.repository", REPO, trace=trace.Trace("produck-schema"),
                                            run_epoch=live_epoch)
    assert not any(path.endswith("/call") for _, path, _ in router.calls)


def test_discovered_schema_constraints_are_enforced(live_epoch):
    router = Router("github.pulls", [])
    next(p for p in router.meta["schema"]["parameters"] if p["name"] == "per_page")["schema"]["maximum"] = 10
    with pytest.raises(ProduckError, match="schema_validation"):
        Client(KEY, request=router).execute("github.pulls", REPO, query={"per_page": 11},
                                            trace=trace.Trace("produck-bounds"), run_epoch=live_epoch)
    assert len(router.calls) == 2


@pytest.mark.parametrize(("status", "code", "attempts"), [
    (401, "router_auth_failed", 1), (403, "router_auth_failed", 1), (302, "router_failure", 1),
    (429, "rate_limited", 3), (502, "router_failure", 3),
])
def test_structured_router_failures_and_bounded_retries(status, code, attempts, live_epoch, monkeypatch):
    seen = []
    monkeypatch.setattr(module, "_sleep", lambda delay, run_epoch: None)

    def fail(*args):
        seen.append(1)
        return transport.Response(status, f"unexpected proxy text {KEY}".encode(), "0")

    with pytest.raises(ProduckError, match=code) as exc:
        Client(KEY, request=fail).services(run_epoch=live_epoch)
    assert len(seen) == attempts and exc.value.status == status and KEY not in str(exc.value)


def test_wait_above_budget_is_returned_without_retry(live_epoch):
    calls = []

    def rate(*args):
        calls.append(1)
        return reply({}, 429, "3600")

    with pytest.raises(ProduckError, match="rate_limited") as exc:
        Client(KEY, request=rate).services(run_epoch=live_epoch)
    assert calls == [1] and exc.value.retry_after == 3600


def test_upstream_rate_limit_keeps_failure_layer(live_epoch):
    router = Router()

    def send(*args):
        if args[1].endswith("/call"):
            return reply({"status": 429, "headers": {"Retry-After": "20"}, "body": {"error": KEY}})
        return router(*args)

    audit = trace.Trace("produck-upstream-limit")
    with pytest.raises(ProduckError, match="rate_limited") as exc:
        Client(KEY, request=send).execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
    assert exc.value.as_dict() == {"code": "rate_limited", "upstream_status": 429, "retry_after": 20}
    record = json.loads(audit.path.read_text())
    assert record["upstream_status"] == 429 and record["router_status"] is None


def test_stop_prevents_retry_after_transport_failure(live_epoch, monkeypatch):
    calls = []

    def fail(*args):
        calls.append(1)
        return reply({}, 503)

    sleep = module._sleep

    def stop(delay, run_epoch):
        trace.kill()
        sleep(delay, run_epoch)

    monkeypatch.setattr(module, "_sleep", stop)
    with pytest.raises(trace.Cancelled):
        Client(KEY, request=fail).services(run_epoch=live_epoch)
    assert calls == [1]


def test_provider_failure_and_connection_failure(live_epoch):
    router = Router()
    for response, code in (
        (reply({"error": "unauthenticated_access", "message": KEY}, 401), "provider_connection_required"),
        (reply({"status": 403, "body": {"error": KEY}}), "provider_failure"),
    ):
        def send(*args):
            return response if args[1].endswith("/call") else router(*args)

        audit = trace.Trace("produck-provider")
        with pytest.raises(ProduckError, match=code) as caught:
            Client(KEY, request=send).execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
        diagnostic = caught.value.as_dict()
        if code == "provider_connection_required":
            assert diagnostic == {"code": code, "status": 401, "router_error": "unauthenticated_access"}
        else:
            assert diagnostic == {"code": code, "upstream_status": 403}
        assert KEY not in audit.path.read_text()

    protected = Router()
    protected.meta["auth_policy"] = "managed"
    with pytest.raises(ProduckError, match="route_not_public"):
        Client(KEY, request=protected).execute("github.repository", REPO, trace=trace.Trace("public-only"),
                                               run_epoch=live_epoch, public_only=True)
    assert not any(path.endswith("/call") for _, path, _ in protected.calls)


@pytest.mark.parametrize("body", [b"gateway", b"[]", b'{"services":false}', b'{"services":[3]}'])
def test_malformed_success_does_not_retry(body, live_epoch):
    seen = []

    def send(*args):
        seen.append(1)
        return transport.Response(200, body)

    with pytest.raises(ProduckError, match="malformed_response"):
        Client(KEY, request=send).services(run_epoch=live_epoch)
    assert seen == [1]


def test_malformed_provider_body_does_not_become_evidence(live_epoch):
    router = Router(body={"full_name": "different/repo", "token": KEY})
    audit = trace.Trace("produck-malformed")
    with pytest.raises(ProduckError, match="malformed_response"):
        Client(KEY, request=router).execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
    assert not json.loads(audit.path.read_text())["evidence_refs"]


def test_provider_timeout_is_bounded_and_sanitized(live_epoch, monkeypatch):
    seen = []
    monkeypatch.setattr(module, "_sleep", lambda delay, run_epoch: None)

    def timeout(*args):
        seen.append(args[-2])
        raise TimeoutError(KEY)

    with pytest.raises(ProduckError, match="timeout") as exc:
        Client(KEY, request=timeout).services(run_epoch=live_epoch)
    assert len(seen) == 3 and all(0 < timeout <= 7 for timeout in seen)
    assert KEY not in str(exc.value)


def test_stop_and_resume_discard_in_flight_evidence(live_epoch):
    router = Router()

    def send(*args):
        result = router(*args)
        if args[1].endswith("/call"):
            trace.kill()
            trace.clear_kill()
        return result

    audit = trace.Trace("produck-stale")
    with pytest.raises(trace.Cancelled) as exc:
        Client(KEY, request=send).execute("github.repository", REPO, trace=audit, run_epoch=live_epoch)
    assert exc.value.code == "STALE_EPOCH"
    record = json.loads(audit.path.read_text())
    assert record["status"] == "cancelled" and not record["evidence_refs"]


@contextmanager
def server(handler):
    http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = threading.Thread(target=http.serve_forever, daemon=True)
    worker.start()
    try:
        yield http.server_address[1]
    finally:
        http.shutdown()
        http.server_close()


def test_real_socket_stop_and_transport_timeout(live_epoch, monkeypatch):
    accepted, release = threading.Event(), threading.Event()

    class Waiting(BaseHTTPRequestHandler):
        def do_GET(self):
            accepted.set()
            release.wait(2)

        def log_message(self, *_):
            pass

    with server(Waiting) as port:
        monkeypatch.setattr(transport.http.client, "HTTPSConnection",
                            lambda host, timeout: http.client.HTTPConnection("127.0.0.1", port, timeout=timeout))
        try:
            with pytest.raises(TimeoutError):
                transport.request("GET", "/api/v1/services", {}, None, 0.1, live_epoch)
            accepted.clear()

            def stop():
                if accepted.wait(1):
                    trace.kill()

            stopper = threading.Thread(target=stop, daemon=True)
            stopper.start()
            with pytest.raises(trace.Cancelled):
                transport.request("GET", "/api/v1/services", {}, None, 2, live_epoch)
            stopper.join(2)
        finally:
            release.set()


def test_connection_status_metadata_is_cached_and_secret_free(live_epoch):
    calls = []

    def get(method, path, headers, data, timeout, run_epoch):
        calls.append(path)
        if path.endswith("/services"):
            return reply({"services": [{"id": name.split(".")[0], "credential": KEY} for name in STATUS_OPERATIONS]})
        if path.endswith("/search"):
            provider = json.loads(data)["provider"]
            op = next(ALLOWLIST[name] for name in STATUS_OPERATIONS if name.startswith(provider + "."))
            return reply({"candidates": [route(op)]})
        from urllib.parse import unquote
        route_id = unquote(path.split("/routes/")[1])
        op = next(op for op in ALLOWLIST.values() if op.route_id == route_id)
        return reply({**route(op), "auth_policy": "managed", "auth_status": "connect_required"})

    status = ProviderStatus(Client(KEY, request=get))
    result = status.get()
    assert result["router"] == "ok" and len(result["providers"]) == 3
    assert all(row["state"] == "connect_required" for row in result["providers"].values())
    assert KEY not in json.dumps(result)
    assert status.get() == result and len(calls) == 7
    trace.kill()
    assert status.get()["router"] == "paused" and len(calls) == 7


def test_dashboard_status_requires_local_operator_token(monkeypatch):
    monkeypatch.setenv("PROWL_BACKEND", "replay")
    monkeypatch.setenv("PRODUCK_API_KEY", KEY)
    http = dashboard.serve(0)
    base = f"http://127.0.0.1:{http.server_address[1]}"
    try:
        with pytest.raises(HTTPError) as exc:
            urlopen(base + "/api/produck/status", timeout=3)
        assert exc.value.code == 403
        headers = {"X-Prowl-Token": http.csrf_token}
        with pytest.raises(HTTPError) as exc:
            urlopen(Request(base + "/api/produck/status", headers={**headers, "Origin": "https://other.example"}), timeout=3)
        assert exc.value.code == 403
        with urlopen(Request(base + "/api/produck/status", headers=headers), timeout=3) as response:
            assert response.headers["Cache-Control"] == "no-store"
            payload = json.load(response)
        assert payload["mode"] == payload["router"] == "replay"
        assert payload["configured"] and KEY not in json.dumps(payload)
    finally:
        http.shutdown()
        http.server_close()


def test_integration_evidence_survives_only_verified_live_exports(monkeypatch):
    from hashlib import sha256
    from mergemind import investigator

    good, tampered, replay = ("blast-" + char * 32 for char in "abc")
    report = {
        "mode": "live",
        "external_evidence": {"operations": [
            {"operation": name, "status": "verified", "upstream_status": 200}
            for name in ("github.repository", "github.pulls")
        ]},
        "security": {"status": "verified", "lookups": [{"upstream_status": 200}]},
        "model_reasoning": {"status": "verified_tool_output", "http_status": 200, "served_model": "nvidia/test"},
    }
    for run_id in (good, tampered, replay):
        audit = trace.Trace(run_id)
        signed = json.dumps({**report, "mode": "replay" if run_id == replay else "live"}).encode()
        result = audit.path.with_name("blast-radius.json")
        result.write_bytes(signed + b" " if run_id == tampered else signed)
        audit.log("blast_completed", sha256=sha256(signed).hexdigest())
    monkeypatch.setattr(investigator, "recent", lambda: [{"id": item} for item in (replay, tampered, good)])
    executions = investigator.integration_evidence()
    assert executions == {
        "github_public": {"status": "verified", "run_id": good, "http": [200]},
        "osv": {"status": "verified", "run_id": good, "http": [200]},
        "nvidia": {"status": "verified_tool_output", "run_id": good, "http": [200], "model": "nvidia/test"},
    }
