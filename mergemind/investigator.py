"""Plan and run bounded investigations using the agent's signed trace and Stop epoch."""
from hashlib import sha256
import json
from pathlib import Path
import re
import time
import uuid

from mergemind import blast_radius, dependency_security, evidence_reasoning, trace
from mergemind.produck.client import Client
from mergemind.produck.policy import ProduckError
from mergemind.produck.redaction import Redactor

_SLUG = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")
_ID = re.compile(r"blast-[a-f0-9]{32}\Z")


def is_investigation(run_id: str) -> bool:
    return bool(_ID.fullmatch(run_id))


def recent() -> list[dict]:
    records = []
    for path in trace.RUNS.glob("blast-*/blast-radius.json"):
        try:
            if is_investigation(path.parent.name) and path.resolve() == path.absolute():
                records.append((path.stat().st_mtime, path.parent.name))
        except OSError:
            continue
    return [{"id": run_id, "updated": round(updated)} for updated, run_id in sorted(records, reverse=True)[:12]]


def integration_evidence() -> dict:
    """Summarize the newest recorded live attempt for each integration from verified exports."""
    result = {}
    for entry in recent():
        run_id = entry["id"]
        try:
            report = json.loads(export(run_id))
        except (blast_radius.AnalysisError, ValueError):
            continue
        if report.get("mode") != "live":
            continue
        public = [item for item in report.get("external_evidence", {}).get("operations", [])
                  if item.get("operation") in {"github.repository", "github.pulls"}]
        security = report.get("security", {})
        model = report.get("model_reasoning", {})
        if public and "github_public" not in result:
            state = "verified" if {item["operation"] for item in public
                                   if item["status"] == "verified"} == {"github.repository", "github.pulls"} else "partial"
            result["github_public"] = {"run_id": run_id, "status": state, "http": _execution_statuses(public)}
        if security.get("lookups") and "osv" not in result:
            result["osv"] = {"run_id": run_id, "status": security["status"],
                             "http": _execution_statuses(security["lookups"])}
        if model.get("status") not in (None, "not_requested") and "nvidia" not in result:
            result["nvidia"] = {"run_id": run_id, "status": model["status"],
                                "http": [model["http_status"]] if "http_status" in model else [],
                                "model": model.get("served_model")}
        if len(result) == 3:
            break
    return result


def _execution_statuses(rows: list[dict]) -> list[int]:
    codes = {row.get("upstream_status") or row.get("error", {}).get("upstream_status") for row in rows}
    return sorted(code for code in codes if type(code) is int and 100 <= code <= 599)


def _public(client, slug, report, audit, run_epoch):
    owner, repo = slug.split("/")
    evidence = []
    for operation, query in (("github.repository", None), ("github.pulls", {"per_page": 10, "state": "all"})):
        evidence_id = "github-" + operation.split(".")[1]
        try:
            result = client.execute(operation, {"owner": owner, "repo": repo}, query=query, trace=audit,
                                    run_epoch=run_epoch, public_only=True)
        except ProduckError as exc:
            evidence.append({"evidence_id": evidence_id, "operation": operation, "status": "unavailable",
                             "error": exc.as_dict()})
            continue
        row = {"evidence_id": evidence_id, "operation": operation, "repository": slug,
               "status": "partial" if result.body_truncated else "verified",
               "duration_ms": result.duration_ms, "upstream_status": result.upstream_status,
               "references": list(result.evidence_refs), "request_ids": list(result.request_ids)}
        if operation == "github.pulls" and not result.body_truncated:
            matches = []
            for pull in result.body:
                base, head = pull.get("base"), pull.get("head")
                if (isinstance(base, dict) and isinstance(head, dict)
                        and base.get("sha") == report["base"] and head.get("sha") == report["head"]
                        and isinstance(base.get("repo"), dict) and isinstance(base["repo"].get("full_name"), str)
                        and base["repo"]["full_name"].casefold() == slug.casefold() and type(pull.get("number")) is int):
                    matches.append(pull["number"])
            row["matching_pull_numbers"] = sorted(set(matches))
        evidence.append(row)
        audit.log("blast_provider_evidence", **row)
    return {"status": "partial", "mode": "live", "operations": evidence,
            "missing": ["Managed PR files, commit details, Actions and external service correlation"]}


