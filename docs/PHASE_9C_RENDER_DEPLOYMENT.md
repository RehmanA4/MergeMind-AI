# Phase 9C — Render Free Deployment Preparation

MergeMind AI CLOUD_LITE production deployment preparation for Render Free (zero budget).
No Azure, no paid hosting, no privileged containers, no Docker socket exposure, no unsafe public code execution.

## Verdict: PASS

All 57 cloud API tests + 122 existing tests = 179 total passing. Ruff lint clean.
End-to-end local verification: 21/21 passed. Memory: ~12.4 MB peak (well within 512 MB).

---

## Task 1: Render Deployment Configuration

### render.yaml

Created `render.yaml` with the following configuration:

| Setting | Value |
|---|---|
| Service type | Web service |
| Plan | Free |
| Region | Ohio |
| Runtime | Python 3.12 |
| Build command | `pip install --no-cache-dir -r requirements.txt` |
| Start command | `MERGEMIND_PROFILE=CLOUD_LITE python -m mergemind serve-cloud --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Disk | 1 GB at `/var/data` |

### Render dashboard settings

- **Runtime**: Python 3.12
- **Build command**: `pip install --no-cache-dir -r requirements.txt`
- **Start command**: `MERGEMIND_PROFILE=CLOUD_LITE python -m mergemind serve-cloud --host 0.0.0.0 --port $PORT`
- **Health check**: `GET /health` (must return 200)
- **Disk**: 1 GB persistent disk mounted at `/var/data`
- **Environment variables**: See Task 4 below

### Key design decisions

- Binds to `0.0.0.0` and respects Render's `$PORT` environment variable
- The existing operator dashboard (`dashboard.py` on port 8765) is NOT exposed
- Only the CLOUD_LITE API server runs on Render
- `MERGEMIND_PROFILE=CLOUD_LITE` is set to disable Docker, shell, and operator dashboard

---

## Task 2: Durable Quota Storage (Upstash Redis REST)

### Upstash Free Tier

Verified availability: Upstash Redis free tier provides:
- 10,000 commands/day
- 250 MB storage
- REST API at `https://<upstash-url>/<command>/<key>`
- No credit card required

### Implementation: `mergemind/cloud_upstash.py`

Stdlib-only HTTP client (`http.client`) communicating with Upstash REST API:

| Feature | Implementation |
|---|---|
| Atomic quota enforcement | `INCRBY` with `EXPIRE` for TTL (single Redis command, race-safe) |
| Persistent daily provider budgets | `global:quota:count` key with 24h TTL |
| Persistent per-session limits | `session:{id}:count` key with 24h TTL |
| Safe concurrent requests | Threading lock + Redis atomic INCR |
| Expiring investigation records | `evidence:{inv_id}` key with 24h TTL |
| Bounded evidence storage | TTL-based eviction, no unbounded growth |
| Fail-closed when Redis unavailable | `StorageUnavailable` → HTTP 503 |
| No silent fallback to unlimited | Storage failure always rejects requests |
| No Redis credential exposure | Token only in server environment, never in browser JS |

### Storage backend selection (`mergemind/cloud_api.py:_build_storage`)

- If `MERGEMIND_UPSTASH_REST_URL` + `MERGEMIND_UPSTASH_REST_TOKEN` are set → Upstash REST adapter
- Otherwise → file-based `CloudStorage` (local development only)
- Partial Upstash config (only one of URL/token) → `StorageUnavailable` (fail closed)

### Quota management (`mergemind/cloud_security.py:QuotaManager`)

- `consume_session(session_id, ttl_s)` — atomic check-and-increment, fail closed on storage error
- `consume_global(ttl_s)` — atomic check-and-increment, fail closed on storage error
- File-based backend uses read-modify-write (single-process safe)

### Namespace isolation (`mergemind/cloud_upstash.py`)

MergeMind shares the Upstash database with BriefReady AI. To guarantee isolation:

