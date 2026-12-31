# Produck hosted API validation

The key in the local `.env` authenticated successfully on 2026-12-30. The hosted REST router returned 55 indexed providers and completed a public GitHub repository read. Public PR and issue list calls also succeeded. Managed GitHub reads require a separate provider connection.

## Documented REST contract

The official API Router Quickstart returned HTTP 200 in a network-enabled shell. Its hosted REST base is `https://agentic.tryproduck.com/api/v1`, with the Produck key in an Authorization Bearer header. It documents service inventory, provider and route search, route detail, invocation, and optional code-based search/execution. Search with a `provider` returns route candidates. Search without it ranks providers. `/call` invokes the selected route ID with structured arguments. Provider credentials are separate from the router key. Phase 0 used direct REST. [Official Produck quickstart](https://agentic.tryproduck.com/quickstart)

| Endpoint | Why it matters | Tested |
| --- | --- | --- |
| `GET /services` | Indexed providers, route totals and auth policy counts | Yes |
| `POST /search` | Provider ranking or provider-scoped route discovery | Yes |
| `GET /routes/:routeId` | Route schema, auth policy/status and learned quirks | Yes |
| `POST /call` | Execute an indexed route | Yes, exclusively GitHub GET routes |
| `POST /search/code`, `POST /execute` | JavaScript discovery and execution interfaces | Documented only |

Paths in this table are relative to `/api/v1`. URL-encode the full route ID for route-detail requests. The probe read only `PRODUCK_API_KEY` from `.env`, kept the key in process memory and made HTTPS requests to the official host. Test output records response summaries. No separate provider token was passed.

## Live test log

| Test | Outer HTTP | Observed result |
| --- | ---: | --- |
| `GET /api/v1/services` without key | 401 | `unauthorized` control |
| `GET /api/v1/services` with key | 200 | `services` array with 55 entries. GitHub reported 1,269 routes, 9 public and 1,260 managed. |
| `POST /api/v1/search`, `provider=github` | 200 | All 17 searches returned candidates in the requested families. The `repos/get` search returned one exact GET candidate. |
| `GET /api/v1/routes/:routeId` | 200 | All 17 selected GitHub route details returned schema metadata. Three were `public` and fourteen were `managed` / `connect_required`. |
| `POST /api/v1/search`, provider ranking | 200 | The response field is `providers`, distinct from route-mode `candidates`. Nine targeted searches ranked the named providers first. Six additional provider-scoped searches explored representative operations. |
| `POST /api/v1/call`, get public repo | 200 | Upstream status 200. `body.full_name=octocat/Hello-World`, `body.private=false`, `body.default_branch=master`. |
| `POST /api/v1/call`, list prOwl PRs and issues | 200 each | Upstream status 200 for each. Both returned an empty body array with `body_truncated=false`. This checks the request path only. |
| `POST /api/v1/call`, PR files, Actions runs, Dependabot alerts | 401 each | With the working Produck key, each returned `unauthenticated_access` and no upstream status. Route details required a GitHub connection. |
| Extra probes with a top-level `query_params` field | 400 each | Five requests returned `invalid_call_request`. The retry used the quickstart envelope without the extra field and produced the public and managed outcomes above. Query encoding and pagination remain to be verified. |

Initial shell requests could not resolve either the docs or GitHub hostname, and the web search tool could not open the quickstart. A network-enabled shell retrieved the official docs, cloned GitHub and completed the REST tests. The provider discovery parser initially looked for `candidates` on a provider-mode response. The targeted follow-up read the correct `providers` field. The first OSV probe filtered GET routes, which excluded its read-only advisory lookup because that operation uses POST. A second metadata lookup identified it.

## Reproduce the successful public read

Send the following bodies to the authenticated hosted API, loading the Bearer key from local secret storage. Use the route ID returned by search. The body below shows the ID observed in this run.

```json
{"query":"repos/get","provider":"github"}
```

```json
{"route_id":"github:get:/repos/{owner}/{repo}","path_params":{"owner":"octocat","repo":"Hello-World"}}
```

The successful call returned `route_id`, `status`, `headers`, `body`, `body_truncated`, `validation_warnings` and `latency_ms`. Validate the outer HTTP result and the provider status before relying on the body. Filter headers and provider error bodies before logging.

## Unverified and next steps

Connect GitHub through Produck using a read-only demo identity that can see the target repository. Then verify PR files, commit comparison, Actions runs and jobs. Validate log redirects and archive handling separately, along with pagination, diff coverage and truncation. Test repository security alerts only on an authorized repository with the feature enabled and matching permissions. Connect the selected secondary provider against a demo project and confirm a shared correlation key. [Route and credentials inventory](AVAILABLE_INTEGRATIONS.md)


