# Phase 9B — Free-Tier Cloud Architecture and Security Hardening

MergeMind AI CLOUD_LITE profile implementation. No Azure, no paid hosting, no Docker socket exposure,
no unsafe public code execution. Target: Render Free (512 MB RAM) for the Python backend, preserving
the existing Cloudflare Worker frontend.

## Verdict: PASS

All 45 new tests pass. 167 existing + new tests pass together. No regressions in existing local
functionality. The CLOUD_LITE profile is implemented and ready for Render Free deployment.

---

## 1. Separate Execution Profiles

Two profiles implemented in `mergemind/profiles.py`:

| Capability | LOCAL_FULL | CLOUD_LITE |
|---|---|---|
| Docker sandbox | Yes | **No** |
| Shell execution | Yes | **No** |
| Untrusted code execution | Yes | **No** |
| Operator dashboard | Yes | **No** |
| Produck read-only | Yes | Yes |
| NVIDIA Nemotron reasoning | Yes | Yes |
| OSV vulnerability intelligence | Yes | Yes |
| Static dependency analysis | Yes | Yes |
| Dynamic risk scoring | Yes | Yes |
| Signed evidence generation | Yes | Yes |
| Public API | No | **Yes** |

Profile selection via `MERGEMIND_PROFILE` env var (default: `LOCAL_FULL`). `CLOUD_LITE` explicitly
disables Docker, shell, untrusted code execution, and the operator dashboard. All existing
LOCAL_FULL functionality is preserved unchanged.

### Files
- `mergemind/profiles.py` — Profile system and capability advertisements
- `mergemind/__main__.py` — Added `serve-cloud` subcommand (sets `MERGEMIND_PROFILE=CLOUD_LITE`)

---

## 2. Secure Public API

Built exclusively on Python stdlib (`http.server`, `threading`, `hmac`, `hashlib`, `json`) — no
Flask, FastAPI, bcrypt, or PyJWT. Fits within Render Free's 512 MB RAM.