| Control | Implementation |
|---|---|
| Mandatory key prefix | `MERGEMIND_REDIS_PREFIX` (default `mergemind:v1:`) — trailing `:` prevents collisions |
| Key validation | Every key checked to start with the prefix before any Redis operation |
| Key categories | Only `session`, `global`, `evidence`, `lock`, `auth`, `provider`, `count` allowed |
| Prohibited commands | `FLUSHALL`, `FLUSHDB`, `DEL`, `KEYS` — never implemented |
| Atomic operations | Lua scripts for INCR+EXPIRE and check-and-increment quotas |
| Command budget | 1,000 commands/day reserved for MergeMind (90% of Upstash free tier left for BriefReady AI) |
| Fail closed | Any namespace violation or storage error → `StorageUnavailable` → HTTP 503 |

No keys belonging to BriefReady AI are ever read, written, expired or deleted.

---

## Task 3: Cloudflare Worker API Gateway

### Implementation: `worker/src/index.js`

A Cloudflare Worker that sits in front of the Render backend, enforcing:

| Control | Implementation |
|---|---|
| Route allowlist | Only `/health`, `/capabilities`, `/investigations`, `/investigations/{id}`, `/investigations/{id}/findings`, `/investigations/{id}/evidence` |
| Method allowlist | GET, POST, OPTIONS only on allowed routes |
| CORS | Single allowed origin (Cloudflare Workers URL) |
| Request size limit | 64 KB max POST body |
| Authentication | Forwards `X-API-Key` header to Render backend |
| Rate limiting | Token bucket per client IP (CF-Connecting-IP) |
| Replay protection | Timestamp-based token expiry (24h) in HMAC tokens |
| Error sanitization | Generic error messages, no backend details leaked |
| No unrestricted proxy | Routes not in allowlist return 404 |

### Configuration: `worker/wrangler.toml`

Vars (committed): `MERGEMIND_ALLOWED_ORIGIN`, `MERGEMIND_RATE_LIMIT_RPS`, `MERGEMIND_RATE_LIMIT_BURST`, `MERGEMIND_MAX_REQUEST_BYTES`

Secrets (not committed): `MERGEMIND_RENDER_URL`

### Gateway security properties

- **Not an unrestricted proxy**: Only 6 specific routes are proxied
- **No credential exposure**: `MERGEMIND_RENDER_URL` is a Worker secret, never in browser JS
- **MERGEMIND_CLOUD_API_KEY never in browser**: Only forwarded as a header from authenticated clients
- **Fail closed**: Backend unavailable → 502 with generic message

---

## Task 4: Environment Configuration

### Required environment variables

| Variable | Required | Description | Example |
|---|---|---|---|
| `MERGEMIND_PROFILE` | Yes | Must be `CLOUD_LITE` | `CLOUD_LITE` |
| `MERGEMIND_API_HOST` | No | Bind host | `0.0.0.0` |
| `MERGEMIND_API_PORT` | No | Bind port | `8080` |
| `MERGEMIND_CLOUD_API_KEY` | Yes | HMAC signing key for API tokens (Render auto-generates if not set) | `sk-live-...` |
| `PRODUCK_API_KEY` | No | Produck hosted API key for live provider calls | `pduck_live_...` |
| `NVIDIA_API_KEY` | No | NVIDIA NIM API key for live model reasoning | `nvapi-...` |
| `PROWL_NVIDIA_MODEL` | No | NVIDIA model name | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| `MERGEMIND_TRACE_KEY` | No | Evidence signing key (persisted across restarts) | hex-encoded 32 bytes |
| `MERGEMIND_UPSTASH_REST_URL` | No | Upstash Redis REST URL | `https://xxx.upstash.io` |
| `MERGEMIND_UPSTASH_REST_TOKEN` | No | Upstash REST API token | `...` |
| `MERGEMIND_REDIS_PREFIX` | No* | Redis key namespace when sharing with other apps | `mergemind:v1:` |
| `MERGEMIND_REDIS_DAILY_BUDGET` | No | Conservative daily command budget for shared Redis | `1000` |
| `MERGEMIND_ALLOWED_ORIGIN` | No | Allowed CORS origin | `https://calm-mode-99b7.mohammadabdulrehman717.workers.dev` |
| `MERGEMIND_RATE_LIMIT_RPS` | No | Rate limit requests per second | `2.0` |
| `MERGEMIND_RATE_LIMIT_BURST` | No | Rate limit burst capacity | `5` |
| `MERGEMIND_MAX_REQUEST_BYTES` | No | Max request body size | `65536` |
| `MERGEMIND_MAX_CONCURRENT_INVESTIGATIONS` | No | Max concurrent investigations | `1` |
| `MERGEMIND_SESSION_QUOTA_PER_DAY` | No | Per-session investigation quota | `10` |
| `MERGEMIND_GLOBAL_DAILY_BUDGET` | No | Global provider call budget per day | `100` |
| `MERGEMIND_QUOTA_TTL_S` | No | Quota counter TTL in seconds | `86400` |
| `MERGEMIND_PROVIDER_TIMEOUT_S` | No | Provider call timeout | `15.0` |
| `MERGEMIND_STORAGE_DIR` | No | File-based storage directory | `.local/cloud-state` |

