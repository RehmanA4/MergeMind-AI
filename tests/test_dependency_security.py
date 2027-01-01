import json
from types import SimpleNamespace

import pytest

from mergemind import blast_radius, dependency_security as security, evidence_reasoning, trace
from mergemind.blast_demo import demo_repo
from mergemind.produck import transport
from mergemind.produck.client import Client
from mergemind.produck.policy import ProduckError


@pytest.mark.parametrize(("path", "raw", "expected"), [
    ("requirements-dev.txt", b"requests==2.32.5\nrequests>=2.20\n", ("PyPI", "requests", "2.32.5", "==2.32.5")),
    ("pyproject.toml", b"[project]\ndependencies=['requests==2.32.5']\n", ("PyPI", "requests", "2.32.5", "==2.32.5")),
    ("uv.lock", b"[[package]]\nname='requests'\nversion='2.32.5'\n", ("PyPI", "requests", "2.32.5", "2.32.5")),
    ("Pipfile.lock", b'{"default":{"requests":{"version":"==2.32.5"}}}', ("PyPI", "requests", "2.32.5", "==2.32.5")),
    ("package.json", b'{"dependencies":{"@test/fixture":"1.0.0"}}', ("npm", "@test/fixture", "1.0.0", "1.0.0")),
    ("package-lock.json", b'{"packages":{"node_modules/@test/fixture":{"version":"1.0.0"}}}', ("npm", "@test/fixture", "1.0.0", "1.0.0")),
    ("npm-shrinkwrap.json", b'{"dependencies":{"fixture":{"version":"1.0.0"}}}', ("npm", "fixture", "1.0.0", "1.0.0")),
])
def test_manifest_exact_version(path, raw, expected):
    assert expected in list(security._parse(path, raw))


class Audit:
    def log(self, *args, **kwargs):
        pass


class FixtureOSV:
    def __init__(self, fail_base=False):
        self.fail_base = fail_base

    def lookup_osv(self, eco, package, version, **kwargs):
        if version == "2.32.5" and self.fail_base:
            raise ProduckError("provider_failure", upstream_status=503)
        identifiers = (["TEST-existing", "TEST-resolved"] if version == "2.32.5"
                       else ["TEST-existing", "TEST-introduced", "TEST-equivalent"])
        rows = [{"id": ref, "aliases": ["TEST-introduced"] if ref == "TEST-equivalent" else [],
                 "affected": [{"package": {"ecosystem": eco, "name": package},
                               "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "3.0.0"}]}]}]}
                for ref in identifiers]
        return SimpleNamespace(body={"vulns": rows}, body_truncated=False, upstream_status=200,
                               evidence_refs=("fixture",), request_ids=("test-request",), duration_ms=7)


def test_security_comparison_and_partial_stop():
    trace.clear_kill()
    with demo_repo("security", trace.epoch()) as (repo, base, head):
        report = blast_radius.analyze(repo, base, head)
        assert report["readiness"]["status"] == "security_evidence_required"
        assert report["risk"]["score"] == 24
        assert report["dependencies"]["changes"][0]["head_impact"]["tests"] == ["tests/test_http_client.py"]
        report["security"] = security.check(report, FixtureOSV(), Audit(), trace.epoch())
        security.apply_assessment(report)
        assert report["risk"]["score"] == 66
        assert report["readiness"]["status"] == "security_review_required"
        assert sorted(row["status"] for row in report["security"]["advisories"]) == ["existing", "introduced", "resolved"]
        partial = security.check(report, FixtureOSV(fail_base=True), Audit(), trace.epoch())
        assert partial["status"] == "partial"
        assert {row["status"] for row in partial["advisories"]} == {"unconfirmed_transition"}
        try:
            trace.kill("security test Stop")
            with pytest.raises(trace.Cancelled):
                security.check(report, FixtureOSV(), Audit(), trace.epoch())
        finally:
            trace.clear_kill()


def test_osv_post_is_narrow_and_public():
    trace.clear_kill()
    observed = []
    route = {"routeId": "osv:post:/v1/query", "providerId": "osv", "method": "POST", "path": "/v1/query",
             "auth_policy": "public", "schema": {"parameters": []}}

    def router(method, path, headers, data, timeout, run_epoch):
        observed.append(path)
        if path.endswith("/search"):
            payload = {"candidates": [route]}
        elif "/routes/" in path:
            payload = route
        else:
            assert json.loads(data) == {"route_id": route["routeId"], "body": {
                "package": {"ecosystem": "PyPI", "name": "fixture"}, "version": "1.0",
            }}
            payload = {"route_id": route["routeId"], "status": 200, "body": {}, "body_truncated": False}
        return transport.Response(200, json.dumps(payload).encode(), request_id="test-request")

    client = Client("fixture-value", request=router)
    result = client.lookup_osv("PyPI", "fixture", "1.0", trace=Audit(), run_epoch=trace.epoch())
    assert result.request_ids == ("test-request",) * 3
    with pytest.raises(ProduckError, match="invalid_arguments"):
        client.lookup_osv("PyPI", "fixture", ">=1.0", trace=Audit(), run_epoch=trace.epoch())
    route["auth_policy"] = "managed"
    with pytest.raises(ProduckError, match="schema_mismatch"):
        Client("fixture-value", request=router).lookup_osv("PyPI", "fixture", "1.0",
                                                          trace=Audit(), run_epoch=trace.epoch())
    assert sum(path.endswith("/call") for path in observed) == 1


def test_native_model_findings_require_real_evidence_ids():
    trace.clear_kill()
    report = {"external_evidence": {"operations": [{"operation": "github.repository", "status": "verified",
               "evidence_id": "github-repository", "repository": "example/fixture"}]}, "security": {"advisories": []}}

    def backend(evidence_id):
        payload = {"choices": [{"message": {"tool_calls": [{"type": "function", "function": {
            "name": "submit_security_findings",
            "arguments": json.dumps({"findings": [{"evidence_id": evidence_id, "action": "confirm_repository"}]}),
        }}]}}]}
        return SimpleNamespace(model="fixture", submit_tool=lambda *args: (200, {}, json.dumps(payload).encode()))

    assert evidence_reasoning.reason(report, Audit(), trace.epoch(), backend=backend("invented"))["status"] == "invalid_tool_output"
    verified = evidence_reasoning.reason(report, Audit(), trace.epoch(), backend=backend("github-repository"))
    assert verified["status"] == "verified_tool_output"
    assert verified["findings"][0]["evidence_id"] == "github-repository"
