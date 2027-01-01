"""Local capability policy. Discovery alone never grants execution rights."""
from dataclasses import dataclass
import re
from types import MappingProxyType


class ProduckError(Exception):
    """Safe to show to the operator. Never holds remote messages or request data."""

    def __init__(self, code: str, *, status: int | None = None, upstream_status: int | None = None,
                 retry_after: float | None = None, router_error: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.upstream_status = upstream_status
        self.retry_after = retry_after
        self.router_error = router_error

    def as_dict(self) -> dict:
        return {k: v for k, v in {
            "code": self.code, "status": self.status, "upstream_status": self.upstream_status,
            "retry_after": self.retry_after, "router_error": self.router_error,
        }.items() if v is not None}


@dataclass(frozen=True)
class Operation:
    provider: str
    search: str
    path: str
    query: tuple[str, ...] = ()

    @property
    def route_id(self) -> str:
        return f"{self.provider}:get:{self.path}"

    @property
    def path_names(self) -> set[str]:
        return set(re.findall(r"\{(\w+)\}", self.path))


_REPO = "/repos/{owner}/{repo}"
_PULL = _REPO + "/pulls/{pull_number}"
_PAGE = ("per_page", "page")
ALLOWLIST = MappingProxyType({
    "github.repository": Operation("github", "repos/get", _REPO),
    "github.pulls": Operation("github", "pulls/list", _REPO + "/pulls", (*_PAGE, "state")),
    "github.pull": Operation("github", "pulls/get", _PULL),
    "github.pull_files": Operation("github", "pulls/list-files", _PULL + "/files", _PAGE),
    "github.pull_commits": Operation("github", "pulls/list-commits", _PULL + "/commits", _PAGE),
    "github.commit": Operation("github", "repos/get-commit", _REPO + "/commits/{ref}"),
    "github.compare": Operation("github", "repos/compare-commits", _REPO + "/compare/{basehead}", _PAGE),
    "github.actions_runs": Operation("github", "actions/list-workflow-runs-for-repo", _REPO + "/actions/runs",
                                     (*_PAGE, "status")),
    "github.actions_jobs": Operation("github", "actions/list-jobs-for-workflow-run",
                                     _REPO + "/actions/runs/{run_id}/jobs", _PAGE),
    "github.issues": Operation("github", "issues/list-for-repo", _REPO + "/issues", (*_PAGE, "state")),
    "sentry.organizations": Operation("sentry", "list organizations", "/organizations/"),
    "sentry.issues": Operation("sentry", "list an organization issues",
                               "/organizations/{organization_id_or_slug}/issues/", ("statsPeriod",)),
    "vercel.deployments": Operation("vercel", "list deployments", "/v7/deployments",
                                    ("limit", "projectId", "teamId")),
    "vercel.deployment": Operation("vercel", "get a deployment by id", "/v13/deployments/{idOrUrl}",
                                   ("teamId", "withGitRepoInfo")),
})
STATUS_OPERATIONS = ("github.pull_files", "sentry.issues", "vercel.deployments")

_IDENTIFIER = r"[A-Za-z0-9_.-]{1,100}"
_SHA = r"[a-fA-F0-9]{7,40}"
_STRINGS = {
    "owner": r"[A-Za-z0-9-]{1,100}",
    "repo": _IDENTIFIER,
    "ref": _SHA,
    "basehead": _SHA + r"\.\.\." + _SHA,
    "organization_id_or_slug": r"[A-Za-z0-9_-]{1,100}",
    "idOrUrl": r"dpl_[A-Za-z0-9]{1,100}",
    "projectId": _IDENTIFIER,
    "teamId": r"team_[A-Za-z0-9]{1,100}",
    "state": r"open|closed|all",
    "status": r"completed|action_required|cancelled|failure|neutral|skipped|stale|success|timed_out|in_progress|queued|requested|waiting|pending",
    "statsPeriod": r"[1-9][0-9]?[hd]",
    "withGitRepoInfo": r"true|false",
}
_INT_MAX = {"page": 1000, "per_page": 100, "limit": 100, "pull_number": 2**53 - 1, "run_id": 2**53 - 1}


def operation(name: str) -> Operation:
    if not isinstance(name, str) or name not in ALLOWLIST:
        raise ProduckError("operation_denied")
    return ALLOWLIST[name]


def check_arguments(op: Operation, path: dict, query: dict) -> None:
    if not isinstance(path, dict) or not isinstance(query, dict) or set(path) != op.path_names:
        raise ProduckError("invalid_arguments")
    if set(query) - set(op.query):
        raise ProduckError("invalid_arguments")
    for name, value in {**path, **query}.items():
        if name in _INT_MAX:
            allowed = type(value) is int and 1 <= value <= _INT_MAX[name]
        else:
            allowed = isinstance(value, str) and value not in {".", ".."} and bool(re.fullmatch(_STRINGS[name], value))
        if not allowed:
            raise ProduckError("invalid_arguments")


def read_parameters(op: Operation, metadata: dict) -> dict:
    """Read the subset of server schema that the local allowlist supports."""
    if (metadata.get("routeId"), metadata.get("providerId"), metadata.get("method"), metadata.get("path")) != (
        op.route_id, op.provider, "GET", op.path,
    ) or metadata.get("deprecated") is True:
        raise ProduckError("schema_mismatch")
    schema = metadata.get("schema")
    if not isinstance(schema, dict) or not isinstance(schema.get("parameters"), list) or schema.get("requestBody"):
        raise ProduckError("schema_mismatch")
    result: dict[str, dict] = {"path": {}, "query": {}}
    for item in schema["parameters"]:
        if not isinstance(item, dict):
            raise ProduckError("schema_mismatch")
        name, location, spec = item.get("name"), item.get("in"), item.get("schema")
        required = item.get("required") is True
        allowed = (location == "path" and isinstance(name, str) and name in op.path_names
                   or location == "query" and name in op.query)
        if not allowed:
            if required or location == "path":
                raise ProduckError("schema_mismatch")
            continue
        expected = ("integer", "number") if name in _INT_MAX else ("string",)
        if not isinstance(spec, dict) or spec.get("type") not in expected or name in result[location]:
            raise ProduckError("schema_mismatch")
        if location == "path" and not required:
            raise ProduckError("schema_mismatch")
        result[location][name] = {"required": required, "type": spec["type"]}
        for key in ("enum", "minimum", "maximum", "minLength", "maxLength"):
            if key in spec:
                value = spec[key]
                if key == "enum":
                    if not isinstance(value, list) or any(type(v) not in (int, float, str) for v in value):
                        raise ProduckError("schema_mismatch")
                elif type(value) not in (int, float):
                    raise ProduckError("schema_mismatch")
                result[location][name][key] = value
    if set(result["path"]) != op.path_names:
        raise ProduckError("schema_mismatch")
    return result


def validate_values(params: dict, path: dict, query: dict) -> None:
    for location, values in (("path", path), ("query", query)):
        specs = params[location]
        if set(values) - set(specs) or any(spec["required"] and name not in values for name, spec in specs.items()):
            raise ProduckError("schema_validation")
        for name, value in values.items():
            spec = specs[name]
            if "enum" in spec and value not in spec["enum"]:
                raise ProduckError("schema_validation")
            lower, upper = ("minLength", "maxLength") if isinstance(value, str) else ("minimum", "maximum")
            magnitude = len(value) if isinstance(value, str) else value
            if (lower in spec and magnitude < spec[lower]) or (upper in spec and magnitude > spec[upper]):
                raise ProduckError("schema_validation")
