"""Compute Python import impact from two pinned, local Git snapshots."""
import ast
from collections import defaultdict, deque
from contextlib import redirect_stdout
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import time

from mergemind import blast_model, dependency_security, review, trace
from mergemind.guard import SECRET_FILE
from mergemind.produck.redaction import Redactor
from mergemind.tools import scrubbed_env
from mergemind.trace import Cancelled, assert_live, epoch

_COMMIT = re.compile(r"[a-fA-F0-9]{7,64}\Z")
_OID = re.compile(rb"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")
_MAX_OUTPUT = 12 * 1024 * 1024
_MAX_SOURCE = 8 * 1024 * 1024
_MAX_EDGES = 20_000


class AnalysisError(Exception):
    """A safe error without Git stderr or source text."""


def _git(repo: Path, run_epoch: int, *args: str, data: bytes = b"") -> bytes:
    assert_live(run_epoch, "blast radius Git read")
    env = scrubbed_env()
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="")
    deadline = time.monotonic() + 15
    with tempfile.TemporaryFile() as batch, tempfile.TemporaryFile() as output:
        batch.write(data)
        batch.seek(0)
        try:
            process = subprocess.Popen(
                ["git", "--no-pager", "-c", "core.fsmonitor=false", *args], cwd=repo,
                env=env, stdin=batch, stdout=output, stderr=subprocess.DEVNULL,
            )
        except OSError:
            raise AnalysisError("Git or the local repository is unavailable.") from None
        try:
            while True:
                assert_live(run_epoch, "blast radius Git read")
                if os.fstat(output.fileno()).st_size > _MAX_OUTPUT:
                    raise AnalysisError("Git output exceeded the analysis limit.")
                if process.poll() is not None:
                    break
                if time.monotonic() >= deadline:
                    raise AnalysisError("Local Git read timed out.")
                time.sleep(0.025)
            if process.returncode:
                raise AnalysisError("Local Git read failed. Verify both commits are available locally.")
            output.seek(0)
            result = output.read(_MAX_OUTPUT + 1)
            if len(result) > _MAX_OUTPUT:
                raise AnalysisError("Git output exceeded the analysis limit.")
            return result
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _pin(repo: Path, value: str, run_epoch: int) -> str:
    if not _COMMIT.fullmatch(value):
        raise AnalysisError("Supply a base and head commit SHA.")
    oid = _git(repo, run_epoch, "rev-parse", "--verify", "--end-of-options", value + "^{commit}").strip()
    if not _OID.fullmatch(oid):
        raise AnalysisError("Git returned an invalid commit SHA.")
    return oid.decode("ascii")


def _path(raw: bytes) -> str:
    return raw.decode("utf-8", errors="backslashreplace")


def _changes(repo: Path, base: str, head: str, run_epoch: int) -> dict[str, str]:
    entries = _git(repo, run_epoch, "diff", "--name-status", "--no-renames", "--no-ext-diff",
                   "--no-textconv", "-z", base, head, "--").split(b"\0")
    return {_path(path): status.decode("ascii") for status, path in zip(entries[::2], entries[1::2])
            if path and not SECRET_FILE.search(_path(path))}


def _module(path: str) -> tuple[str, bool] | None:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if len(parts) > 1 and parts[0] == "src":
        parts.pop(0)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    if parts and all(part.isidentifier() for part in parts):
        return ".".join(parts), package
    return None