def investigate(repo: Path, base: str, head: str, *, review_run: str | None = None,
                public_repo: str | None = None, mode: str = "local", run_epoch: int | None = None,
                client: Client | None = None) -> dict:
    """Run the fixed read-only plan. Reports are exported only after signed completion."""
    if mode not in {"local", "replay", "live"} or public_repo is not None and not _SLUG.fullmatch(public_repo):
        raise blast_radius.AnalysisError("Use a valid evidence mode and a GitHub owner/repository.")
    run_epoch = trace.epoch() if run_epoch is None else run_epoch
    trace.assert_live(run_epoch, "start investigation")
    run_id = "blast-" + uuid.uuid4().hex
    audit = trace.Trace(run_id)
    path = audit.path.with_name("blast-radius.json")
    pending = path.with_suffix(".pending")
    started = time.monotonic()
    plan = ["inspect_pinned_snapshots", "trace_dependency_paths", "recommend_verification"]
    if review_run:
        plan.append("verify_matching_local_review")
    if mode == "live" and public_repo:
        plan.append("discover_and_read_public_github")
    if mode == "live":
        plan.extend(["discover_and_query_exact_dependency_versions", "reason_over_validated_evidence"])
    audit.log("blast_plan", mode=mode, epoch=run_epoch, steps=plan)
    try:
        report = blast_radius.analyze(repo, base, head, run_epoch=run_epoch, review_run=review_run)
        audit.log("blast_snapshot", base=report["base"], head=report["head"], score=report["risk"]["score"],
                  coverage={side: data["coverage"] for side, data in report["snapshots"].items()})
        if mode == "live":
            client = client or Client.from_environment(mode="live")
            if public_repo:
                report["external_evidence"] = _public(client, public_repo, report, audit, run_epoch)
            else:
                report["external_evidence"] = {"status": "not_requested", "mode": "live", "operations": [], "missing": []}
            report["security"] = dependency_security.check(report, client, audit, run_epoch)
            dependency_security.apply_assessment(report)
            if report["security"]["status"] == "partial":
                report["external_evidence"]["status"] = "partial"
                report["external_evidence"]["missing"].append("Complete advisory lookup coverage")
            elif report["security"]["status"] == "verified" and not public_repo:
                report["external_evidence"]["status"] = "verified"
            report["model_reasoning"] = evidence_reasoning.reason(report, audit, run_epoch)
        elif mode == "replay":
            report["external_evidence"] = {"status": "not_requested", "mode": "replay", "operations": [],
                                           "missing": ["No external evidence was replayed or fetched."]}
        if mode != "live":
            report["model_reasoning"] = {"status": "not_requested", "findings": []}
        report.update(investigation_id=run_id, mode=mode, plan=plan,
                      duration_ms=round((time.monotonic() - started) * 1000))
        report = Redactor(None).json(report)
        blob = json.dumps(report, ensure_ascii=True, indent=2).encode()
        if len(blob) > blast_radius._MAX_OUTPUT:
            raise blast_radius.AnalysisError("Investigation report exceeded the export size limit.")
        trace.assert_live(run_epoch, "investigation export")
        pending.write_bytes(blob)
        digest = sha256(blob).hexdigest()
        with trace.live_commit(run_epoch, "investigation completion"):
            audit.log("blast_completed", sha256=digest, duration_ms=report["duration_ms"],
                      readiness=report["readiness"]["status"])
            pending.replace(path)
        return report
    except (blast_radius.AnalysisError, trace.Cancelled, OSError) as exc:
        audit.log("blast_aborted", status="stopped" if isinstance(exc, trace.Cancelled) else "failed")
        if isinstance(exc, OSError):
            raise blast_radius.AnalysisError("The local investigation report could not be saved.") from None
        raise
    finally:
        if pending.exists():
            try:
                pending.unlink()
            except OSError:
                pass


def export(run_id: str) -> str:
    if not is_investigation(run_id):
        raise blast_radius.AnalysisError("Invalid investigation ID.")
    folder = trace.RUNS.resolve() / run_id
    audit_path, report_path = folder / "trace.jsonl", folder / "blast-radius.json"
    try:
        if any(path.resolve() != path for path in (audit_path, report_path)):
            raise blast_radius.AnalysisError("Investigation export path is invalid.")
        with audit_path.open("rb") as stream:
            audit_data = stream.read(1_000_001)
        with report_path.open("rb") as stream:
            report = stream.read(blast_radius._MAX_OUTPUT + 1)
        if len(audit_data) > 1_000_000 or len(report) > blast_radius._MAX_OUTPUT:
            raise blast_radius.AnalysisError("Investigation export exceeds its size limit.")
        text = audit_data.decode()
        if trace.verify_trace(text, run_id, strict=True)["ok"]:
            last = json.loads(text.splitlines()[-1])
            if last.get("kind") == "blast_completed" and last.get("sha256") == sha256(report).hexdigest():
                return report.decode()
    except (OSError, UnicodeError):
        pass
    raise blast_radius.AnalysisError("No matching signed investigation export.")
