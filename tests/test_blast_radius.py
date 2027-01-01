import json
from pathlib import Path
import subprocess
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from mergemind import blast_demo, blast_radius, investigator, trace
from mergemind.web import dashboard


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def write(repo: Path, path: str, source: str) -> None:
    location = repo / path
    location.parent.mkdir(parents=True, exist_ok=True)
    location.write_text(source, encoding="utf-8")


@pytest.fixture
def snapshots(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(trace, "STOP_FILE", state / "STOP")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    write(repo, "src/shop/pricing.py", "def price(): return 1\n")
    write(repo, "src/shop/legacy.py", "def old_price(): return 2\n")
    write(repo, "src/shop/cart.py", "from . import pricing\n")
    write(repo, "src/shop/old_cart.py", "from . import legacy\n")
    write(repo, "tests/test_cart.py", "from shop.cart import Basket\n")
    write(repo, "src/other/outside.py", "import json\n")
    write(repo, ".env", "fixture-only=redacted\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    write(repo, "src/shop/pricing.py", "def price(): return 2\n")
    (repo / "src/shop/legacy.py").unlink()
    write(repo, ".env", "fixture-only=modified\n")
    write(repo, "tests/test_unparsed.py", "def {\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "head")
    head = git(repo, "rev-parse", "HEAD")
    return repo, base, head


def test_import_impact_pinned_to_each_snapshot(snapshots):
    repo, base, head = snapshots
    write(repo, "src/shop/cart.py", "raise RuntimeError('working tree must not be used')\n")
    before = git(repo, "status", "--porcelain")
    report = blast_radius.analyze(repo, base[:12], head)
    assert report["base"] == base
    assert report["head"] == head
    assert report["changed"] == {
        "src/shop/legacy.py": "D", "src/shop/pricing.py": "M", "tests/test_unparsed.py": "A",
    }
    old = report["snapshots"]["base"]
    new = report["snapshots"]["head"]
    assert old["distance"]["src/shop/old_cart.py"] == 1
    assert "src/shop/old_cart.py" not in new["distance"]
    assert new["distance"]["src/shop/cart.py"] == 1
    assert new["distance"]["tests/test_cart.py"] == 2
    assert "src/other/outside.py" not in new["distance"]
    assert new["coverage"]["skipped"] == 1
    assert {"importer": "src/shop/cart.py", "dependency": "src/shop/pricing.py", "line": 1} in new["imports"]
    assert report["verification"]["pytest_paths"] == ["tests/test_cart.py", "tests/test_unparsed.py"]
    assert report["external_evidence"] == {"status": "not_requested"}
    assert "fixture-only" not in json.dumps(report)
    assert git(repo, "status", "--porcelain") == before


def test_symbolic_refs_rejected(snapshots):
    repo, _, head = snapshots
    with pytest.raises(blast_radius.AnalysisError, match="commit SHA"):
        blast_radius.analyze(repo, "HEAD", head)


def test_stop_prevents_snapshot_read(snapshots, monkeypatch):
    repo, base, head = snapshots
    trace.STOP_FILE.touch()

    def unexpected(*args, **kwargs):
        pytest.fail("Git must not run while stopped")

    monkeypatch.setattr(blast_radius.subprocess, "Popen", unexpected)
    with pytest.raises(trace.Cancelled):
        blast_radius.analyze(repo, base, head)


def test_only_matching_signed_review_evidence_is_used(snapshots, monkeypatch, tmp_path):
    repo, base, head = snapshots
    monkeypatch.setattr(trace, "RUNS", tmp_path / "runs")
    monkeypatch.setenv("PROWL_TRACE_KEY", str(tmp_path / "trace-key"))
    review = trace.Trace("review-fixture")
    review.log("run_start", backend="replay",
               event={"type": "pull_request", "repo": str(repo), "base": base, "ref": head})
    review.log("review_evidence", tests={"base": [0, 4], "head": [1, 4]}, new_failures=1)
    review.log("run_end", outcome="done")
    review.log("independent_verification")
    result = blast_radius.analyze(repo, base, head, review_run=review.run_id)["local_evidence"]
    assert result["status"] == "verified_trace"
    assert result["review_mode"] == "replay"
    assert result["tests"]["head"] == {"exit_code": 1, "reported_test_count": 4}
    assert result["new_failures"] == 1
    with pytest.raises(blast_radius.AnalysisError, match="does not match"):
        blast_radius.analyze(repo, head, base, review_run=review.run_id)
    review.path.write_text(review.path.read_text(encoding="utf-8").replace('"new_failures": 1', '"new_failures": 0'),
                           encoding="utf-8")
    with pytest.raises(blast_radius.AnalysisError, match="strict signature"):
        blast_radius.analyze(repo, base, head, review_run=review.run_id)


def test_typescript_graph_symbol_changes_and_removed_edge(snapshots):
    repo, _, _ = snapshots
    write(repo, "ui/cart.ts", "export function total(value: number) { return value; }\n")
    write(repo, "ui/rules.ts", "export const limit = 4;\n")
    write(repo, "ui/cart.spec.ts", "// import '../ignored';\nimport { total } from './cart';\n")
    write(repo, "ui/app.ts", "export { limit } from './rules';\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "JS base")
    base = git(repo, "rev-parse", "HEAD")
    write(repo, "ui/rules.ts", "import { total } from './cart.js';\nexport const limit = total(5);\n")
    write(repo, "ui/cart.ts", "import { limit } from './rules';\nexport function total(value: number) { return value + limit; }\n")
    write(repo, "ui/app.ts", "export { total } from './cart';\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "JS head")
    result = blast_radius.analyze(repo, base, git(repo, "rev-parse", "HEAD"))
    assert result["symbols"]["ui/cart.ts"][0]["symbol"] == "total"
    assert result["symbols"]["ui/cart.ts"][0]["status"] == "modified"
    assert result["comparison"]["introduced_cycles"] == [["ui/cart.ts", "ui/rules.ts"]]
    assert ["ui/app.ts", "ui/rules.ts"] in result["comparison"]["removed_edges"]
    assert result["verification"]["javascript_test_paths"] == ["ui/cart.spec.ts"]
    assert result["snapshots"]["head"]["paths"]["ui/cart.spec.ts"] == ["ui/cart.spec.ts", "ui/cart.ts"]
    assert result["snapshots"]["head"]["dependency_paths"]["ui/rules.ts"]
    assert result["readiness"]["status"] == "review_required"


def test_controlled_demonstrations_have_distinct_results():
    reports = [blast_demo.run_demo(name) for name in ("docs", "logic", "auth")]
    assert [report["risk"]["level"] for report in reports] == ["low", "medium", "high"]
    assert reports[0]["verification"]["pytest_paths"] == []
    assert reports[1]["verification"]["pytest_paths"] == ["tests/test_pricing.py"]
    assert reports[1]["snapshots"]["head"]["dependency_paths"]["shop/currency.py"] == [
        "shop/pricing.py", "shop/currency.py",
    ]
    assert reports[2]["comparison"]["introduced_cycles"] == [["shop/auth.py", "shop/checkout.py"]]
    assert reports[2]["classification"]["tests/test_api.py"] == "transitive"
    for report in reports:
        assert report["mode"] == "replay"
        assert report["external_evidence"]["operations"] == []
        assert json.loads(investigator.export(report["investigation_id"])) == report


def test_workspace_enforces_token_stop_resume_and_verified_export(snapshots, monkeypatch):
    repo, base, head = snapshots
    monkeypatch.setattr(dashboard, "_allowed_repos", lambda: [str(repo)])
    server = dashboard.serve(port=0)
    address = f"http://127.0.0.1:{server.server_address[1]}"
    data = {"repository": 0, "base": base, "head": head}
    try:
        with urlopen(address + "/blast-radius", timeout=5) as response:
            page = response.read().decode()
        token = re.search(r'<meta name="prowl-token" content="([^"]+)">', page)[1]

        def call(route, payload=None, *, authenticated=True):
            headers = {"Content-Type": "application/json"}
            if authenticated:
                headers["X-Prowl-Token"] = token
            with urlopen(Request(address + route, data=json.dumps(payload).encode() if payload is not None else None,
                                 headers=headers), timeout=20) as response:
                return json.load(response)

        with pytest.raises(HTTPError, match="403"):
            call("/api/blast-radius", data, authenticated=False)
        call("/api/kill", {})
        with pytest.raises(HTTPError, match="409"):
            call("/api/blast-radius", data)
        call("/api/resume", {})
        result = call("/api/blast-radius", data)
        run_id = result["investigation_id"]
        route = "/api/blast-radius/export?id=" + run_id
        assert call(route) == result
        stored = trace.RUNS / run_id / "blast-radius.json"
        stored.write_bytes(stored.read_bytes() + b" ")
        with pytest.raises(HTTPError, match="404"):
            call(route)
        commit = trace.live_commit

        def stop_before_commit(run_epoch, action):
            trace.kill("test interruption")
            return commit(run_epoch, action)

        monkeypatch.setattr(trace, "live_commit", stop_before_commit)
        with pytest.raises(HTTPError, match="409"):
            call("/api/blast-radius", data)
        assert not list(trace.RUNS.glob("blast-*/*.pending"))
        call("/api/resume", {})
    finally:
        server.shutdown()
        server.server_close()