def _snapshot(repo: Path, commit: str, run_epoch: int):
    tree = _git(repo, run_epoch, "ls-tree", "--full-tree", "-r", "-l", "-z", commit)
    candidates = {}
    index = defaultdict(list)
    skipped = 0
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, kind, oid, raw_size = metadata.split()
        path = _path(raw_path)
        if not path.endswith((".py", *blast_model.JS_EXT)) or SECRET_FILE.search(path):
            continue
        python = path.endswith(".py")
        module = _module(path) if python else None
        if kind != b"blob" or mode not in (b"100644", b"100755") or python and module is None:
            skipped += 1
            continue
        if module:
            index[module[0]].append(path)
        candidates[path] = (module, oid, int(raw_size))
    ambiguous = {name for name, paths in index.items() if len(paths) > 1}
    modules = {name: paths[0] for name, paths in index.items() if name not in ambiguous}
    local_roots = {name.partition(".")[0] for name in index}
    selected = {}
    total = 0
    for path, (module, oid, size) in candidates.items():
        if (module and module[0] in ambiguous or size > 128 * 1024
                or total + size > _MAX_SOURCE or len(selected) >= 500):
            skipped += 1
            continue
        selected[path] = (module, oid, size)
        total += size
    if not selected:
        return set(candidates), [], {"parsed": 0, "skipped": skipped, "languages": {}}, {}, {}, []

    batch = _git(repo, run_epoch, "cat-file", "--batch",
                 data=b"".join(oid + b"\n" for _, oid, _ in selected.values()))
    offset = 0
    edges = []
    languages = defaultdict(int)
    definitions, excerpts, external = {}, {}, []
    for path, (module, oid, size) in selected.items():
        assert_live(run_epoch, "blast radius parsing")
        header_end = batch.find(b"\n", offset)
        start = header_end + 1
        if (header_end < offset or batch[offset:header_end].split() != [oid, b"blob", str(size).encode()]
                or batch[start + size:start + size + 1] != b"\n"):
            raise AnalysisError("Git returned an incomplete snapshot.")
        try:
            source = batch[start:start + size]
            if module:
                name, package = module
                tree = ast.parse(source)
                package_name = name if package else name.rpartition(".")[0]
                observed = list(_imports(tree, package_name))
                imports = [(modules[imported], line) for imported, line in observed if imported in modules]
                roots = {imported for imported, _ in observed if "." not in imported and imported not in local_roots}
                symbols = blast_model.python_symbols(tree)
                language = "python"
            else:
                imports, symbols, roots = blast_model.javascript(source, path, candidates)
                language = "javascript_typescript"
            definitions[path] = blast_model.fingerprints(symbols)
            line_numbers = sorted({line for _, line in imports} | {line for _, line, _ in symbols.values()})[:8]
            lines = source.decode("utf-8", errors="replace").splitlines()
            excerpts[path] = [{"line": line, "text": safe} for line in line_numbers if line <= len(lines)
                              and (safe := review.safe_source_line(lines[line - 1])) is not None]
        except (SyntaxError, ValueError, RecursionError):
            skipped += 1
        else:
            languages[language] += 1
            external.extend((path, root) for root in roots)
            edges.extend((path, target, line) for target, line in set(imports) if target != path)
            if len(edges) > _MAX_EDGES:
                raise AnalysisError("Dependency graph exceeded the analysis limit.")
        offset = start + size + 1
    return set(candidates), edges, {"parsed": sum(languages.values()), "skipped": skipped,
                                   "languages": dict(languages)}, definitions, excerpts, external


def _imports(tree: ast.AST, package: str):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = []
            prefix = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                if len(parts) < node.level:
                    continue
                prefix = ".".join(parts[:len(parts) - node.level + 1] + ([prefix] if prefix else []))
            if prefix:
                names = [prefix] + [f"{prefix}.{alias.name}" for alias in node.names if alias.name != "*"]
        else:
            continue
        for name in names:
            parts = name.split(".")
            for depth in range(1, len(parts) + 1):
                yield ".".join(parts[:depth]), node.lineno


def _impact(paths: set[str], changes: dict[str, str], edges: list, run_epoch: int):
    reverse = defaultdict(set)
    for importer, dependency, _ in edges:
        reverse[dependency].add(importer)
    distances = dict.fromkeys(sorted(paths.intersection(changes)), 0)
    queue = deque(distances)
    while queue:
        assert_live(run_epoch, "blast radius traversal")
        dependency = queue.popleft()
        for importer in sorted(reverse[dependency]):
            if importer not in distances:
                distances[importer] = distances[dependency] + 1
                queue.append(importer)
    evidence = [{"importer": importer, "dependency": dependency, "line": line}
                for importer, dependency, line in sorted(set(edges))
                if importer in distances and dependency in distances]
    return distances, evidence


def _local_evidence(repo: Path, base: str, head: str, run_id: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,159}", run_id):
        raise AnalysisError("Invalid local review run ID.")
    runs = trace.RUNS.resolve()
    path = runs / run_id / "trace.jsonl"
    try:
        if path.resolve() != path or not path.is_file():
            raise AnalysisError("Local review trace is missing or is a link.")
        with path.open("rb") as stream:
            raw = stream.read(_MAX_OUTPUT + 1)
        if len(raw) > _MAX_OUTPUT:
            raise AnalysisError("Local review trace exceeded the analysis limit.")
        text = raw.decode("utf-8")
    except (OSError, UnicodeError):
        raise AnalysisError("Local review trace is unreadable.") from None
    if not trace.verify_trace(text, run_id, strict=True)["ok"]:
        raise AnalysisError("Local review trace failed strict signature verification.")
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    starts = [row for row in rows if row.get("kind") == "run_start"]
    ends = [index for index, row in enumerate(rows) if row.get("kind") == "run_end"]
    event = starts[0].get("event", {}) if len(starts) == 1 else {}
    if (not isinstance(event, dict) or event.get("type") != "pull_request"
            or event.get("base") != base or event.get("ref") != head
            or not isinstance(event.get("repo"), str)
            or (trace.ROOT / event["repo"]).resolve() != repo.resolve()
            or len(ends) != 1):
        raise AnalysisError("Local review trace does not match a completed review of these snapshots.")
    evidence = next((row for row in reversed(rows[:ends[0]]) if row.get("kind") == "review_evidence"), {})
    tests = evidence.get("tests", {})
    result = {}
    for side in ("base", "head"):
        pair = tests.get(side) if isinstance(tests, dict) else None
        if isinstance(pair, list) and len(pair) == 2 and all(type(value) is int for value in pair):
            result[side] = {"exit_code": pair[0], "reported_test_count": pair[1]}
    count = evidence.get("new_failures")
    backend = starts[0].get("backend")
    review_mode = ("replay" if backend == "replay" else "checks_only" if backend == "checks-only"
                   else "agent_review" if backend else "unspecified")
    return {"status": "verified_trace", "run_id": run_id, "review_mode": review_mode, "tests": result,
            "new_failures": count if type(count) is int and count >= 0 else None}


