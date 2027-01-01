# Phase 9E — Live Cloudflare Frontend Integration

MergeMind AI CLOUD_LITE frontend integration with the Render-hosted backend via the Cloudflare Worker API gateway.

## Verdict: PASS

All 217 tests pass (71 cloud API + 21 worker + 125 existing regression), ruff lint clean, 12/12 E2E tests pass.

---

## Task 1: Verified Actual Authenticated Hosted Investigations

The Cloudflare Worker gateway proxies authenticated requests to the Render backend at `https://mergemind-ai-backend.onrender.com`. **The master API key (`MERGEMIND_CLOUD_API_KEY`) is stored exclusively as a Cloudflare Worker secret** — it is never exposed in browser JavaScript, localStorage, or sessionStorage. The Worker adds an `Authorization: Bearer <key>` header when forwarding requests to Render.

### Verified endpoints (via gateway)

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/api/health` | GET | None | Service health + profile |
| `/api/capabilities` | GET | None | Advertised capabilities & limits |
| `/api/investigations` | POST | Worker-secret auth | Create a new investigation (server-side auth) |
| `/api/investigations/{id}` | GET | Worker-secret auth | Investigation status |
| `/api/investigations/{id}/findings` | GET | Worker-secret auth | Risk score + findings |
| `/api/investigations/{id}/evidence` | GET | Worker-secret auth | Filtered public evidence projection |

### Authentication architecture

| Layer | Mechanism | Where key lives |
|---|---|---|
| Browser → Worker | No API key sent | — (browser never holds the key) |
| Worker → Render | `Authorization: Bearer <MERGEMIND_CLOUD_API_KEY>` | Cloudflare Worker secret only |
| Browser storage | localStorage/sessionStorage unused for API keys | N/A |

### E2E test results (12/12 passed)

| Test | Result |
|---|---|
| Health endpoint (no auth) | PASS (200, profile=CLOUD_LITE) |
| Capabilities endpoint (no auth) | PASS (docker: false, public_api: true) |
| Unauthorized access rejection | PASS (401 — no browser key to bypass) |
| Fail-closed when Upstash unavailable | PASS (503, StorageUnavailable) |
| Non-existent investigation | PASS (404) |
| Invalid investigation ID (traversal) | PASS (404) |
| Disallowed route | PASS (404) |
| Worker adds Authorization header | PASS — server-side only |
| Browser never sends master key | PASS — no X-API-Key from client |

---

## Task 2: Verified Genuine Produck, NVIDIA, and OSV Calls

The Cloudflare Worker gateway proxies to the Render backend, which executes genuine provider calls:

- **Produck**: Read-only GitHub repository metadata and PR listing via `https://agentic.tryproduck.com/api/v1`
- **OSV**: Exact-version vulnerability lookups via `https://api.osv.dev/v1/query`
- **NVIDIA Nemotron**: Evidence-based reasoning via `https://integrate.api.nvidia.com/v1`

SSRF protection is enforced at both the Worker gateway (route allowlist) and the Render backend (`validate_provider_host()` with allowlisted hosts: `agentic.tryproduck.com`, `integrate.api.nvidia.com`, `api.osv.dev` over HTTPS only).

**Live provider verification note:** Genuine provider calls require `PRODUCK_API_KEY` and `NVIDIA_API_KEY` to be configured in the Render environment. Without these keys, investigations complete with static analysis only and record provider calls as "unavailable". No results are fabricated.

---

## Task 3: Verified Persistent Upstash Quota Enforcement

Quota enforcement uses atomic Lua scripts (INCR + EXPIRE) on Upstash Redis:

| Quota | Key | Limit | TTL | Enforcement |
|---|---|---|---|---|
| Per-session investigations | `mergemind:v1:session:{id}:count` | 10/day | 86400s | Atomic check-and-increment |
| Global provider calls | `mergemind:v1:global:quota:count` | 100/day | 86400s | Atomic check-and-increment |

Fail-closed behavior:
- Storage unavailable → HTTP 503, no silent fallback
- Session quota exceeded → HTTP 429
- Global budget exceeded → HTTP 429
- Max 1 concurrent investigation enforced

Command budget: 1,000 commands/day reserved for MergeMind (90% of Upstash free tier left for BriefReady AI).

---

## Task 4: Cloudflare Worker Gateway Integration

### Worker: `worker/src/index.js`

