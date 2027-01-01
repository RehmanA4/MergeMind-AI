"""Static language adapters and the evidence-derived blast radius assessment."""
import ast
from collections import defaultdict, deque
from hashlib import sha256
import posixpath
from pathlib import PurePosixPath
import re

JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
_JS_WORD = re.compile(r"[A-Za-z_$][\w$]*\Z")
_JS_TOKEN = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|[A-Za-z_$][\w$]*|\d+(?:\.\d+)?|[^\s]""")
_CRITICAL = re.compile(r"(?:^|[/_.-])(?:auth(?:entication|orization)?|permissions?|access[-_]?control|session|policy)(?:[/_.-]|$)", re.I)
_DOC = {".md", ".rst", ".txt", ".adoc"}


def python_symbols(tree):
    symbols = {}

    def visit(body, prefix=""):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + node.name
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                symbols[name] = (kind, node.lineno, ast.dump(node, include_attributes=False))
                visit(node.body, name + ".")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        symbols[prefix + target.id] = ("binding", node.lineno, ast.dump(node, include_attributes=False))

    visit(tree.body)
    return symbols


def javascript(source, path, paths):
    """Recognize static relative imports and named declarations without running JS."""
    text = source.decode("utf-8-sig")
    tokens = []
    line, offset = 1, 0
    for match in _JS_TOKEN.finditer(text):
        line += text.count("\n", offset, match.start())
        token = match.group()
        if not token.startswith(("//", "/*")):
            tokens.append((token, line))
        line += token.count("\n")
        offset = match.end()
    words = [token for token, _ in tokens]
    imports, symbols, packages = [], {}, set()
    for index, (word, line) in enumerate(tokens):
        following = words[index + 1:index + 3]
        if word in {"import", "export", "require"} and following:
            candidate = following[0]
            if candidate == "(":
                candidate = following[1] if word == "require" and len(following) > 1 else ""
            elif candidate == ".":
                candidate = ""
            elif candidate[0] not in "'\"":
                for cursor in range(index + 1, min(len(words) - 1, index + 160)):
                    if words[cursor] == "from":
                        candidate = words[cursor + 1]
                        break
                    if words[cursor] in {";", "import", "export", "function", "class", "const", "let", "var"}:
                        break
            if candidate.startswith(("'./", "'../", "\"./", "\"../")):
                relative = posixpath.normpath(posixpath.join(posixpath.dirname(path), candidate[1:-1]))
                stem, ext = posixpath.splitext(relative)
                choices = ([relative] + [stem + target for target in (".ts", ".tsx", ".mts", ".cts")]
                           if ext in JS_EXT else [relative] + [relative + target for target in JS_EXT]
                           + [relative + "/index" + target for target in JS_EXT])
                target = next((choice for choice in choices if choice in paths), None)
                if target:
                    imports.append((target, line))
            elif candidate.startswith(("'", "\"")) and len(candidate) > 2:
                spec = candidate[1:-1]
                parts = spec.split("/")
                if re.fullmatch(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9][A-Za-z0-9_./-]*", spec):
                    packages.add("/".join(parts[:2]) if spec.startswith("@") else parts[0])
        if word in {"function", "class", "const", "let", "var", "interface", "type", "enum"} and following:
            name = following[0]
            if not _JS_WORD.fullmatch(name):
                continue
            depth, end = 0, index + 1
            limit = min(len(words) - 1, index + 2048)
            while end < limit:
                end += 1
                value = words[end]
                if value in {"{", "(", "["}:
                    depth += 1
                elif value in {"}", ")", "]"}:
                    depth -= 1
                if depth < 0 or depth == 0 and (
                    value in {";", "}"} or tokens[end][1] > line and value in {"export", "const", "function", "class"}
                ):
                    break
            kind = "binding" if word in {"const", "let", "var"} else word
            symbols[name] = (kind, line, " ".join(words[index:end + 1]))
    return imports, symbols, packages


def fingerprints(symbols):
    return {name: (kind, line, sha256(source.encode("utf-8", "surrogatepass")).hexdigest())
            for name, (kind, line, source) in symbols.items()}


def symbol_changes(paths, before, after):
    result = {}
    for path in sorted(paths):
        old, new = before.get(path, {}), after.get(path, {})
        changes = []
        for name in sorted(old.keys() | new.keys()):
            left, right = old.get(name), new.get(name)
            if left and right and left[2] == right[2]:
                continue
            changes.append({"symbol": name, "kind": (right or left)[0],
                            "status": "modified" if left and right else "added" if right else "removed",
                            "base_line": left[1] if left else None, "head_line": right[1] if right else None})
        if changes:
            result[path] = changes
    return result


def cycles(edges):
    graph = defaultdict(set)
    for importer, dependency, _ in edges:
        graph[importer].add(dependency)
    order, stack, active, indices, groups = [], [], set(), {}, []

    def visit(node):
        index = len(order)
        indices[node] = index
        order.append(node)
        stack.append(node)
        active.add(node)
        low = index
        for target in sorted(graph.get(node, ())):
            if target not in indices:
                low = min(low, visit(target))
            elif target in active:
                low = min(low, indices[target])
        if low == index:
            group = []
            while True:
                member = stack.pop()
                active.remove(member)
                group.append(member)
                if member == node:
                    break
            if len(group) > 1 or node in graph[node]:
                groups.append(sorted(group))
        return low

    for node in sorted(graph):
        if node not in indices:
            visit(node)
    return sorted(groups)


def paths_to(seeds, edges):
    reverse = defaultdict(set)
    for importer, dependency, _ in edges:
        reverse[dependency].add(importer)
    paths = {seed: [seed] for seed in sorted(seeds)}
    pending = deque(paths)
    while pending:
        dependency = pending.popleft()
        for importer in sorted(reverse[dependency]):
            if importer not in paths:
                paths[importer] = [importer, *paths[dependency]]
                pending.append(importer)
    return paths


def assess(report):
    changes = report["changed"]
    head, base = (report["snapshots"][side] for side in ("head", "base"))
    impacted = {**base["distance"], **head["distance"]}
    classification = {path: "changed" if path in changes else "direct" if distance == 1 else "transitive"
                      for path, distance in sorted({**dict.fromkeys(changes, 0), **impacted}.items())}
    def documentation(path):
        file = PurePosixPath(path)
        return ((file.suffix.lower() in _DOC and not file.name.lower().startswith("requirements"))
                or file.name.lower() in {"readme", "changelog", "contributing"})

    executable = [path for path in changes if not documentation(path)]
    dependents = [path for path in impacted if path not in changes]
    critical = [path for path in executable if _CRITICAL.search(path) or any(
        _CRITICAL.search(item["symbol"]) for item in report["symbols"].get(path, ())
    )]
    added_cycles = report["comparison"]["introduced_cycles"]
    local = report["local_evidence"]
    regressions = local.get("new_failures")
    factors = []

    def add(reason, points, references):
        if points:
            factors.append({"reason": reason, "points": points, "paths": sorted(references)[:30]})

    add("Documentation changed", 5 if changes and not executable else 0, changes)
    add("Source or configuration changed", min(32, 22 + 2 * len(executable)) if executable else 0, executable)
    add("Importers reachable in either snapshot", min(30, 5 * len(dependents)), dependents)
    add("Changed access-control indicators", 35 if critical else 0, critical)
    add("New affected dependency cycles", min(20, 10 * len(added_cycles)), {p for group in added_cycles for p in group})
    add("New failures in matching signed review", 25 if regressions else 0, ())
    score = min(100, sum(factor["points"] for factor in factors))
    if regressions:
        readiness, reason = "blocked", "Matching signed review reported new test failures."
    elif added_cycles:
        readiness, reason = "review_required", "Inspect newly introduced dependency cycles before merging."
    elif not executable and changes:
        readiness, reason = "documentation_review", "Review the documentation diff and run repository documentation checks."
    elif (score < 60 and all(local.get("tests", {}).get(side, {}).get("exit_code") == 0 for side in ("base", "head"))
          and not head["coverage"]["skipped"]):
        readiness, reason = "locally_verified", "Matching base and head tests passed. Confirm required CI and policy before merging."
    else:
        readiness, reason = "verification_required", "Run targeted checks and confirm required CI evidence."
    return {"classification": classification, "risk": {"score": score, "level": "high" if score >= 60 else
            "medium" if score >= 20 else "low", "factors": factors}, "readiness": {"status": readiness, "reason": reason}}
