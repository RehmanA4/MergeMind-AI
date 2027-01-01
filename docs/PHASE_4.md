# Blast Radius Intelligence and GitHub authentication

## Hosted GitHub verification

The effective `PRODUCK_API_KEY` matched the local `.env` value. The Produck catalog returned 401 without a Bearer and 200 with it. Public repository metadata and PR listing for `octocat/Hello-World` each returned router and upstream 200. [Produck quickstart](https://agentic.tryproduck.com/quickstart)

| GitHub read | Live route schema | Live request |
| --- | --- | --- |
| PR files | `managed`, `connect_required` | Router 401 |
| Commit details | `managed`, `connect_required` | Router 401 |
| Actions runs | `managed`, `connect_required` | Router 401 |

All three errors were `{"error":"unauthenticated_access","message":"access denied, not authenticated"}`. No upstream GitHub response was returned. The route schemas declared ordinary GitHub path and query parameters. Produck rejected `connection_id` and `credential_ref` as unrecognized top-level body keys when tested on the public read. The documented Bearer header and `route_id`, `path_params` and optional `query` request contract worked on the public paths. The client surfaces the fixed router error code without including the broker's arbitrary message.

The same five outcomes reproduced through MergeMind's allowlisted client. Its five-record live trace passed strict signature verification.

The catalog confirms the key is valid but does not reveal its owning account or workspace. The dashboard connection's binding to this API key and installation access to the chosen repository are unverified. Use the existing connection in the hosted dashboard:

1. Open the hosted dashboard and select the account or workspace where GitHub appears connected. Compare it with the account or workspace that issued the key already in `.env`. Use the key's label or masked identifier if the dashboard shows one. Never paste the key into a message.
2. Inspect the existing GitHub connection and confirm its authorized repositories include the repository for the live test. Confirm it has read access to Contents, Pull requests and Actions. If the dashboard flags an expired connection, follow its reconnect flow for that existing connection.
3. If both account and repository access match and the failure persists, ask Produck support to check the managed GitHub credential binding for the hosted API key. Supply the route and sanitized error above. Cloudflare IDs from this test were `a7299fdc9bc5a5c2-MAA` (PR files), `a7299fe51f57fcc5-MAA` (commit) and `a7299ff21b2d7f3e-MAA` (Actions).
4. Rerun the allowlisted reads for a known PR, its full commit SHA and the Actions runs for the same SHA. Require router success and upstream success for each.

[Hosted Produck dashboard](https://agentic.tryproduck.com/dashboard) · [GitHub REST authentication](https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api)

## Local analysis

```powershell
python -m mergemind blast-radius --repo sandbox/shop-api --base <base-sha> --head <head-sha>
```

MergeMind's new local analyzer reads pinned Git objects without executing checkout code. It computes reverse Python import reachability for base and head independently, including deleted modules in the base graph. The report includes changed paths, dependency distances, import-line evidence, scan coverage and candidate pytest paths. It shares the existing Stop epoch. Dynamic imports, other languages and package layouts outside root/`src` are outside its coverage.

Use `--review-run <run-id>` to attach a completed, strictly signature-verified local PR review from the same repository and exact two commits. Use the same runtime home and trace key as the watcher. This reuses the inherited signed audit trail. A local smoke test on the demo PR reported `shop/orders.py` as changed, `tests/test_orders.py` as a direct importer and a matching signed review. Both recorded test runs exited 1, so the stored evidence does not establish a passing baseline or head.

External evidence is explicitly `not_requested` by this command. When managed access is verified, the next integration is to pass pinned PR context to the Produck allowlist and attach signed evidence references matched by repository and head SHA. Record blocked or truncated reads as missing evidence.

The focused Produck and blast-radius suites passed 38 tests. The adjacent guardrail, monitor and subtest suites passed 91 tests in the restricted shell. Three monitor cases hit Git workspace errors there and all three passed on rerun in a normal Windows shell.
