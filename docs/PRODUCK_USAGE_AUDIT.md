# Produck integration and usage audit

## Controlled application run

The existing `POST /api/blast-radius` dashboard handler ran against two local Git snapshots of [GitHub PR #12062](https://github.com/octocat/Hello-World/pull/12062). The daily workspace on port 8765 was not listening, so the audit started the same dashboard server in an isolated local runtime with a temporary public Git fixture. Nothing was published or written to GitHub. The app returned HTTP 200 in 7.328 seconds. Its signed export matched its response, and its trace passed strict verification. Investigation ID `blast-4093772376804cae8809b09f705766c9`.

The process started with no inherited `PRODUCK_API_KEY`. MergeMind's normal startup loader populated it from `.env`, and every outgoing Bearer header matched that value in memory. The audit recorded the comparison result and response metadata only. It observed the real HTTPS transport without changing requests, responses, or certificate validation. No MCP or replay transport was used. [Hosted REST quickstart](https://agentic.tryproduck.com/quickstart)

| Method and endpoint on `agentic.tryproduck.com` | Operation | Router / upstream HTTP | Sanitized edge ID (`CF-Ray`) |
| --- | --- | --- | --- |
| `POST /api/v1/search` | Discover `repos/get` | 200 / — | `a72b0fed3d51a90b-MAA` |
| `GET /api/v1/routes/{routeId}` | Inspect `github:get:/repos/{owner}/{repo}` | 200 / — | `a72b0ff37d627ea4-MAA` |
| `POST /api/v1/call` | Read repository metadata | 200 / 200 | `a72b0ffd98e09073-MAA` |
| `POST /api/v1/search` | Discover `pulls/list` | 200 / — | `a72b10048cad7f9b-MAA` |
| `GET /api/v1/routes/{routeId}` | Inspect `github:get:/repos/{owner}/{repo}/pulls` | 200 / — | `a72b10080fb47eb5-MAA` |
| `POST /api/v1/call` | List public PRs | 200 / 200 | `a72b10103c49ef77-MAA` |

Neither provider response was truncated. No GitHub request ID was returned in the router's exposed upstream headers.

## What live evidence changed

- The repository response was validated against the requested slug. The investigator matched the returned PR's repository and both exact commit SHAs, then wrote `matching_pull_numbers: [12062]` to the signed export. A local-only comparison had no external evidence. The dashboard shows operation results but currently leaves the matched PR number in the exported report.
- The provider data changed PR correlation only. The local-only comparison produced the same risk score of 24/100 and `verification_required` readiness. This fixture also exposed a local classification bug. Extensionless `README` was counted as source or configuration. The live report remained partial because managed PR, commit, Actions, and cross-platform evidence was unavailable.
- The automatic post-review hook passes no public GitHub target and runs locally or in replay. Live provider discovery and execution currently occur in an operator-initiated investigation or explicit CLI run. No provider content is passed to the model or used in risk scoring, test recommendations, or merge readiness. A failed live provider read is recorded as unavailable. The live path does not substitute a replay or mock payload.

## Additional provider

The audit separately verified OSV as a public hosted capability. Route inspection returned Produck HTTP 200 (`a72b10962cf67ef5-MAA`). A single `POST /api/v1/call` for `osv:post:/v1/query` returned Produck and OSV HTTP 200 (`a72b109c79a7b2a0-MAA`). The package-version lookup for PyPI `six==1.16.0` returned zero advisory entries. This verifies the route, and the lookup did not participate in the MergeMind investigation. OSV is relevant to defensive dependency-change analysis. The existing GET-only application allowlist does not include OSV's lookup. [OSV API](https://google.github.io/osv.dev/api/)

Previous Sentry organization and Vercel deployment reads returned 401. GitLab merge request routes were discoverable and required a connection. No managed operations were retried during this audit. [Integration inventory](AVAILABLE_INTEGRATIONS.md)

## Credits

Produck's pricing lists 500 credits on the Free plan. Its general Terms describe charging for completed units of work according to usage metrics shown in-product. The public pages inspected do not explain how hosted REST discovery, route inspection, execution, cache hits, or failed requests map to the dashboard's two counters. The hosted usage page redirected the signed-out session. There is no authenticated before-and-after usage record for this audit, so the reported **29 API requests and 499 credits remaining** cannot be reconciled from the available evidence. [Pricing](https://agentic.tryproduck.com/pricing) · [Terms, section 4](https://tryproduck.com/terms)

The audit issued six hosted requests for the investigation and two for the separate OSV check. No application code or credential configuration was changed.