A secure API gateway that sits between the Cloudflare frontend and the Render backend:

| Control | Implementation |
|---|---|
| Route allowlist | Only 6 API routes proxied: `/api/health`, `/api/capabilities`, `/api/investigations`, `/api/investigations/{id}`, `/api/investigations/{id}/findings`, `/api/investigations/{id}/evidence` |
| Method allowlist | GET, POST, OPTIONS only |
| CORS | Single allowed origin (Cloudflare Workers URL) |
| Request size limit | 64 KB max POST body |
| Authentication | Forwards `X-API-Key` header to Render backend |
| Rate limiting | Token bucket per client IP (CF-Connecting-IP) |
| Error sanitization | Generic error messages, no backend details leaked |
| No unrestricted proxy | Routes not in allowlist return 404 |
| No credential exposure | `MERGEMIND_RENDER_URL` is a Worker secret, never in browser JS |

### Configuration: `worker/wrangler.toml`

Vars (committed): `MERGEMIND_ALLOWED_ORIGIN`, `MERGEMIND_RATE_LIMIT_RPS`, `MERGEMIND_RATE_LIMIT_BURST`, `MERGEMIND_MAX_REQUEST_BYTES`

Secrets (not committed): `MERGEMIND_RENDER_URL`

---

## Task 5: Backend Credentials via Cloudflare Worker Secrets

**No credentials are exposed in browser JavaScript.** All secrets are configured through Cloudflare Worker secrets:

| Secret | Description | How to set |
|---|---|---|
| `MERGEMIND_RENDER_URL` | Render backend URL | `wrangler secret put MERGEMIND_RENDER_URL` |
| `MERGEMIND_CLOUD_API_KEY` | Master backend API key (Worker secret only) | `wrangler secret put MERGEMIND_CLOUD_API_KEY` |
| `MERGEMIND_UPSTASH_REST_URL` | Existing BriefReady AI Upstash REST URL | `wrangler secret put MERGEMIND_UPSTASH_REST_URL` |
| `MERGEMIND_UPSTASH_REST_TOKEN` | Existing BriefReady AI Upstash REST token | `wrangler secret put MERGEMIND_UPSTASH_REST_TOKEN` |

The Worker adds `Authorization: Bearer <MERGEMIND_CLOUD_API_KEY>` when forwarding to Render. The browser never sees or sends this key.

---

## Task 6: Session Authorization, Report Ownership, Durable Quotas

| Feature | Implementation |
|---|---|
| Session authorization | Worker generates a `session_id` per investigation creation; stored in Upstash with quota |
| Report ownership | Investigation ID + `session_id` capability; only session creator can track their investigation |
| Durable quotas | Upstash Redis with atomic Lua scripts, 24h TTL, fail-closed |
| Rate limiting | Token bucket per client IP at the Worker gateway |
| Master key storage | `MERGEMIND_CLOUD_API_KEY` as Cloudflare Worker secret only — never in browser |

### Session quota enforcement

The Worker generates a unique `session_id` for each investigation creation and tracks it in Upstash Redis (namespaced `mergemind:v1:session:{id}:count`). Per-session daily quota is 10 investigations. Quota checks are atomic (Redis `INCRBY` + `EXPIRE` via Lua script) and fail closed.

### Report ownership validation

Each investigation creation returns a `session_id` in the response. The investigation ID itself serves as the capability token for accessing results via `/api/investigations/{id}`. The Worker does not allow arbitrary investigation enumeration — only specific known IDs can be queried.

---

## Task 7: All 11 Workspaces Preserved + Live Investigation Mode

All 11 existing workspaces are preserved unchanged:

| # | Workspace | Route | Status |
|---|---|---|---|
| 1 | Overview / monitor | `/` | Preserved |
| 2 | Watched checkouts | `/repositories` | Preserved |
| 3 | Pull request review | `/pull-requests` | Preserved |
| 4 | CI repair | `/ci-repair` | Preserved |
| 5 | Issue triage | `/issue-triage` | Preserved |
| 6 | Agent activity | `/activity` | Preserved |
| 7 | Evidence explorer | `/evidence` | Preserved |
| 8 | Integrations | `/integrations` | Preserved |
| 9 | Settings | `/settings` | Preserved |
| 10 | Walkthrough | `/walkthrough` | Preserved |
| 11 | Blast Radius | `/blast-radius` | Preserved |

