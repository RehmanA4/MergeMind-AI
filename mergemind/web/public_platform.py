"""Export verified fixture workflows and the shared frontend as an asset-only Worker site."""
import argparse
import base64
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from mergemind import investigator, trace
from mergemind.web.dashboard import PAGES, WEB_ASSETS, WEB_POLICY
from mergemind.web.site import EVAL, _detail


# These are the published synthetic shop workflows in the inherited evaluation scorecard.
CASES = (
    "20261129-161601-ec31-review-pr-42-partial-refunds-add-partial",
    "20261129-161525-7ec9-tests-fail-on-main-at-338bd59-tidy-prici",
    "20261129-161721-72ea-issue-57-discount-missing-on-my-order",
)
SECURITY_SNAPSHOTS = ("199dbcfb235f91da9a02cdf9139444f1b07fe822", "baf5d8e824984235e8b9513f6f2773443c4b0a86")
_OMIT = {"sig", "prev", "request_ids", "request_id", "router_request_ids", "url", "html_url",
         "workspace", "references", "outbox_path", "repo_path", "receipt_path", "repository"}
_HOST_PATH = re.compile(
    r"(?i)(?:[a-z]:[\\/]+(?:users|temp|windows)[\\/]|/(?:home|Users|tmp|private|mnt|workspace)/)[^\s\"'<>\x60]+"
)
_CREDENTIAL = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:nvapi-|gh[pousr]_|github_pat_|sk-(?:proj-|ant-)?)"
    rb"[A-Za-z0-9_-]{25,}|https://hooks\.slack\.com/services/[A-Za-z0-9_/-]{15,}"
)


def _sanitize(value):
    if isinstance(value, dict):
        return {key: _sanitize(item) for key, item in value.items() if key not in _OMIT}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, str):
        return _HOST_PATH.sub("[local path withheld]", value)
    return value


def _fixture(run_id):
    folder = EVAL / "traces" / run_id
    raw = (folder / "trace.jsonl").read_text(encoding="utf-8")
    check = trace.verify_trace(raw, run_id, chain_only=True)
    if check["bad_line"] is not None or check["status"] not in {"intact", "unverified"} or not check.get("head"):
        raise ValueError("Archived fixture chain did not verify.")
    detail = _detail(folder)
    detail["summary"]["group"] = "Inherited prOwl evaluation · synthetic shop"
    detail["summary"]["repo"] = "eval-shop"
    detail["chain"] = {"status": "source_chain_checked", "records": check["records"], "signed": False}
    detail["github_actions"] = []
    detail["records"] = [
        {key: value for key, value in row.items() if key != "outbox"}
        for row in detail["records"] if row["kind"] != "model"
    ]
    for row in detail["records"]:
        if row["kind"] == "run_start":
            row["event"]["repo"] = "eval-shop"
    return _sanitize(detail)


def _json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")


def _signed_exports(target, source, reports):
    files = ("evidence.json", "evidence.json.sig", "allowed-signers.txt")
    blob = (source / files[0]).read_bytes()
    summary = json.loads(blob)
    for report in reports:
        piece = summary[report["mode"]]
        if (piece["risk_score"], piece["runtime_ms"], piece["external_coverage"]) != (
            report["risk"]["score"], report["duration_ms"], report["external_evidence"]["status"]
        ):
            raise ValueError("The public signed summary does not match the source reports.")
    subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(source / files[2]), "-I", "mergemind-demo",
                    "-n", "mergemind-public-evidence", "-s", str(source / files[1])], input=blob,
                   check=True, capture_output=True, timeout=15)
    for file in files:
        shutil.copyfile(source / file, target / file)


def _integrations(live):
    def entry(statuses, state, **extra):
        return {"run_id": live["investigation_id"], "status": state,
                "http": sorted(set(statuses)), **extra}

    github = live["external_evidence"]["operations"]
    security = live["security"]
    model = live["model_reasoning"]
    return {"router": "recorded", "mode": "recorded", "configured": False, "providers": {
        "github": {"state": "connect_required", "operation": "github.pull_files"},
        "sentry": {"state": "not_checked"}, "vercel": {"state": "not_checked"},
    }, "executions": {
        "github_public": entry((row["upstream_status"] for row in github if row.get("upstream_status")),
                               "verified" if len(github) == 2 and all(row["status"] == "verified" for row in github) else "partial"),
        "osv": entry((row["upstream_status"] for row in security["lookups"] if row.get("upstream_status")), security["status"]),
        "nvidia": entry([model["http_status"]] if "http_status" in model else [], model["status"],
                        model=model.get("served_model")),
    }}


