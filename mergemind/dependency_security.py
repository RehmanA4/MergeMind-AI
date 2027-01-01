"""Read pinned dependency declarations and project verified advisory evidence."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re
import time
import tomllib

from mergemind import blast_model
from mergemind.produck.policy import ProduckError
from mergemind.trace import assert_live

_MANIFESTS = {"pyproject.toml", "uv.lock", "poetry.lock", "pdm.lock", "pipfile.lock",
              "package.json", "package-lock.json", "npm-shrinkwrap.json"}
_PINS = re.compile(r"[0-9][A-Za-z0-9_.+!-]{0,79}\Z")
_REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,199})(?:\[[^\]]*\])?\s*(.*)$")
_OSV_ID = re.compile(r"[A-Z][A-Za-z0-9_.-]{2,89}\Z")
_ALIASES = {"pyyaml": "yaml", "pillow": "PIL", "beautifulsoup4": "bs4", "scikit-learn": "sklearn",
            "python-dateutil": "dateutil", "typing-extensions": "typing_extensions"}
_MAX_FILES = 32
_MAX_BYTES = 1024 * 1024
_MAX_LOOKUPS = 4


def tracked(path):
    name = PurePosixPath(path).name.lower()
    return name in _MANIFESTS or bool(re.fullmatch(r"requirements(?:[-_][a-z0-9_-]+)?\.txt", name))


def _python_req(line):
    match = _REQ.match(line.strip().split("#", 1)[0])
    if not match:
        return None
    name, spec = match.groups()
    spec = spec.split(" --hash=", 1)[0].strip()
    # Conditional and direct references lack a universal resolved version.
    exact = spec[2:].strip() if spec.startswith("==") and ";" not in spec else ""
    return name, exact, spec


def _pairs(data):
    return data.items() if isinstance(data, dict) else ()


def _declared(rows):
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, str) and (parsed := _python_req(row)):
            yield parsed


def _parse(path, raw):
    name = PurePosixPath(path).name.lower()
    if name.startswith("requirements"):
        yield from (("PyPI", *entry) for entry in _declared(raw.decode("utf-8-sig").splitlines()))
        return
    if name in {"pyproject.toml", "uv.lock", "poetry.lock", "pdm.lock"}:
        doc = tomllib.loads(raw.decode("utf-8-sig"))
        if name == "pyproject.toml":
            project = doc.get("project", {})
            groups = [project.get("dependencies", []), *dict(_pairs(project.get("optional-dependencies"))).values(),
                      *dict(_pairs(doc.get("dependency-groups"))).values()]
            for group in groups:
                yield from (("PyPI", *entry) for entry in _declared(group))
            poetry = doc.get("tool", {}).get("poetry", {})
            for package, spec in _pairs(poetry.get("dependencies")):
                if package != "python":
                    version = spec if isinstance(spec, str) else spec.get("version", "") if isinstance(spec, dict) else ""
                    conditional = isinstance(spec, dict) and bool(set(spec) - {"version", "extras"})
                    yield "PyPI", package, version.removeprefix("==").strip() if not conditional else "", version
        else:
            for row in doc.get("package", []):
                if isinstance(row, dict):
                    yield "PyPI", row.get("name"), row.get("version"), row.get("version")
        return
    doc = json.loads(raw)
    if name == "pipfile.lock":
        for group in ("default", "develop"):
            for package, spec in _pairs(doc.get(group)):
                if isinstance(spec, dict):
                    pin = spec.get("version", "")
                    yield "PyPI", package, pin.removeprefix("==") if pin.startswith("==") else "", pin
        return
    if name == "package.json":
        for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            for package, version in _pairs(doc.get(group)):
                yield "npm", package, version, version
        return
    if isinstance(doc.get("packages"), dict):
        for location, row in doc["packages"].items():
            if isinstance(row, dict) and "node_modules/" in location and not row.get("link"):
                version = row.get("version")
                yield "npm", location.rsplit("node_modules/", 1)[-1], version, version
        return
    pending = [doc.get("dependencies", {})]
    while pending:
        for package, row in _pairs(pending.pop()):
            if isinstance(row, dict):
                yield "npm", package, row.get("version"), row.get("version")
                pending.append(row.get("dependencies", {}))


def collect(git, base, head, changes):
    """git is the existing bounded, epoch-checked local Git reader."""
    selected = sorted(path for path in changes if tracked(path))
    if not selected:
        return {"changes": [], "coverage": "no_dependency_files_changed", "skipped": []}
    scopes = {PurePosixPath(path).parent.as_posix() for path in selected}
    names = _MANIFESTS | {"Pipfile.lock"}
    targets = sorted(set(selected) | {name if scope == "." else f"{scope}/{name}"
                                     for scope in scopes for name in names})
    skipped = []

    def inventory(commit, side):
        records = defaultdict(lambda: {"versions": set(), "specifiers": set(), "files": set()})
        if len(targets) > _MAX_FILES * 8:
            skipped.append(f"{side}: manifest path limit")
            return records
        tree = git("--literal-pathspecs", "ls-tree", "-rlz", commit, "--", *targets).split(b"\0")
        total = 0
        for index, row in enumerate(filter(None, tree)):
            if index >= _MAX_FILES:
                skipped.append(f"{side}: manifest file limit")
                break
            metadata, filename = row.split(b"\t", 1)
            mode, kind, oid, size = metadata.split()
            path = filename.decode("utf-8", errors="replace")
            if path not in targets:
                continue
            if kind != b"blob" or mode not in {b"100644", b"100755"} or not size.isdigit() or total + int(size) > _MAX_BYTES:
                skipped.append(f"{side}: {path}")
                continue
            total += int(size)
            try:
                data = git("cat-file", "blob", oid.decode("ascii"))
                for eco, name, version, spec in _parse(path, data):
                    if not isinstance(name, str) or not re.fullmatch(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9][A-Za-z0-9_.-]{0,199}", name):
                        continue
                    name = re.sub(r"[-_.]+", "-", name).lower() if eco == "PyPI" else name
                    item = records[(PurePosixPath(path).parent.as_posix(), eco, name)]
                    if isinstance(version, str) and _PINS.fullmatch(version):
                        item["versions"].add(version)
                    # Raw specifiers may contain private package URLs. Compare fingerprints only.
                    if isinstance(spec, str):
                        item["specifiers"].add(sha256(spec.encode()).digest())
                    item["files"].add(path)
            except (ValueError, TypeError, AttributeError, RecursionError):
                skipped.append(f"{side}: {path}")
        return records

    old, new = inventory(base, "base"), inventory(head, "head")
    changes_out = []
    for scope, eco, name in sorted(old.keys() | new.keys()):
        key = (scope, eco, name)
        left, right = old[key], new[key]
        if (left["versions"], left["specifiers"]) == (right["versions"], right["specifiers"]):
            continue
        changes_out.append({"scope": scope, "ecosystem": eco, "name": name,
                            "base": sorted(left["versions"]), "head": sorted(right["versions"]),
                            "base_declared": bool(left["files"]), "head_declared": bool(right["files"]),
                            "manifests": sorted(left["files"] | right["files"])})
    return {"changes": changes_out[:100], "coverage": "partial" if skipped or len(changes_out) > 100 else "parsed",
            "skipped": sorted(set(skipped))[:30]}


def impacts(dependencies, snapshots):
    for change in dependencies["changes"]:
        ecosystem, name, scope = (change[key] for key in ("ecosystem", "name", "scope"))
        root = _ALIASES.get(name, name.replace("-", "_")) if ecosystem == "PyPI" else name
        for side, (imports, graph) in snapshots.items():
            roots = {path for path, imported in imports if imported == root and (scope == "." or path.startswith(scope + "/"))}
            paths = blast_model.paths_to(roots, graph)
            change[f"{side}_impact"] = {"modules": sorted(roots)[:24],
                                         "paths": dict(sorted(paths.items())[:40]),
                                         "tests": [path for path in sorted(paths) if re.search(
                                             r"(?:^|/)test_[^/]+\.py$|(?:_test\.py|\.(?:spec|test)\.[cm]?[jt]sx?)$", path
                                         )][:24]}


def _advisories(result, ecosystem, name, version):
    for item in result.body.get("vulns", [])[:80]:
        identifier = item.get("id")
        if not isinstance(identifier, str) or not _OSV_ID.fullmatch(identifier) or item.get("withdrawn"):
            continue
        affected = item.get("affected")
        if not isinstance(affected, list):
            continue
        fixes = set()
        ranges = []
        for row in affected:
            package = row.get("package") if isinstance(row, dict) else None
            if not isinstance(package, dict):
                continue
            label = package.get("name")
            if ecosystem == "PyPI" and isinstance(label, str):
                label = re.sub(r"[-_.]+", "-", label).lower()
            if (package.get("ecosystem"), label) != (ecosystem, name):
                continue
            ranges.append(row)
            for entry in row.get("ranges", []) if isinstance(row.get("ranges"), list) else []:
                if isinstance(entry, dict) and entry.get("type") in {"SEMVER", "ECOSYSTEM"}:
                    for event in entry.get("events", []) if isinstance(entry.get("events"), list) else []:
                        pin = event.get("fixed") if isinstance(event, dict) else None
                        if isinstance(pin, str) and _PINS.fullmatch(pin):
                            fixes.add(pin)
        if not ranges:
            continue
        db = item.get("database_specific")
        severity = db.get("severity") if isinstance(db, dict) else None
        vectors = []
        for entry in item.get("severity", []) if isinstance(item.get("severity"), list) else []:
            if (isinstance(entry, dict) and entry.get("type") in {"CVSS_V2", "CVSS_V3", "CVSS_V4"}
                    and isinstance(entry.get("score"), str) and re.fullmatch(r"[A-Z0-9:./_-]{1,160}", entry["score"])):
                vectors.append(entry["score"])
        aliases = [value for value in item.get("aliases", []) if isinstance(value, str) and _OSV_ID.fullmatch(value)
                   ] if isinstance(item.get("aliases"), list) else []
        yield identifier, {"id": identifier, "aliases": sorted(set(aliases))[:12],
                           "severity": severity if isinstance(severity, str) and severity in {"LOW", "MEDIUM", "MODERATE", "HIGH", "CRITICAL"} else None,
                           "vectors": sorted(set(vectors))[:4], "affected_version": version, "fixed_versions": sorted(fixes)[:12]}


def _coalesce(matches):
    groups = []
    severity_rank = {None: 0, "LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
    for identifier, sides in sorted(matches.items()):
        names = {identifier} | {alias for items in sides.values() for item in items for alias in item["aliases"]}
        overlapping = [group for group in groups if group[0].intersection(names)]
        merged = {"base": list(sides["base"]), "head": list(sides["head"])}
        for group in overlapping:
            groups.remove(group)
            names.update(group[0])
            for side in merged:
                merged[side].extend(group[1][side])
        groups.append((names, merged))
    for names, sides in groups:
        published = {item["id"] for items in sides.values() for item in items}
        primary = min(published, key=lambda identifier: (not identifier.startswith("GHSA-"), identifier))
        normalized = {}
        for side, items in sides.items():
            by_evidence = defaultdict(list)
            for item in items:
                by_evidence[item["evidence_id"]].append(item)
            normalized[side] = [{**rows[0], "id": primary,
                                 "reported_ids": sorted({row["id"] for row in rows}),
                                 "severity": max((row["severity"] for row in rows), key=severity_rank.get),
                                 "vectors": sorted({v for row in rows for v in row["vectors"]})[:4],
                                 "fixed_versions": sorted({v for row in rows for v in row["fixed_versions"]})[:12]}
                                for _, rows in sorted(by_evidence.items())]
        yield primary, sorted(names - {primary}), normalized


def check(report, client, audit, run_epoch):
    dependencies = report["dependencies"]
    if not dependencies["changes"]:
        return {"status": "not_needed" if not dependencies["skipped"] else "partial", "lookups": [], "advisories": []}
    deadline = time.monotonic() + 55
    observed = {}
    evidence = []
    advisories = []
    for change in dependencies["changes"]:
        eco, name = change["ecosystem"], change["name"]
        matches = defaultdict(lambda: {"base": [], "head": []})
        complete = {}
        for side in ("head", "base"):
            complete[side] = dependencies["coverage"] == "parsed" and (bool(change[side]) or not change[side + "_declared"])
            for version in change[side]:
                assert_live(run_epoch, "dependency advisory lookup")
                key = (eco, name, version)
                if key not in observed and (len(evidence) >= _MAX_LOOKUPS or time.monotonic() >= deadline):
                    complete[side] = False
                    continue
                if key not in observed:
                    eid = "osv-" + sha256(json.dumps(key).encode()).hexdigest()[:16]
                    row = {"evidence_id": eid, "provider": "osv", "operation": "osv.query", "ecosystem": eco,
                           "package": name, "version": version}
                    try:
                        result = client.lookup_osv(*key, trace=audit, run_epoch=run_epoch)
                        parsed = dict(_advisories(result, *key))
                        partial = result.body_truncated or len(result.body.get("vulns", [])) != len(parsed)
                        row.update(status="partial" if partial else "verified", upstream_status=result.upstream_status,
                                   references=list(result.evidence_refs), request_ids=list(result.request_ids),
                                   duration_ms=result.duration_ms, advisory_ids=sorted(parsed))
                    except ProduckError as exc:
                        parsed = {}
                        row.update(status="unavailable", error=exc.as_dict())
                    observed[key] = row, parsed
                    evidence.append(row)
                    audit.log("blast_provider_evidence", **row)
                row, parsed = observed[key]
                complete[side] &= row["status"] == "verified"
                for identifier, info in parsed.items():
                    matches[identifier][side].append({**info, "evidence_id": row["evidence_id"]})
        change["security_coverage"] = "verified" if all(complete.values()) else "partial"
        for identifier, aliases, sides in _coalesce(matches):
            prior, current = sides["base"], sides["head"]
            transition = ("existing" if prior and current else
                          "introduced" if current and complete["base"] else
                          "resolved" if prior and complete["head"] else "unconfirmed_transition")
            advisories.append({"id": identifier, "aliases": aliases, "status": transition, "scope": change["scope"], "ecosystem": eco,
                               "package": name, "base": prior, "head": current,
                               "application_impact": "potential" if change["head_impact"]["modules"] else "not_traced",
                               "candidate_tests": change["head_impact"]["tests"]})
    status = "verified" if all(change["security_coverage"] == "verified" for change in dependencies["changes"]) else "partial"
    return {"status": status, "lookups": evidence, "advisories": advisories}


def apply_assessment(report):
    security = report["security"]
    affected = [row for row in security["advisories"] if row["head"]]
    new = [row for row in affected if row["status"] == "introduced"]
    if affected:
        points = 42 if new else 26
        risk = report["risk"]
        risk["factors"].append({"reason": "Verified advisory on a head dependency", "points": points,
                                "paths": sorted({p for change in report["dependencies"]["changes"] for p in change["manifests"]}),
                                "evidence_ids": sorted({item["evidence_id"] for row in affected for item in row["head"]})})
        risk["score"] = min(100, risk["score"] + points)
        risk["level"] = "high" if risk["score"] >= 60 else "medium" if risk["score"] >= 20 else "low"
        if report["readiness"]["status"] != "blocked":
            report["readiness"] = {"status": "security_review_required",
                                   "reason": "Verify remediation and applicability of advisories confirmed for head dependency versions."}
    elif (security["status"] in {"not_requested", "partial"}
          and (report["dependencies"]["changes"] or report["dependencies"]["coverage"] == "partial")):
        if report["readiness"]["status"] != "blocked":
            report["readiness"] = {"status": "security_evidence_required",
                                   "reason": "Dependency changes lack complete advisory evidence."}