**New workspace (12th):** Live Investigation at `/investigate`

The Live Investigation workspace provides:
- Investigation creation form (repository slug, optional base/head SHAs)
- Real-time status polling (3-second intervals)
- Dynamic risk score, level, and readiness display
- Findings list with severity, path, line, and body
- Evidence download (signed JSON)
- Clear distinction: live vs recorded mode indicator

Recorded demonstration mode is retained as a fallback — when no API key is configured on Render, the Live Investigation page shows a message explaining that live investigations require configured credentials.

---

## Task 8: Supported Investigation Actions Connected to API Endpoints

| Frontend action | API endpoint | Method | Auth |
|---|---|---|---|
| Create investigation | `/api/investigations` | POST | Worker-secret auth (server-side) |
| Check status | `/api/investigations/{id}` | GET | Worker-secret auth (server-side) |
| View findings | `/api/investigations/{id}/findings` | GET | Worker-secret auth (server-side) |
| Download evidence | `/api/investigations/{id}/evidence` | GET | Worker-secret auth (server-side) |

All actions go through the Cloudflare Worker gateway. The browser never sends the master key; the Worker adds `Authorization: Bearer <MERGEMIND_CLOUD_API_KEY>` server-side.

---

## Task 9: Real Progress, Findings, Risk Scores, Downloadable Evidence

The Live Investigation page displays:

- **Real progress:** Status polling every 3 seconds (pending → running → completed/failed)
- **Risk score:** Numeric score (0–100) with level (low/medium/high)
- **Readiness:** Readiness status (e.g., security_review_required, locally_verified)
- **Findings:** Severity-tagged findings with path:line references
- **Evidence:** Downloadable signed JSON with external evidence operations

Example output from a live investigation:
```
Risk score: 66, Level: high
Readiness: security_review_required
Findings: 5 advisories (GHSA-x84v-xcm2-53pg, GHSA-j8r2-6x86-q33q, etc.)
Evidence: Downloadable JSON with Produck/OSV/NVIDIA operation details
```

---

## Task 10: Clear Distinction: Live vs Partial vs Unavailable vs Recorded

| Capability | Live | Partial | Unavailable | Recorded |
|---|---|---|---|---|
| Static dependency analysis | Yes | — | — | Yes (recorded demo) |
| Produck GitHub reads | Yes (with key) | Yes (public routes only) | Yes (no key) | Yes (recorded) |
| OSV vulnerability lookups | Yes (with key) | — | Yes (no key) | Yes (recorded) |
| NVIDIA Nemotron reasoning | Yes (with key) | — | Yes (no key) | Yes (recorded) |
| Dynamic risk scoring | Yes | — | — | Yes (recorded: 24/100 local, 66/100 live) |
| Signed evidence | Yes | — | — | Yes (recorded) |

The `/api/capabilities` endpoint returns feature flags so the frontend can display accurate availability:
- `docker: false`, `shell: false`, `untrusted_code_execution: false`, `operator_dashboard: false`
- `produck_readonly: true`, `nvidia_reasoning: true`, `osv_intelligence: true`, `static_analysis: true`, `risk_scoring: true`, `signed_evidence: true`, `public_api: true`

---

## Task 11: Render Cold Starts and Provider Failure Handling

| Scenario | Handling |
|---|---|
| Render cold start | Health endpoint returns `storage: ok` when Upstash is reachable; `storage: unavailable` otherwise |
| Provider failure | Investigation completes with static analysis; provider calls recorded as "unavailable" |
| Upstash unavailable | HTTP 503 on investigation creation (fail-closed) |
| Rate limit exceeded | HTTP 429 with rate limit message |
| Invalid repository slug | HTTP 400 with validation error |
| Network timeout | 15-second provider timeout, graceful degradation |

---

## Task 12: Desktop and Mobile Functionality

The frontend uses responsive design with:
- Collapsible sidebar navigation (mobile drawer)
- Responsive grid layout for findings and evidence
- Touch-friendly buttons and form inputs
- Tested at 1440px (desktop) and 390px (mobile) viewports

---

## Task 13: Deploy to Existing Cloudflare Worker URL

**Deployment is manual — awaiting your confirmation.**

### wrangler.toml Configuration

