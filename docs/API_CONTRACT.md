# MergeMind Cloud Lite API contract

Contract version 1. The hosted browser uses relative, same-origin URLs. Requests contain no query parameters. Report IDs match `blast-[a-f0-9]{32}`. API replies are JSON with `Cache-Control: private, no-store` at the gateway. Static assets and recorded JSON also use the site's origin.

## Endpoint compatibility matrix

| Browser request | Worker auth and validation | Render endpoint | Successful response |
|---|---|---|---|
| `GET /api/health` | Public, no body | `GET /health` | `200` `{profile, status, storage}`. `status` is `ok` or `degraded`, `storage` is `ok` or `unavailable`. HTTP liveness can succeed while storage is degraded. |
| `GET /api/capabilities` | Public, no body | `GET /capabilities` | `200` `{profile, contract_version, live_investigation_ready, providers_configured, docker, shell, operator_dashboard, untrusted_code_execution, signed_evidence, session_owned_reports}`. `providers_configured` contains two booleans, `produck` and `model`. Configuration is distinct from execution results. |
| `GET /api/investigations` | Read-only session bootstrap. Existing valid cookies reuse their session. A successful response without a cookie creates one. | `GET /investigations` | `200` `{investigations: string[]}` with recent report IDs belonging to the session. |
| `POST /api/investigations` | Valid session cookie and exact same-origin `Origin` required. Send `Content-Type: application/json` and `{}`. Empty bodies are accepted for compatibility. The gateway caps the stream at 1,024 bytes and forwards literal `{}` only. | `POST /investigations` | `202` `{investigation_id, status: "accepted", message, session_quota_remaining, global_quota_remaining}`. Remaining counts are numbers. |
| `GET /api/investigations/{id}` | Valid owning session, no body | `GET /investigations/{id}` | `200` `{investigation_id, repo_slug, base, head, status, error, profile, duration_ms}`. `status` is `pending`, `running`, `completed` or `failed`. Poll this endpoint. |
| `GET /api/investigations/{id}/findings` | Valid owning session, completed report | `GET /investigations/{id}/findings` | `200` `{investigation_id, risk_score, risk_level, readiness, findings}`. Findings include `id`, `status`, `package`, `ecosystem`, `severity`, `fixed_versions`, `application_impact`, and base/head version and evidence references. Unavailable fields may be `null`. |
| `GET /api/investigations/{id}/evidence` | Valid owning session, completed report | `GET /investigations/{id}/evidence` | `200` `{investigation_id, mode, external_evidence, security, risk, readiness, model_reasoning, signed_export}`. Operations contain identifiers and execution statuses. Security includes version lookups and advisory findings. `signed_export` contains `scheme`, `sha256`, `signature`, and the exact signed `payload` string. |

The Worker requires a compatible Cloud Lite capability response before forwarding investigation routes. The capability flag covers the protocol and signing configuration. Health checks storage availability. A valid browser session requires a matching Worker/Render signing secret. An older Render release without contract version 1 cannot serve this candidate's Live Investigation page.

The browser polls only the investigation it opened. It reads findings and evidence after completion. Each request has a deadline. Connection checks use at most three attempts, polling has a 150-second window, and the browser never automatically resends an investigation creation request after an ambiguous timeout. Session history allows reopening accepted investigations.

## Error contract

The public API returns `{code: string, error: string}`. Worker error messages are selected locally. Provider errors, backend exception text, and response headers are excluded. The Render service may include a stable exception type on errors used by internal clients.

| HTTP | Codes and meaning |
|---|---|
| `400` | `invalid_request` for query parameters, invalid JSON, or arguments outside the controlled browser request |
| `401` | `session_required` or `session_expired`. The latter clears the rejected cookie. A Render signing mismatch is a gateway `503` and cannot be repaired by the browser. |
| `403` | `origin_not_allowed` |
| `404` | `not_found` for unknown API routes, missing reports, and reports belonging to another valid session |
| `405` | `method_not_allowed` with an `Allow` header for recognized Worker routes |
| `409` | `not_completed` for findings or evidence requested before successful completion |
| `413` | `payload_too_large` |
| `429` | `rate_limited`, `busy`, `session_quota`, or `global_quota`. Temporary throttling can include `Retry-After`. Quota exhaustion requires the quota window to reset. |
| `503` | `unavailable` for unavailable, incompatible or malformed backend responses or mismatched signing keys. `storage_unavailable` for inaccessible investigation state or quota storage. |
| `504` | `timeout` when the Worker reaches its 25-second Render deadline. |

## Session, quotas and persistence

- The Worker signs a `__Host-mergemind_session` cookie with Secure, HttpOnly, SameSite Strict and a 24-hour maximum age. It derives a separate short request representation from the validated session and issues the HMAC bearer expected by `cloud_security.require_auth`. Cookie and evidence HMACs use distinct message domains. Browser cookies and incoming `Authorization` headers are never forwarded to Render. The Worker accepts only the configured Render origin, refuses redirects, and sends an explicit path and header allowlist.
- Render checks report ownership before sending any stored report. It atomically evaluates the per-session quota and global quota while creating the report record in Upstash. Failed quota checks do not increment either counter. Report completion persists the public projection and exact signature. The owner index is bounded to 20 entries and storage defaults to a 24-hour TTL. Pending reports older than ten minutes are marked interrupted on read. The backend also caps concurrent work per process and the gateway throttles by connecting IP per Worker isolate. The durable global quota is the shared cap across sessions and isolates.
- Evidence includes no credentials or upstream raw responses. Live HMAC exports can be authenticated by a trusted verifier with the existing server key. The SHA-256 digest alone is a corruption check. The public recorded bundle has its own detached Ed25519 signature and public verifier material.
- Render keeps the four existing Worker secret bindings. The Worker uses the Render URL and signing key. Render uses the independently configured Upstash REST URL and token for persistence. The Worker never contacts Upstash directly. Writes use the documented Upstash JSON-array REST command format. See the [Upstash REST API](https://upstash.com/docs/redis/features/restapi).

## Recorded and private requests

| Shared frontend operation | Hosted behavior | Private operator behavior |
|---|---|---|
| `GET /api/state` | `GET /data/state.json` | Workspace, activity and repository state |
| `GET /api/run?id=…` | `GET /data/runs/<id>.json` | Run details |
| `GET /api/produck/status` | `GET /data/integrations.json` | Current local provider status |
| `GET /api/blast-radius/options` | `GET /data/investigations.json` | Local analysis selections and history |
| `GET /api/blast-radius/export?id=…` | `GET /data/investigations/<id>.json` for display. Signed downloads use `/evidence.json`, `/evidence.json.sig`, and `/allowed-signers.txt`. | Local report and export |
| `GET /api/run/trace?id=…` | Private control disabled. Recorded detail and evidence are loaded from assets. | Trace download |
| `POST /api/approve`, `/api/issue`, `/api/kill`, `/api/resume`, `/api/blast-radius` | Private controls disabled. Direct gateway requests receive JSON `404`. | Publication approval, issue creation, Stop, Resume, and local analysis |

The legacy Walkthrough shares recorded state and details. Static navigation, fonts, styling, scripts, and recorded evidence links require no backend. The legacy private monitor is excluded from the public bundle. No browser route sends requests to Render, Produck, OSV, GitHub APIs, NVIDIA, or a local operator service directly.
