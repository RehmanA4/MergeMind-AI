"""Build a static, credential-free artifact from the controlled security demo."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


_POLICY = ("default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; "
           "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'")
_DEMO_PATHS = {"shop/http_client.py", "tests/test_http_client.py"}
_SIGNER = "mergemind-demo"
_NAMESPACE = "mergemind-public-evidence"


def _token(value, default=""):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,140}", value) else default


def _project(report):
    """Select only fields expected in this synthetic fixture. No raw payload or trace."""
    score = report["risk"]["score"]
    if type(score) is not int or not 0 <= score <= 100:
        raise ValueError("Invalid assessment score.")
    security = report["security"]
    reasoning = report["model_reasoning"]
    return {
        "risk_score": score,
        "readiness": _token(report["readiness"]["status"]),
        "mode": _token(report["mode"]),
        "external_coverage": _token(report["external_evidence"]["status"]),
        "runtime_ms": int(report["duration_ms"]),
        "advisories": [
            {"id": _token(item["id"]), "comparison": _token(item["status"])}
            for item in security["advisories"] if _token(item["id"])
        ],
        "operations": [
            {"operation": row["operation"], "upstream_http": row.get("upstream_status"), "status": _token(row["status"])}
            for row in report["external_evidence"].get("operations", []) + security["lookups"]
            if row["operation"] in {"github.repository", "github.pulls", "osv.query"}
        ],
        "model": _token(reasoning.get("served_model")),
        "model_status": _token(reasoning["status"]),
        "model_http": reasoning.get("http_status"),
        "dependency_paths": sorted({
            tuple(path) for change in report["dependencies"]["changes"]
            if change.get("name") == "requests"
            for path in change["head_impact"]["paths"].values()
            if path and all(step in _DEMO_PATHS for step in path)
        }),
        "candidate_tests": sorted({test for change in report["dependencies"]["changes"]
                                   for test in change["head_impact"]["tests"] if test == "tests/test_http_client.py"}),
        "potential_modules": sorted({module for change in report["dependencies"]["changes"]
                                     for module in change["head_impact"]["modules"] if module == "shop/http_client.py"}),
    }


def _write_site(output, local_report, live_report, signing_key=None):
    local = _project(local_report)
    live = _project(live_report) if live_report is not None else None
    output.mkdir(parents=True, exist_ok=False)
    summary = {"fixture": "requests 2.32.5 to 2.19.1", "reports_verified_at_build": True,
               "detached_signature": signing_key is not None, "local": local, "live": live}
    (output / "evidence.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    assets = Path(__file__).parent / "web" / "static"
    html = (assets / "recorded-demo.html").read_text(encoding="utf-8")
    (output / "index.html").write_text(html.replace("@@POLICY@@", _POLICY), encoding="utf-8")
    for source, name in (("recorded-demo.css", "style.css"), ("recorded-demo.js", "demo.js"),
                         ("mergemind.svg", "mergemind.svg"), ("inter-latin.woff2", "inter-latin.woff2"),
                         ("Inter-OFL.txt", "inter-license.txt")):
        shutil.copyfile(assets / source, output / name)
    (output / "healthz").write_text("ok\n", encoding="utf-8")
    (output / "_headers").write_text(f"/*\n  Content-Security-Policy: {_POLICY}; frame-ancestors 'none'\n"
                                     "  X-Content-Type-Options: nosniff\n  Referrer-Policy: no-referrer\n", encoding="utf-8")
    source = Path(__file__).resolve().parent.parent
    for file, name in (("LICENSE", "license.txt"), ("THIRD_PARTY_NOTICES.md", "notices.txt")):
        shutil.copyfile(source / file, output / name)
    if signing_key is not None:
        _sign_evidence(output, signing_key)


def _sign_evidence(output: Path, key: Path) -> None:
    """Sign the public projection with a dedicated OpenSSH release key."""
    evidence = output / "evidence.json"
    public = subprocess.run(["ssh-keygen", "-y", "-f", str(key)], check=True,
                            capture_output=True, text=True, timeout=15).stdout.split()
    if len(public) < 2 or public[0] != "ssh-ed25519":
        raise ValueError("Use a dedicated Ed25519 OpenSSH release key.")
    allowed = output / "allowed-signers.txt"
    allowed.write_text(f"{_SIGNER} {public[0]} {public[1]}\n", encoding="ascii")
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", _NAMESPACE, str(evidence)],
                   check=True, capture_output=True, timeout=15)
    subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", _SIGNER, "-n", _NAMESPACE,
                    "-s", str(evidence.with_suffix(".json.sig"))], input=evidence.read_bytes(),
                   check=True, capture_output=True, timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Opt in to a sandboxed review and genuine provider and model calls.")
    mode.add_argument("--recorded", nargs=2, metavar=("LOCAL_ID", "LIVE_ID"), help="Rebuild from signed reports in PROWL_HOME.")
    parser.add_argument("--output", required=True, type=Path, help="New directory for the static artifact.")
    parser.add_argument("--signing-key", type=Path, help="Dedicated Ed25519 private release key kept outside the output.")
    parser.add_argument("--runtime-parent", type=Path, default=Path(".local"), help="Private parent for signed evidence.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory so old files cannot enter the public artifact.")
    if args.recorded:
        from mergemind.investigator import export
        local, live = [json.loads(export(run_id)) for run_id in args.recorded]
        if (local["mode"], live["mode"], local["base"], local["head"]) != ("local", "live", live["base"], live["head"]):
            parser.error("Use matching local and live pinned reports.")
        _write_site(args.output, local, live, args.signing_key)
        return 0

    args.runtime_parent.mkdir(parents=True, exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix="public-demo-", dir=args.runtime_parent)).resolve()
    os.environ.update(PROWL_HOME=str(runtime), PROWL_TRACE_KEY=str(runtime / ".trace.key"),
                      PROWL_BACKEND="nvidia" if args.live else "replay", PROWL_GITHUB_PUBLISH="0",
                      PROWL_NOTIFY_WEBHOOK="", PROWL_SANDBOX="docker", PROWL_SANDBOX_STRICT="1",
                      MERGEMIND_BLAST_ON_REVIEW="1" if args.live else "0")
    from mergemind import agent, investigator, trace
    from mergemind.__main__ import load_env
    from mergemind.blast_demo import demo_repo
    from mergemind.tools import docker_ready

    load_env()
    if args.live and not (os.getenv("PRODUCK_API_KEY", "").strip() and os.getenv("NVIDIA_API_KEY", "").strip()):
        parser.error("The live demo requires configured Produck and NVIDIA credentials.")
    if args.live and not docker_ready():
        parser.error("The live demo requires Docker and the MergeMind sandbox image.")
    live_report = None
    review_id = None
    with (runtime / "demo.log").open("w", encoding="utf-8") as log, redirect_stdout(log):
        with demo_repo("security", trace.epoch()) as (repo, base, head):
            if args.live:
                review = agent.run({"repo": str(repo), "type": "pull_request", "preview": True, "checks_only": True,
                                    "title": "Controlled dependency security demonstration", "body": "", "base": base, "ref": head,
                                    "github": {"slug": "octocat/Hello-World", "default_branch": "master"}})
                review_id = review["run_id"]
                path = trace.RUNS / review_id / "trace.jsonl"
                if not trace.verify_chain(path, review_id, strict=True)["ok"]:
                    parser.error("The review trace failed verification.")
                rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                child = next((row["investigation_id"] for row in rows if row["kind"] == "blast_investigation"), None)
                if child is None:
                    parser.error("No automatic investigation completed. Inspect the private demo log.")
                live_report = json.loads(investigator.export(child))
            local = investigator.investigate(repo, base, head, review_run=review_id)
    local_report = json.loads(investigator.export(local["investigation_id"]))
    _write_site(args.output, local_report, live_report, args.signing_key)
    result = {"private_runtime": str(runtime), "public_output": str(args.output.resolve()),
              "local": {"id": local_report["investigation_id"], **_project(local_report)}}
    if live_report:
        result["live"] = {"id": live_report["investigation_id"], **_project(live_report)}
    print(json.dumps(result, indent=2))
    if args.live and (not live_report or live_report["security"]["status"] != "verified"
                      or live_report["model_reasoning"]["status"] != "verified_tool_output"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