def analyze(repo: Path, base: str, head: str, *, run_epoch: int | None = None, review_run: str | None = None) -> dict:
    """Return impact distances and source-line evidence. Never execute checkout code."""
    run_epoch = epoch() if run_epoch is None else run_epoch
    base, head = _pin(repo, base, run_epoch), _pin(repo, head, run_epoch)
    changes = _changes(repo, base, head, run_epoch)
    dependencies = dependency_security.collect(lambda *args: _git(repo, run_epoch, *args), base, head, changes)
    snapshots, definitions, relations, graph_cycles = {}, {}, {}, {}
    dependency_inputs = {}
    for side, commit in (("base", base), ("head", head)):
        paths, edges, coverage, definitions[side], excerpts, external = _snapshot(repo, commit, run_epoch)
        dependency_inputs[side] = external, edges
        distances, evidence = _impact(paths, changes, edges, run_epoch)
        relations[side] = {(src, dst) for src, dst, _ in edges}
        graph_cycles[side] = blast_model.cycles(edges)
        cycles = [group for group in graph_cycles[side] if set(group).intersection(distances)]
        seeds = paths.intersection(changes)
        upstream = blast_model.paths_to(seeds, [(dst, src, line) for src, dst, line in edges])
        snapshots[side] = {"coverage": coverage, "distance": distances, "imports": evidence, "cycles": cycles,
                           "dependencies": [{"importer": src, "dependency": dst, "line": line}
                                            for src, dst, line in sorted(set(edges)) if src in distances],
                           "source_excerpts": {path: excerpts[path] for path in distances if excerpts.get(path)},
                           "paths": blast_model.paths_to(seeds, edges),
                           "dependency_paths": {path: chain[::-1] for path, chain in upstream.items()}}
    tests = [path for path in sorted(snapshots["head"]["distance"])
             if PurePosixPath(path).name.startswith("test_") or path.endswith("_test.py")]
    js_tests = [path for path in sorted(snapshots["head"]["distance"])
                if path.endswith(blast_model.JS_EXT) and re.search(r"\.(?:test|spec)\.", path)]
    affected = snapshots["base"]["distance"].keys() | snapshots["head"]["distance"].keys()
    dependency_security.impacts(dependencies, dependency_inputs)
    report = {
        "base": base, "head": head, "changed": changes, "snapshots": snapshots,
        "dependencies": dependencies,
        "security": {"status": "not_requested", "lookups": [], "advisories": []},
        "symbols": blast_model.symbol_changes(changes, definitions["base"], definitions["head"]),
        "comparison": {
            "added_edges": [list(pair) for pair in sorted(relations["head"] - relations["base"]) if affected.intersection(pair)],
            "removed_edges": [list(pair) for pair in sorted(relations["base"] - relations["head"]) if affected.intersection(pair)],
            "introduced_cycles": [cycle for cycle in snapshots["head"]["cycles"] if cycle not in graph_cycles["base"]],
            "resolved_cycles": [cycle for cycle in snapshots["base"]["cycles"] if cycle not in graph_cycles["head"]],
            "newly_affected": sorted(snapshots["head"]["distance"].keys() - snapshots["base"]["distance"].keys() - changes.keys()),
            "no_longer_affected": sorted(snapshots["base"]["distance"].keys() - snapshots["head"]["distance"].keys() - changes.keys()),
        },
        "verification": {"pytest_paths": tests, "javascript_test_paths": js_tests,
                         "status": "recommended", "fallback": "Run the repository's configured checks when no importing tests are found."},
        "local_evidence": _local_evidence(repo, base, head, review_run) if review_run else {"status": "not_requested"},
        "external_evidence": {"status": "not_requested"},
        "limitations": [
            "Python root/src imports and JS/TS static relative imports only. Dynamic imports, aliases and package resolution are incomplete.",
            "JS/TS symbols are lexical candidates. Static reachability does not establish runtime behavior.",
        ],
    }
    report.update(blast_model.assess(report))
    dependency_security.apply_assessment(report)
    assert_live(run_epoch, "blast radius result")
    return Redactor(os.environ.get("PRODUCK_API_KEY")).json(report)


def run_cli(args) -> int:
    from mergemind.investigator import investigate

    try:
        with redirect_stdout(sys.stderr):
            report = investigate(args.repo, args.base, args.head, review_run=args.review_run,
                                 public_repo=args.public_github, mode="live" if args.public_github or args.live else "local")
    except (AnalysisError, Cancelled) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2))
    return 0