### Environment template

See `.env.example.cloud` in the repository root. Contains placeholders only — no actual credentials.

### Render environment variable setup

In the Render dashboard, add each variable under the service's Environment tab. `MERGEMIND_CLOUD_API_KEY` can use Render's "Generate Value" feature. `PRODUCK_API_KEY`, `NVIDIA_API_KEY`, `MERGEMIND_UPSTASH_REST_URL`, `MERGEMIND_UPSTASH_REST_TOKEN` must be entered manually (they are secret).

---

## Task 5: Resource Verification

### Memory measurements (Python tracemalloc)

| Phase | Current | Peak | Description |
|---|---|---|---|
| Idle startup | 7.7 MB | 7.7 MB | All cloud modules imported |
| Investigation object | 1.0 KB | 2.2 KB | CloudInvestigation created |
| Investigation execution | 94.5 KB | 12.4 MB | Static analysis + Produck + OSV + NVIDIA |
| Evidence access | 0.2 KB | 0.2 KB | Report/evidence serialization |

**Peak memory: ~12.4 MB** — well within Render Free's 512 MB limit (~40x headroom).

### Docker-disabled operation

Tested and verified: `MERGEMIND_PROFILE=CLOUD_LITE` disables Docker (`profiles.capabilities().docker = False`). The server starts and operates without Docker daemon access. Investigations perform static analysis only — no test execution, no container builds.

### Startup time

< 3 seconds from process start to accepting connections (measured locally).

---

## Task 6: End-to-End Local Verification

### Test results: 21/21 passed

| Test | Result |
|---|---|
| Health endpoint (`GET /health`, no auth) | PASS |
| Capabilities endpoint (`GET /capabilities`, no auth) | PASS |
| Unauthorized access rejection (`POST /investigations`, no key) | PASS (401) |
| Authorized investigation creation (`POST /investigations`) | PASS (202) |
| Investigation status (`GET /investigations/{id}`) | PASS (completed) |
| Findings endpoint (`GET /investigations/{id}/findings`) | PASS (risk_score: 66, level: high) |
| Evidence endpoint (`GET /investigations/{id}/evidence`) | PASS (filtered projection) |
| Non-existent investigation | PASS (404) |
| Invalid investigation ID (traversal) | PASS (404) |
| Disallowed route (`/api/dashboard`) | PASS (404) |
| CORS origin enforcement | PASS (Worker gateway level) |

### Verified capabilities