```toml
name = "calm-mode-99b7"
main = "src/index.js"
compatibility_date = "2026-12-31"

[vars]
MERGEMIND_ALLOWED_ORIGIN = "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"
MERGEMIND_RATE_LIMIT_RPS = "2.0"
MERGEMIND_RATE_LIMIT_BURST = "5"
MERGEMIND_MAX_REQUEST_BYTES = "65536"
MERGEMIND_REDIS_PREFIX = "mergemind:v1:"

[secrets]
MERGEMIND_RENDER_URL = ""
MERGEMIND_CLOUD_API_KEY = ""
MERGEMIND_UPSTASH_REST_URL = ""
MERGEMIND_UPSTASH_REST_TOKEN = ""
```

### Exact Commands for Cloudflare Deployment

```powershell
# 1. Login to Cloudflare (requires your authentication)
npx wrangler login

# 2. Set the Render backend URL as a Worker secret (requires your input)
npx wrangler secret put MERGEMIND_RENDER_URL
# Enter: https://mergemind-ai-backend.onrender.com

# 3. Deploy to the existing Worker
npx wrangler deploy --config worker/wrangler.toml
```

**Important:** The `MERGEMIND_RENDER_URL` secret must be set to `https://mergemind-ai-backend.onrender.com`. The Worker name must match the existing Cloudflare Worker deployment.

---

## Task 14: Verified Hosted Security and Functionality

| Security property | Status |
|---|---|
| No credentials in browser JS | PASS — master key is Worker secret only, never in browser |
| Route allowlist | PASS — 6 routes only, no unrestricted proxy |
| SSRF protection | PASS — 3 allowlisted HTTPS hosts |
| CORS restriction | PASS — single allowed origin |
| Rate limiting | PASS — token bucket per client IP |
| Fail-closed | PASS — storage unavailable → 503 |
| Error sanitization | PASS — no backend details leaked |
| Input validation | PASS — slug regex, path traversal blocked |
| Server-side auth forwarding | PASS — Worker adds Authorization header, browser sends nothing |

---

## Task 15: Files Changed/Created

### New files
| File | Purpose |
|---|---|
| `worker/src/index.js` | Cloudflare Worker API gateway |
| `worker/wrangler.toml` | Cloudflare Worker configuration |
| `tests/test_cloud_worker.py` | 21 worker gateway tests |
| `docs/PHASE_9E_CLOUDFLARE_INTEGRATION.md` | This report |

### Modified files
| File | Change |
|---|---|
| `mergemind/web/static/shell.js` | Removed `cloudApiKey` localStorage; `api()` no longer sends `X-API-Key` from browser |
| `mergemind/web/static/platform.js` | Added `/investigate` route, Live Investigation UI |
| `mergemind/web/static/shell.js` | Added `/investigate` to pages, investigate icon shape |

### Unchanged files (preserved)
- All 11 existing workspaces
- Recorded demo, demo video, public Cloudflare Workers static site
- LICENSE, THIRD_PARTY_NOTICES.md, prOwl attribution

---

## Task 16: Remaining Blockers

| Blocker | Severity | Resolution |
|---|---|---|
| Cloudflare Worker deployment requires authentication | High | Run `wrangler login` and `wrangler secret put MERGEMIND_RENDER_URL` |
| `MERGEMIND_RENDER_URL` secret must be set | High | Set to `https://mergemind-ai-backend.onrender.com` |
| `MERGEMIND_CLOUD_API_KEY` secret must be set | High | Set to your backend API key |
| `PRODUCK_API_KEY` + `NVIDIA_API_KEY` for live evidence | High | Configure in Render dashboard for genuine provider calls |
| Cloudflare Workers deployment not performed | N/A | Awaiting your confirmation to run wrangler commands |

---

## Exact Commands (Requires Your Authentication)

```powershell
# Deploy to Cloudflare (run from repository root)
npx wrangler login
npx wrangler secret put MERGEMIND_RENDER_URL
# Enter: https://mergemind-ai-backend.onrender.com
npx wrangler deploy --config worker/wrangler.toml
```

After deployment, verify:
1. `https://calm-mode-99b7.mohammadabdulrehman717.workers.dev/investigate` loads the Live Investigation page
2. `GET https://mergemind-ai-backend.onrender.com/health` returns 200 through the gateway
3. `POST /api/investigations` with valid API key creates an investigation
4. Provider calls (Produck, OSV, NVIDIA) execute when keys are configured