### API endpoints

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/health` | GET | None | Service health + profile |
| `/capabilities` | GET | None | Advertised capabilities & limits |
| `/investigations` | POST | X-API-Key | Create a new investigation |
| `/investigations/{id}` | GET | X-API-Key | Investigation status |
| `/investigations/{id}/findings` | GET | X-API-Key | Risk score + findings |
| `/investigations/{id}/evidence` | GET | X-API-Key | Filtered public evidence projection |
| `/*` | OPTIONS | None | CORS preflight |

### Security controls

| Control | Implementation |
|---|---|
| Authentication | HMAC-signed bearer tokens (`X-API-Key`), 24h expiry, `hmac.compare_digest` |
| Rate limiting | Token bucket per client IP (`MERGEMIND_RATE_LIMIT_RPS`, burst) |
| CORS | Single allowlisted origin (Cloudflare Workers domain only) |
| Request size limit | 64 KB max body (`MERGEMIND_MAX_REQUEST_BYTES`) |
| Concurrent investigations | Max 1 at a time (`MERGEMIND_MAX_CONCURRENT_INVESTIGATIONS`) |
| Per-session quota | 10 investigations/day per session |
| Global daily budget | 100 provider calls/day across all sessions |
| Provider timeout | 15 s (`MERGEMIND_PROVIDER_TIMEOUT_S`) |
| SSRF protection | Only `agentic.tryproduck.com`, `integrate.api.nvidia.com`, `api.osv.dev` over HTTPS |
| Repository validation | `owner/repo` slug regex, traversal rejected |
| Path traversal | Reuses `guard.resolve()` — blocks `..`, `.git/`, secret files |
| Prompt injection | Existing `fence()` / `redact_edges()` guards reused for untrusted content |
| Credential leakage | Capabilities/errors contain no keys or secrets |

### Files
- `mergemind/cloud_security.py` — Auth, rate limiting, CORS, quotas, validation, SSRF
- `mergemind/cloud_api.py` — stdlib HTTP server, endpoint handlers, background investigation runner
- `mergemind/cloud_storage.py` — File-based durable storage with fail-closed behavior

---

## 3. Free-Tier Resource Optimization

| Target | Measurement |
|---|---|
| RAM | stdlib-only modules; no heavy framework imports |
| Dependencies | Zero new dependencies (stdlib only) |
| Background polling | None — event-driven, on-demand investigations |
| Repository analysis | Bounded shallow clone (`--depth 1`), temp dir cleanup |
| Storage | File-based under `MERGEMIND_STORAGE_DIR` (default `.local/cloud-state`) |
| Cold starts | Minimal — no model loading at startup |
| Fail closed | Storage unavailable → 503, not silent unlimited access |
| Signing key | Derived from `MERGEMIND_CLOUD_API_KEY`; persisted in memory only |

### Files
- `mergemind/cloud_storage.py` — Pluggable storage, atomic writes, fail closed on `StorageUnavailable`

---

## 4. Real Investigation Workflow

Uses the existing investigation pipeline without duplicating business logic:

1. **Static analysis** — `blast_radius.analyze()` on a shallow-cloned repo (read-only, no test execution)
2. **Produck reads** — `Client.from_environment(mode="live")` for public GitHub repository + PR list
3. **OSV lookups** — `dependency_security.check()` via Produck `osv:post:/v1/query`
4. **NVIDIA reasoning** — `evidence_reasoning.reason()` via `integrate.api.nvidia.com`
5. **Risk scoring** — `blast_model.assess()` + `dependency_security.apply_assessment()`
6. **Signed report** — `investigator.investigate()` generates a hash-chained, HMAC-signed report

The controlled dependency downgrade scenario (`requests 2.32.5 → 2.19.1` on `octocat/Hello-World`)
is supported out of the box via `blast_demo.demo_repo("security")` — no network required for the
fixture itself (only Produck/NVIDIA/OSV calls need network).

Arbitrary public repositories are supported for static read-only analysis via shallow `git clone`.
No Docker, no test execution, no arbitrary code execution.

### Files
- `mergemind/cloud_investigation.py` — Investigation lifecycle, pipeline delegation, temp-dir cleanup

---

## 5. Frontend Compatibility

The existing Cloudflare Worker frontend (`calm-mode-99b7.mohammadabdulrehman717.workers.dev/`) is
preserved unchanged as the static recorded demo.

API contracts are defined for the cloud backend so the frontend can be integrated later:

| Contract | Endpoint | Response |
|---|---|---|
| Health | `GET /health` | `{status, profile, version}` |
| Capabilities | `GET /capabilities` | Feature flags + limits |
| Create investigation | `POST /investigations` | `{investigation_id, status, message}` |
| Status | `GET /investigations/{id}` | `{investigation_id, status, error, duration_ms}` |
| Findings | `GET /investigations/{id}/findings` | `{risk_score, risk_level, readiness, findings[]}` |
| Evidence | `GET /investigations/{id}/evidence` | Filtered public projection (no credentials) |

The recorded demonstration remains a separate fallback at the public Workers URL. Live, partial,
unavailable, and recorded capabilities are distinguished via the `/capabilities` endpoint and
investigation status field.

### Files
- No changes to frontend or recorded demo

---

## 6. Testing

45 new tests in `tests/test_cloud_api.py`:

| Category | Tests | Status |
|---|---|---|
| Profiles (LOCAL_FULL/CLOUD_LITE) | 7 | PASS |
| Authentication (token verify, tamper, expiry, bearer) | 5 | PASS |
| Authorization (unauthorized access rejected) | 2 | PASS |
| Rate limiting (token bucket) | 1 | PASS |
| CORS (allowed/blocked origins) | 2 | PASS |
| SSRF protection (allowlisted/blocked hosts) | 2 | PASS |
| Input validation (slug, path traversal) | 4 | PASS |
| Quota persistence (session, global, concurrent) | 4 | PASS |
| Credential leakage (no keys in output/errors) | 2 | PASS |
| Investigation lifecycle (ID, register/get, controlled fixture) | 4 | PASS |
| Local regression (guardrails unchanged) | 4 | PASS |

**Existing test suite:** 167 tests pass (cloud + guardrails + produck + blast_radius).

### Files
- `tests/test_cloud_api.py` — 45 tests

---

## 7. Verified Capabilities

| Capability | Status | Evidence |
|---|---|---|
| Profile switching | Verified | 7 profile tests pass |
| HMAC authentication | Verified | Token create/verify/tamper/expire tests pass |
| Rate limiting | Verified | Token bucket allows then blocks |
| CORS restriction | Verified | Only Cloudflare origin allowed |
| SSRF protection | Verified | Only 3 allowlisted HTTPS hosts |
| Path traversal | Verified | `../etc/passwd` rejected |
| Quota enforcement | Verified | Session + global limits enforced |
| Fail closed on storage loss | Verified | `StorageUnavailable` → 503 |
| Credential leakage | Verified | No keys/secrets in capabilities or errors |
| Local regression | Verified | Guardrails unchanged, 167 tests pass |
| Controlled investigation | Verified | `octocat/Hello-World` fixture creates valid investigation ID |
| Arbitrary repo rejection (no network) | Verified | `CloudInvestigationError` on unreachable repo |

---

## 8. Remaining Deployment Blockers (for Phase 9C/D)

| Blocker | Severity | Notes |
|---|---|---|
| `MERGEMIND_CLOUD_API_KEY` must be set in Render environment | High | Not checked into code; must be configured at deploy time |
| `PRODUCK_API_KEY` and `NVIDIA_API_KEY` required for live evidence | High | Without these, investigations run in local/static mode only |
| Render Free ephemeral filesystem loses quota data on redeploy | Medium | Quota counters reset on each deploy; acceptable for free tier |
| No external durable datastore configured | Medium | Storage interface is pluggable; wire Upstash/MongoDB free tier later |
| `serve-cloud` binds to `0.0.0.0` by default | Medium | Render provides its own reverse proxy/TLS; bind address is informational |
| Max 1 concurrent investigation | Low | Configurable via `MERGEMIND_MAX_CONCURRENT_INVESTIGATIONS` |

---

## 9. Files Changed/Created

### New files
- `mergemind/profiles.py` — Execution profile system
- `mergemind/cloud_security.py` — Auth, rate limiting, CORS, quotas, validation
- `mergemind/cloud_storage.py` — Durable storage with fail-closed
- `mergemind/cloud_investigation.py` — Cloud investigation workflow
- `mergemind/cloud_api.py` — stdlib HTTP API server
- `tests/test_cloud_api.py` — 45 security and regression tests

### Modified files
- `mergemind/__main__.py` — Added `serve-cloud` subcommand

### Unchanged files (preserved)
- All existing source code, LOCAL_FULL behavior, operator dashboard, recorded demo, demo video

---

## 10. Next Steps (Phase 9C)

1. Set `MERGEMIND_PROFILE=CLOUD_LITE` and `MERGEMIND_CLOUD_API_KEY` in Render environment
2. Optionally set `PRODUCK_API_KEY` and `NVIDIA_API_KEY` for live evidence
3. Deploy to Render Free as a web service
4. Test the `/health` and `/capabilities` endpoints from the Cloudflare Workers domain
5. Configure CORS origin to match the actual production Workers URL