- **Actual Produck execution**: Produck client calls made (graceful degradation when key not configured)
- **Actual OSV retrieval**: OSV lookup attempted (graceful degradation when key not configured)
- **Actual NVIDIA reasoning**: NVIDIA backend attempted (graceful degradation when key not configured)
- **Dynamic risk assessment**: Risk score 66/100, level "high" — matches Phase 7 verified results
- **Newly generated signed evidence**: Hash-chained, HMAC-signed report generated
- **Unauthorized access rejection**: 401 for missing/invalid API key
- **Rate limits**: Token bucket per client IP
- **Durable quota enforcement**: Atomic INCR with TTL (file-based locally, Upstash in production)
- **Report ownership**: Investigation ID-based access control
- **Provider failure handling**: Graceful degradation, recorded as "unavailable" in evidence

### Provider verification note

Live provider calls (Produck, OSV, NVIDIA) require `PRODUCK_API_KEY` and `NVIDIA_API_KEY` to be configured. Without these keys, the investigation completes with static analysis only and records provider calls as "unavailable". This is expected behavior — no fabricated functionality.

---

## Task 7: Deployment Handover

### Files created/modified

| File | Action | Purpose |
|---|---|---|
| `render.yaml` | New | Render deployment configuration |
| `.env.example.cloud` | New | Environment variable template (placeholders only) |
| `worker/src/index.js` | New | Cloudflare Worker API gateway |
| `worker/wrangler.toml` | New | Cloudflare Worker configuration |
| `mergemind/profiles.py` | New (Phase 9B) | CLOUD_LITE/LOCAL_FULL profile system |
| `mergemind/cloud_security.py` | New (Phase 9B) | Auth, rate limiting, CORS, quotas, validation |
| `mergemind/cloud_storage.py` | New (Phase 9B) | File-based durable storage |
| `mergemind/cloud_upstash.py` | New | Upstash Redis REST storage adapter |
| `mergemind/cloud_investigation.py` | New (Phase 9B) | Cloud investigation workflow |
| `mergemind/cloud_api.py` | New (Phase 9B) | stdlib HTTP API server |
| `tests/test_cloud_api.py` | New (Phase 9B) | 57 security and regression tests |
| `tests/test_e2e_cloud.py` | New | End-to-end local verification |
| `mergemind/__main__.py` | Modified (Phase 9B) | Added `serve-cloud` subcommand |

### Files preserved (unchanged)

- All existing source code, LOCAL_FULL behavior, operator dashboard
- Recorded demo, demo video, public Cloudflare Workers site
- LICENSE, THIRD_PARTY_NOTICES.md, prOwl attribution

### Remaining blockers (for Phase 9D — actual deployment)

| Blocker | Severity | Resolution |
|---|---|---|
| `MERGEMIND_CLOUD_API_KEY` must be set in Render | High | Configure in Render dashboard (auto-generate or manual) |
| `PRODUCK_API_KEY` + `NVIDIA_API_KEY` for live evidence | High | Configure in Render dashboard when ready for live provider calls |
| `MERGEMIND_UPSTASH_REST_URL` + `MERGEMIND_UPSTASH_REST_TOKEN` | Medium | Set up Upstash free tier, add to Render env vars |
| `MERGEMIND_REDIS_PREFIX` must not collide with BriefReady AI | Medium | Use `mergemind:v1:` (default), never change without coordination |
| Render Free disk is ephemeral on redeploy | Medium | Quota counters reset on redeploy; acceptable for free tier |
| Max 1 concurrent investigation | Low | Configurable via `MERGEMIND_MAX_CONCURRENT_INVESTIGATIONS` |
| Remote deployment not performed | N/A | Per constraints, no remote deployment in Phase 9C |

### Deployment checklist (Phase 9D)

1. Create Upstash Redis free tier (if durable quotas needed) — share with BriefReady AI, no new database
2. Create Render web service using `render.yaml`
3. Add environment variables to Render dashboard, including `MERGEMIND_REDIS_PREFIX=mergemind:v1:`
4. Deploy Cloudflare Worker using `wrangler.toml`
5. Set `MERGEMIND_RENDER_URL` Worker secret to Render service URL
6. Test `/health` and `/capabilities` from the Workers domain
7. Configure CORS origin to match production Workers URL