def build(output: Path, local_id: str, live_id: str, signed_assets: Path, *, cloud: bool = False) -> None:
    local, live = [json.loads(investigator.export(identifier)) for identifier in (local_id, live_id)]
    if (local["mode"], live["mode"]) != ("local", "live") or any(local[key] != live[key] for key in ("base", "head")):
        raise ValueError("Use the matching signed local and live assessments of the controlled fixture.")
    if (live["base"], live["head"]) != SECURITY_SNAPSHOTS:
        raise ValueError("The reports are outside the reviewed public release snapshots.")
    for report in (local, live):
        changes = report["dependencies"]["changes"]
        if len(changes) != 1 or tuple(changes[0].get(key) for key in ("name", "base", "head")) != ("requests", ["2.32.5"], ["2.19.1"]):
            raise ValueError("Only the controlled public dependency fixture is supported.")
    output.mkdir(parents=True, exist_ok=False)
    assets = PAGES["/"].parent
    for name in WEB_ASSETS.keys() - {"monitor.js"} | {"public-platform.css"}:
        shutil.copyfile(assets / name, output / name)
    pages = {**PAGES, "/investigate": PAGES["/"]} if cloud else PAGES
    for route, source in pages.items():
        if route == "/index.html":
            continue
        html = source.read_text(encoding="utf-8")
        marker = '<meta name="mergemind-recorded" content="1"><link rel="stylesheet" href="/public-platform.css">'
        if cloud:
            marker += '<meta name="mergemind-cloud" content="1">'
        if route == "/walkthrough":
            marker += '<meta name="prowl-static" content="1">'
        html = html.replace("</head>", marker + "\n</head>", 1)
        filename = "index.html" if route == "/" else route[1:] + ".html"
        (output / filename).write_text(html, encoding="utf-8")
    records = [_fixture(identifier) for identifier in CASES]
    summaries = [detail["summary"] for detail in records]
    for detail in records:
        _json(output / "data" / "runs" / (detail["summary"]["id"] + ".json"), detail)
    _json(output / "data/state.json", {"runs": summaries, "pending": [], "sentinel": [], "killed": False,
          "watcher": {"alive": False}, "allowed_repos": ["eval-shop"], "publishing": False,
          "now": max(datetime.fromisoformat(row["started"]).timestamp() for row in summaries)})
    _json(output / "data/integrations.json", _integrations(live))
    _json(output / "data/investigations.json", {"repositories": [], "recent": [
        {"id": live_id, "label": "Recorded live · dependency security"},
        {"id": local_id, "label": "Local · same pinned snapshots"},
    ], "comparison": {report["mode"]: report["risk"]["score"] for report in (local, live)}})
    for report in (local, live):
        _json(output / "data/investigations" / (report["investigation_id"] + ".json"), _sanitize(report))
    _signed_exports(output, signed_assets, (local, live))
    for name, filename in (("LICENSE", "license.txt"), ("THIRD_PARTY_NOTICES.md", "notices.txt")):
        shutil.copyfile(trace.ROOT / name, output / filename)
    (output / "healthz").write_text("ok\n", encoding="ascii")
    (output / "_headers").write_text(f"/*\n  Content-Security-Policy: {WEB_POLICY}; frame-ancestors 'none'\n"
                                     "  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n", encoding="utf-8")
    configured = [value.encode() for name, value in os.environ.items()
                  if len(value) >= 10 and re.search(r"TOKEN|API_KEY|PASSWORD|SECRET|WEBHOOK", name)]
    needles = {item for secret in configured for item in (secret, base64.b64encode(secret), secret.hex().encode())}
    for path in output.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            if _CREDENTIAL.search(data) or any(secret in data for secret in needles):
                raise ValueError(f"Potential credential detected in public asset {path.name}.")


def main():
    from mergemind.__main__ import load_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--local-id", required=True)
    parser.add_argument("--live-id", required=True)
    parser.add_argument("--signed-assets", required=True, type=Path)
    parser.add_argument("--cloud", action="store_true", help="Include the Cloud Lite investigation workspace.")
    args = parser.parse_args()
    load_env()
    build(args.output, args.local_id, args.live_id, args.signed_assets, cloud=args.cloud)


if __name__ == "__main__":
    main()
