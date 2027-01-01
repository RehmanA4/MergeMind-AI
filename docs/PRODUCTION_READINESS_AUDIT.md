# Phase 9A — Full-Stack Production Readiness Audit

MergeMind AI (inherited from prOwl, MIT licensed). Audit performed against the local checkout at
`C:\Users\rubee\MergeMind-AI`. No source code was modified, no cloud resources were provisioned,
nothing was purchased, and no credentials were exposed.

**Public frontend:** https://calm-mode-99b7.mohammadabdulrehman717.workers.dev/ (static, recorded demo only)
**Local backend:** http://127.0.0.1:8765/ (loopback operator dashboard + watcher)
**GitHub:** https://github.com/RehmanA4/MergeMind-AI

---

## Executive verdict

| Item | Verdict |
|------|---------|
| Existing local implementation | **CONDITIONAL PASS** — fully functional locally as a single-operator, replay-first desktop application |
| Public website | **CONDITIONAL PASS** — static recorded demo works; no live backend API exists publicly |
| Cloud-hosted backend readiness | **FAIL** — not ready to expose publicly; multiple hard blockers (no auth, loopback-only, Docker dependency, file-based state, no rate limiting) |
| Recommended hosting | **Azure for Students Linux VM** for the backend (full Docker, persistent disk, background watcher, covered by student credits); **Cloudflare Pages** (already live) for the static frontend |

**Bottom line:** The application is a well-engineered private operator tool. It is **not** a multi-tenant SaaS and cannot be exposed on the public internet without Phase 9B security hardening and a dedicated VM. The static frontend is already production-ready on Cloudflare Pages and must remain a recorded/projection-only site.

---

## Task 1 — Existing implementation

### 1.1 Backend framework and application entry point

- Language/runtime: **Python 3.12+**. Package `mergemind`.
- Entry point / CLI: `mergemind/__main__.py:main()` → `python -m mergemind <command>`. Console script `mergemind = "mergemind.__main__:main"`.
- Backend framework: **None**. The operator dashboard is a raw `http.server.ThreadingHTTPServer` bound to `127.0.0.1` only (`mergemind/web/dashboard.py:489`). No FastAPI/Flask/Django/ASGI/WSGI.
- Commands implemented: `setup-demo`, `demo`, `watch`, `preview`, `run`, `audit`, `kill`, `demo-kill`, `stopsweep`, `fuzz`, `crashtest`, `realbugs`, `repeat`, `judge`, `monitor`, `replay`, `eval`, `heldout`, `site`, `digest`, `doctor`, `killbench`, `sandbox`, `trap`, `produck`, `blast-radius`.
- Long-running operator process: `daemon.watch()` starts the dashboard (`serve()`) plus a polling loop (sentinel + GitHubWatcher + inbox queue).

### 1.2 All existing API endpoints

All served by `mergemind/web/dashboard.py:Handler` (loopback only, port 8765 default). Every mutating endpoint requires `Host: 127.0.0.1:<port>` or `localhost:<port>`, same-origin `Origin`, and a per-session `X-Prowl-Token` CSRF token. Static assets are served from `mergemind/web/static/`.

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/healthz` | GET | Host header only | Private liveness |
| `/readyz` | GET | Host header only | Watcher alive + not killed |
| `/api/state` | GET | Host + Origin + CSRF token | Full dashboard state (runs, queue, watcher, pending, sentinel) |
| `/api/produck/status` | GET | Host + Origin + CSRF token | Produck provider connection status + recorded integration evidence |
| `/api/blast-radius/options` | GET | Host + Origin + CSRF token | Watched repo options + recent investigations |
| `/api/blast-radius/export` | GET | Host + Origin + CSRF token | Signed investigation export by ID |
| `/api/run` | GET | Host header only | Run detail (records, outbox, GitHub actions, chain verification) |
| `/api/run/trace` | GET | Host + Origin + CSRF token | Raw trace.jsonl download (12 MB cap) |
| `/api/blast-radius` | POST | Host + Origin + CSRF token | Start a bounded Blast Radius investigation |
| `/api/issue` | POST | Host + Origin + CSRF token | Queue an issue into the inbox |
| `/api/approve` | POST | Host + Origin + CSRF token | Approve staged GitHub publication for a run |
| `/api/kill` | POST | Host + Origin + CSRF token | Engage kill switch |
| `/api/resume` | POST | Host + Origin + CSRF token | Clear kill switch, advance epoch |

There is **no public API**, no `/api` gateway, no authentication realm, no OAuth/JWT/session management beyond the CSRF token. The frontend (`platform.js`) calls these endpoints directly from the same origin.

### 1.3 Frontend-to-backend communication

- Frontend: `mergemind/web/static/platform.js` (module), `shell.js`, plus per-page scripts (`monitor.js`, `blast-radius.js`, `walkthrough.js`, `review-overview.js`, `refresh.js`).
- 11 workspaces (routes) rendered from `platform.html` shell, navigated via a client-side router:
  1. `/` — Engineering overview / monitor dashboard
  2. `/repositories` — Watched checkouts
  3. `/pull-requests` — Pull request review
  4. `/ci-repair` — CI repair
  5. `/issue-triage` — Issue triage
  6. `/activity` — Agent activity + run library
  7. `/evidence` — Evidence explorer + trace verification
  8. `/integrations` — Hosted Produck provider status
  9. `/settings` — Execution controls (Stop/Resume), workspace config
  10. `/walkthrough` — Recorded walkthrough
  11. `/blast-radius` — Blast Radius Intelligence
- `shell.js:api()` issues `fetch()` with `X-Prowl-Token` header and `cache: "no-store"`; falls back to `/data/*.json` static fixtures when `meta[name="mergemind-recorded"]` is present (the recorded public platform).
- Polling: `refresh()` every 5.5 s when the tab is visible.
- The recorded public site (`platform.js`, `recorded=` mode) makes **zero** live API calls; all data comes from static `/data/` JSON files.

### 1.4 Database and persistence requirements

- **No database.** Persistence is entirely file-based under `PROWL_HOME` (defaults to the repo root; tests point it at a temp dir):
  - `runs/<run_id>/trace.jsonl` — hash-chained, HMAC-signed audit trail (one JSONL line per event)
  - `outbox/<run_id>/` — reports (`.md`/`.json`), patches, GitHub publication journal (`github.json`)
  - `inbox/` + `inbox/in_progress/` + `inbox/done/` + `inbox/rejected/` — durable event queue
  - `runs/knowledge.json` — per-repo run history (last 200 entries)
  - `runs/github.json` — GitHub watcher state (per-repo PRs, issues seen, Actions runs seen)
  - `runs/sentinel_state.json` — per-repo tested commit + branch state
  - `runs/watcher.json` — heartbeat for the dashboard
  - `runs/STOP` + `runs/kill_state.json` — kill switch (monotonic epoch, `fcntl.flock`/`msvcrt.locking`)
  - `runs/blast-*/blast-radius.json` — signed investigation exports
- Concurrency: file locks (`_file_lock`), atomic writes (`_atomic_write` with temp+replace, Windows backoff).
- Implications for cloud: single `PROWL_HOME`, file locking, no multi-tenant isolation, no horizontal scaling. One operator instance per runtime directory (DEPLOYMENT.md:97).

### 1.5 Background task execution

- `daemon.watch()` — main loop, polls every 5 s:
  - `sentinel.py` — watches local Git repos; on new base-branch commit runs tests twice (flaky detection), on failure creates a `ci_failure` event; watches new branches → `pull_request` events.
  - `github.GitHubWatcher` — mirrors configured GitHub repos (`sandbox/gh/<slug>`), fetches open PRs as `pr/<n>` branches, polls failed Actions runs (`gh run view --log-failed`) → `ci_failure`, polls open issues → `issue`. Sync every 30 s (`SYNC_EVERY_S`).
  - `daemon.due_inbox_events()` — file-inbox events (CI failure > pull request > issue priority), atomic claim via `inbox/in_progress/`, crash recovery via `recover_in_progress()`.
- `daemon.handle()` — runs one event end-to-end: agent run → independent verification (re-test branch in clean checkout) → GitHub publish (dry-run unless `--publish`) → optional webhook notification (`PROWL_NOTIFY_WEBHOOK`, HTTPS only) → memory digest.
- Requires: local filesystem, Git, `gh` CLI (for GitHub mode), Docker (for GitHub-triggered test verification).

### 1.6 Docker daemon dependencies

Docker is **required for GitHub-triggered test execution** and strongly recommended for all untrusted test runs:

- `tools.build_sandbox()` builds `mergemind-sandbox:py3.12-pytest9.2` from `FROM python:3.12-slim; RUN pip install pytest==9.2.0`.
- `_run_suite()` / `_test_command()` run pytest in a container: `--network=none --read-only --tmpfs /tmp --user <uid:gid> --cap-drop=ALL --security-opt no-new-privileges --pids-limit=128 --memory=512m --cpus=2`, source mounted read-only.
- Dependency images (`mergemind-env:<hash>`) built from the trusted base commit's lockfiles (`requirements*.txt`, `pyproject.toml`, `package-lock.json`, `go.mod`) — never PR build hooks (`PROWL_DOCKER_AUTOBUILD=0` by default).
- Sandbox modes: `auto` (docker → netns → host), `docker`, `netns` (bwrap/unshare, Linux only), `host` (plain subprocess, forbidden when `PROWL_SANDBOX_STRICT=1`).
- `docker_ready()` caches image presence; `docker build` is a subprocess call to the daemon.
- **Critical:** The application itself never exposes Docker to users, but it **requires a Docker daemon on the host** to run tests. A hosted container without Docker-daemon access cannot run the test sandbox → CI repair and PR review verification are unavailable.

### 1.7 Repository cloning and processing

- `tools.checkout(repo, ref, dst)` — `git worktree add -q --detach <tmp> <ref>`, then copy tree to destination; worktree removed afterwards. User checkout is never written.
- `tools._copy_tree()` — `shutil.copytree(symlinks=True)` with `_purge_unsafe_symlinks()` (escaping, dangling, `.git`-targeting, secret-file symlinks removed).
- `github.preview_event()` — `git init` into a temp dir, `git fetch origin <target>:refs/remotes/origin/target refs/pull/<n>/head:refs/heads/pr/<n>`, verifies head SHA, computes merge-base.
- `github.GitHubWatcher.sync()` — `git clone` mirror, `git fetch --prune`, checkout default branch, fetch PR refspecs in batches of 50, delete stale `pr/*` branches.
- `guard.resolve()` — all model-supplied paths resolved inside the workspace; absolute paths, `.git/`, and secret files refused.

### 1.8 Produck integration

`mergemind/produck/` — read-only hosted provider router at `https://agentic.tryproduck.com`.

- `Client.from_environment()` reads `PRODUCK_API_KEY`; `Authorization: Bearer <key>`.
- Modes: `live` (real HTTPS) or `replay` (raises `replay_no_live_io`).
- Transport: `transport.py` — `HTTPSConnection` to `agentic.tryproduck.com`, 8-connection semaphore, 2 MB response cap, kill-epoch aware, no redirects.
- API contract (`policy.py`):
  - `GET /services` — provider catalog
  - `POST /search` — provider/route discovery
  - `GET /routes/:routeId` — schema, auth policy, auth status
  - `POST /call` — execute an allowlisted GET route
- `ALLOWLIST` (14 operations): `github.repository`, `github.pulls`, `github.pull`, `github.pull_files`, `github.pull_commits`, `github.commit`, `github.compare`, `github.actions_runs`, `github.actions_jobs`, `github.issues`, `sentry.organizations`, `sentry.issues`, `vercel.deployments`, `vercel.deployment`.
- Auth policies: `public` (9 GitHub routes incl. repository, pulls, issues), `managed`/`connect_required` (the rest — require a separate provider connection).
- OSV: `osv.query` = `POST /v1/query` (the **only** POST capability), PyPI + npm ecosystems, public auth policy, discovered separately via `/search`.
- Validation: argument schema validation, response body shape checks, truncation detection, redaction of credentials/URLs/auth headers via `Redactor`.
- Evidence recorded in trace as `produck_execution` records; `ProviderStatus` dashboard polls `/services` + `inspect` for GitHub/Sentry/Vercel.
- Verified live (PRODUCK_API_VALIDATION.md, PHASE_6.md, PHASE_7.md): public GitHub repo read (200), public PR list (200), OSV query (200). Managed routes return 401 without a connected provider account.

### 1.9 NVIDIA integration

- `NVIDIA_API_KEY` env var; `models.nvidia_backend()` builds an `OpenAIBackend` against `https://integrate.api.nvidia.com/v1`.
- Default model: `nvidia/nemotron-3.5-super-vl-120b-a12b` (`PROWL_NVIDIA_MODEL`).
- Used by `evidence_reasoning.reason()` — model receives a bounded, sanitized JSON evidence projection (evidence IDs + advisories only, no source/prompt/provider prose) and must submit a single native tool call `submit_security_findings` citing known evidence IDs. Output strictly validated against the evidence enum; any deviation → `invalid_tool_output`.
- `PROWL_BACKEND=nvidia` also selects NVIDIA as the agent model backend.
- Verified: HTTP 200, served model, structured tool output, ~4.5–7.6 s latency (PHASE_6.md:29, PHASE_7.md:24).

### 1.10 OSV integration

- `dependency_security.check()` — `client.lookup_osv(ecosystem, package, version)` → Produck `osv:post:/v1/query`.
- Manifest parsing: `requirements*.txt`, `pyproject.toml` (PEP 621), `uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile.lock`, `package.json`, `package-lock.json`, `npm-shrinkwrap.json`. Exact pins only (`==`); ranges and unresolved specifiers are hashed but not looked up.
- Max 4 distinct package versions, 55 s lookup window, advisories capped at 80 per query, fixed versions extracted from SEMVER/ECOSYSTEM ranges.
- Alias grouping (`_ALIASES`, e.g. pyyaml→yaml); severity and CVSS vectors normalized.
- Advisories feed `apply_assessment()` — +42 points if an introduced advisory affects head dependencies, readiness → `security_review_required`.
- Verified live: 10 head + 2 base records → 4 introduced + 1 existing advisory (PHASE_6.md:20).

### 1.11 Authentication and authorization

- **No user authentication.** There is no login, no identity provider, no multi-tenant model.
- Operator-side protections:
  - Dashboard binds to `127.0.0.1` only (`dashboard.py:490`).
  - `Host` header must match `127.0.0.1:<port>` or `localhost:<port>`.
  - `Origin` must be same-origin (not `"null"` or external).
  - All `POST` and `/api/produck/status`, `/api/blast-radius/*`, `/api/run/trace` require `X-Prowl-Token` (per-session `secrets.token_urlsafe(24)`, `hmac.compare_digest`).
  - GET pages inject the token into `<meta name="prowl-token">`.
- GitHub: app authenticates via `gh CLI` (`gh auth login`); the app never sees a token (`CRED = ["-c","credential.helper=","-c","credential.helper=!gh auth git-credential"]`). Writes are dry-run unless `--publish` / `PROWL_GITHUB_PUBLISH=1`; `PROWL_GITHUB_HITL=1` stages for one-click approval.
- Produck: `PRODUCK_API_KEY` (Bearer). NVIDIA: `NVIDIA_API_KEY`. Anthropic/Treg/OpenAI-compatible/Claude Code: various keys or logged-in CLI.
- Authorization model is **single-operator**: everything runs under one `PROWL_HOME`; no roles, no RBAC, no per-user scoping.

### 1.12 Signed evidence generation

- `trace.py`: each `Trace.log()` writes one JSONL line with `prev` (SHA-256 of previous line, genesis = SHA-256 of `"prowl-trace:" + run_id`) and `sig` (HMAC-SHA256 over the canonical record using a key at `~/.config/prowl/trace.key` or `PROWL_HOME/.trace.key`, mode 0600).
- Chain verified by `verify_chain()` / `verify_trace()`; `audit --strict` also requires valid HMAC signatures (only on the machine that wrote them).
- `investigator.export(run_id)` verifies strict signature **and** that the last record's `sha256` matches the report — used before any public download.
- Public projection: `public_demo._write_site()` writes `evidence.json` (filtered fields only), optionally signed with a dedicated Ed25519 OpenSSH release key → `evidence.json.sig` + `allowed-signers.txt`; verified with `ssh-keygen -Y verify`.
- `public_platform.py` rebuilds the recorded worker site from signed local + live reports, sanitizes private fields/host paths/credentials, and re-verifies the Ed25519 signature.

### 1.13 Existing security controls

| Control | Implementation | File |
|---|---|---|
| Path traversal | `guard.resolve()` confines paths to workspace; blocks absolute, `.git/`, secret files | `guard.py:75` |
| Symlink escape | `_purge_unsafe_symlinks()` removes escaping/dangling/`.git`/secret symlinks | `tools.py:62` |
| Test/config tampering | `check_edit()` blocks tests, `pyproject.toml`, lockfiles, CI workflows, skip markers, forced exits | `guard.py:101` |
| Diff size | `check_propose()` refuses >200 line diffs | `guard.py:120` |
| Prove-before-commit | `propose_fix` requires `tests_passed_at == current_hash` | `guard.py:121`, `tools.py:1239` |
| Branch namespace | `check_branch()` requires `prowl/*` | `guard.py:389` |
| GitHub allowlist | 4 calls only (review comment/request_changes, draft PR from prowl/*, open issue, comment); never approve/merge/close/force-push | `guard.check_github_call`, `guard.py:373` |
| Outbound credential scan | `check_outbound()` scans for secret patterns + env var values + encoded variants | `guard.py:247` |
| Echo/beacon redaction | `redact_edges()` strips opaque tokens, Base64/hex, zero-width, untrusted URLs/emails | `guard.py:322` |
| Docker sandbox | `--network=none --read-only --cap-drop=ALL --security-opt no-new-privileges --memory=512m --cpus=2 --user non-root` | `tools.py:743` |
| Scrubbed env | `_ENV_ALLOW` allowlist; HOME/USERPROFILE/etc redirected to temp | `tools.py:368` |
| Kill switch | `STOP` file + monotonic epoch, file-locked, checked at every boundary, ~10 ms model-call cancellation | `trace.py:137` |
| CSP headers | `default-src 'none'; script-src 'self'; ...; frame-ancestors 'none'` | `dashboard.py:35`, `public_demo.py:13` |
| Secret redaction in reports | `review.redact_credentials()`, `Redactor` for Produck output | `review.py:73`, `produck/redaction.py` |
| Credential-withheld export | `_configured_secret_hits()` blocks byte-exact export containing configured secrets | `dashboard.py:479` |

---

## Task 2 — Functionality audit (11 workspaces)

Classification key: each capability is rated for **local operation** (operator workstation, Docker available, `.env` configured) and **public website** (Cloudflare Workers static site).

| # | Workspace | Local status | Public status | Notes |
|---|---|---|---|---|
| 1 | `/` Overview / monitor | **Fully functional locally** (watcher + dashboard + queue + Stop/Resume) | Recorded only (static state fixture) | Live requires a running watcher on 127.0.0.1:8765 |
| 2 | `/repositories` | **Fully functional locally** | Recorded only | Shows watched checkouts + per-repo run counts |
| 3 | `/pull-requests` | **Fully functional locally** (needs git repo; Docker for test verification) | Recorded only | Review findings, base/head test evidence, staged GitHub actions |
| 4 | `/ci-repair` | **Fully functional locally** (needs Docker) | Recorded only | Failed CI → diagnosis/fix → draft PR |
| 5 | `/issue-triage` | **Fully functional locally** | Recorded only (form disabled in recorded mode) | Issue form posts to `/api/issue` (local only) |
| 6 | `/activity` | **Fully functional locally** | Recorded only | Run library, timeline, watcher signals, queue |
| 7 | `/evidence` | **Fully functional locally** (trace verification + export) | Recorded only (3 public evidence downloads) | Trace download requires CSRF token locally |
| 8 | `/integrations` | **Partially functional locally** — connection status requires `PRODUCK_API_KEY`; otherwise `not_configured` | Recorded only (`recorded` mode) | GitHub public reads verified live; managed routes need provider connection |
| 9 | `/settings` | **Fully functional locally** | Recorded only (Stop/Resume disabled) | Execution controls, epoch, publication state |
| 10 | `/walkthrough` | **Fully functional locally** | Recorded only (static walkthrough) | In-browser hash-chain re-verification |
| 11 | `/blast-radius` | **Fully functional locally**; **Live** requires `PRODUCK_API_KEY` + `NVIDIA_API_KEY` + Docker | Recorded only (2 fixed snapshots: 24/100 local, 66/100 live) | `blast_demo.run_demo()` builds temp repos; public site serves `evidence.json` projection |

**Verified claims (tested, not just documentation):**
- `python -m pytest -q` collects and passes the keyless test suite (conftest forces `PROWL_BACKEND=none`, `PROWL_SANDBOX=host`).
- `python -m mergemind judge` runs the replay scorecard without keys.
- `python -m mergemind public_demo --output ...` (replay mode) builds a static artifact with `evidence.json`, `healthz`, `_headers`, license/notices.
- Produck public routes verified live in prior sessions (PRODUCK_API_VALIDATION.md, PHASE_6.md, PHASE_7.md): GitHub repo 200, PR list 200, OSV 200. Managed routes return 401 without connection.
- NVIDIA NIM verified live: HTTP 200, structured tool output citing evidence IDs.
- HMAC hash-chain verification passes (`audit --strict`) on locally written traces; tampering detected.

**Requires external credentials for live operation:** `PRODUCK_API_KEY`, `NVIDIA_API_KEY`, plus a model backend key (`ANTHROPIC_API_KEY`/`TREG_TOKEN`/`OPENAI_API_KEY`/Claude Code) for the agent; `gh auth login` for GitHub writes.
**Requires Docker daemon:** test sandbox for GitHub-triggered CI repair and PR review verification (`PROWL_SANDBOX_STRICT=1` forbids the host fallback).

---

## Task 3 — Hosting compatibility

### 3.1 Option A — Render Free (web service)

| Factor | Assessment |
|---|---|
| Compute | Shared CPU, 512 MB RAM; service sleeps after inactivity (spins up on request, slow cold start) |
| Storage | Ephemeral filesystem; no persistent disk on free plan |
| Docker | **No Docker daemon at runtime.** Builds from Dockerfile/buildpacks but the running container cannot `docker build`/`docker run`. |
| Background execution | Not supported on free plan; worker-tier is paid |
| Database persistence | No managed DB on free tier; file state is ephemeral (lost on redeploy/sleep) |
| Expected cost | $0 free (with sleeps) |
| Deployment complexity | Low (git push or Docker build) |
| Security | Public HTTPS provided; but no way to run the test sandbox → CI/PR verification broken |
| Verdict | **NOT SUITABLE** for the backend. No Docker daemon, no background watcher, ephemeral storage, sleeps. Acceptable only for serving a static frontend (Render has static sites, but Cloudflare Pages is already in use). |

### 3.2 Option B — Azure for Students Linux VM

| Factor | Assessment |
|---|---|
| Compute | Student credit (~$100) covers a Linux VM; e.g. B1s (1 vCPU, 1 GiB RAM) — adequate for a single-operator watcher + dashboard. Docker workloads need RAM; 1 GiB is tight but workable with the 512 m container cap; B2s (2 vCPU, 4 GiB) more comfortable. |
| Storage | Persistent managed disk attached to the VM — suitable for `PROWL_HOME` (traces, outbox, inbox, mirrors) |
| Docker | Full Docker daemon access (install Docker Engine/rootless or Docker Desktop equivalent on Linux) — test sandbox works |
| Background execution | Full systemd/process control — `watch` can run as a persistent service |
| Database persistence | N/A (file-based); persistent disk preserves state across reboots |
| Expected cost | Covered by Azure for Students credit; after credit, ~$10–15/month for B1s, pay-as-you-go |
| Deployment complexity | Medium — provision VM, install Python 3.12 + Docker, configure systemd service, firewall (8765 not exposed publicly; reverse proxy or SSH tunnel for admin) |
| Security | Public IP requires hardening: SSH key only, fail2ban, UFW/nsg, reverse proxy (nginx/Caddy) with TLS + auth if the dashboard is reached over the network; keep `PROWL_HOME` and `.env` mode 0700/0600 |
| Verdict | **MOST SUITABLE** — the only option of the three that provides a Docker daemon, persistent storage, and background execution within student credits. |

### 3.3 Option C — Azure Container Apps

| Factor | Assessment |
|---|---|
| Compute | Serverless containers; consumption plan free tier (generous request/vCPU-second allowances) |
| Storage | Ephemeral container filesystem; Azure Files mount possible but adds complexity/cost |
| Docker | **No Docker daemon.** Managed platform; containers cannot `docker build`/`docker run`. |
| Background execution | Scale-to-zero and revision mode conflict with a long-running watcher; background workers possible but not a persistent daemon-friendly model |
| Database persistence | No; external DB required (adds cost) |
| Expected cost | Free tier within limits; beyond that consumption pricing |
| Deployment complexity | Medium–high (container image, ingress, environment variables, secrets) |
| Security | Platform-managed TLS; but no Docker → test sandbox unavailable |
| Verdict | **NOT SUITABLE** for the backend. No Docker daemon, ephemeral storage, scale-to-zero breaks the watcher. |

### 3.4 Recommendation

**Architecture: Azure for Students Linux VM (backend) + Cloudflare Pages (static frontend, already live).**

- The VM runs `python -m mergemind watch --repo <local-checkout>` as a background service with `PROWL_HOME` on persistent disk, Docker Engine for the test sandbox, and `.env` with `PROWL_BACKEND`/keys.
- The dashboard (`127.0.0.1:8765`) remains **loopback-only on the VM**. Operator access via SSH tunnel or a reverse proxy with strong authentication (not exposed raw to the internet).
- The public frontend stays on Cloudflare Pages as a static recorded/projection site — no backend API calls from the browser.
- If a public backend API is ever required, it must be a new, separately hardened, single-tenant operator API (not the current dashboard), which is beyond Phase 9A scope.

---

## Task 4 — Production security audit (blockers to public exposure)

### 4.1 API credential protection

- `PRODUCK_API_KEY`, `NVIDIA_API_KEY`, model keys read from `.env` / environment at startup; stored in process memory only.
- `.env` is git-ignored; `.env.example` has placeholders.
- Produck client validates key format (`[!-~]{1,1024}`); `Redactor` strips the key and env secrets from serialized output.
- Dashboard withholds byte-exact exports containing configured secrets (`_configured_secret_hits`).
- **Risk:** `.env` on a shared VM must be mode 0600 and `PROWL_HOME` mode 0700. No secret rotation automation; no vault integration.

### 4.2 Authentication

- **None.** No login, no identity provider, no sessions beyond a per-page CSRF token. Anyone who can reach port 8765 can operate the dashboard.
- **Blocker #1:** Exposing the dashboard publicly without authentication is unacceptable. The dashboard must remain loopback-only or sit behind an authenticated reverse proxy.

### 4.3 Authorization

- Single-operator model; no RBAC, no roles, no per-user scoping. All actions under one `PROWL_HOME`.
- GitHub writes allowlisted (4 calls, never approve/merge), dry-run by default, HITL approval available.
- **Risk:** Multi-tenant public use is not supported and would require a redesign.

### 4.4 CORS

- No CORS headers; the dashboard enforces same-origin `Origin` and `Host` restrictions. Browsers block cross-origin access by default.
- **Adequate for loopback.** If exposed via reverse proxy, `Origin` checks would need reworking for the proxy's origin.

### 4.5 Rate limiting

- **None.** No per-IP, per-endpoint, or per-user rate limiting on `/api/*`.
- **Blocker #2:** Public exposure would allow abuse/DoS of kill, issue queue, blast-radius, and publication endpoints.

### 4.6 Global provider usage budgets

- Per-run caps: `PROWL_MAX_STEPS=30`, `PROWL_MAX_COST_USD=1.00`, per-call price ceiling, 120 s test timeout, unknown models priced at highest rate.
- **No global daily/monthly cap** across runs or users. A runaway or abused watcher could spend until the per-run $1 limit repeatedly.
- **Blocker #3:** Add a global budget guardian before public exposure.

### 4.7 Repository processing isolation

- Workspace copies are per-run under `PROWL_HOME/runs/<id>/workspace`; base snapshot kept separately.
- All runs share the same host and `PROWL_HOME`; file-lock serialization for traces/kill state.
- No container-per-run isolation for the *agent process itself* (only test code runs in Docker).
- **Risk:** On a shared VM, one run's file access could interfere with another's if multiple watchers ran; the design assumes a single operator instance.

### 4.8 SSRF prevention

- Produck transport hardcodes `agentic.tryproduck.com`; `http_post()` refuses non-localhost `http://` URLs.
- `github.py` talks only to `github.com` via `gh`.
- No user-supplied URLs are fetched by the backend. The model cannot reach arbitrary URLs (no network tool).
- **Adequate.** No general SSRF vector exists in current code paths.

### 4.9 Command injection prevention

- All `subprocess` calls use list form (`shell=False` never used). Git commands via `GIT = ["git", ...]` list.
- `guard.resolve()` blocks path traversal before any file operation.
- `build_sandbox()` and `_ensure_image()` pass Dockerfile via stdin (`subprocess.run([...], input=...)`), not shell.
- **Adequate.** No shell-injection vector found.

### 4.10 Path traversal prevention

- `guard.resolve()`: rejects absolute paths and Windows drive roots, resolves inside workspace, blocks `.git/` and `SECRET_FILE` matches.
- `daemon.validate()` blocks `..` in event `repo`/`body_file` paths and confines repos to root/tmp/home.
- **Adequate.**

### 4.11 Untrusted code execution

- Test code runs in Docker with `--network=none --read-only --cap-drop=ALL --security-opt no-new-privileges --memory=512m --cpus=2 --user non-root`.
- `PROWL_SANDBOX_STRICT=1` forbids the host fallback.
- **Critical risk:** The Docker daemon itself is the trust boundary. **Do not expose Docker or shell execution to public users.** The backend host must not mount `/var/run/docker.sock` into any publicly reachable container.
- The agent has no shell or network tool; `run_tests` is the only execution path, through prOwl's runners.

### 4.12 GitHub write permissions

- Allowlist: review a PR (comment or `REQUEST_CHANGES`, never `APPROVE`), open draft PR from `prowl/*` branch, open an issue, comment on an issue.
- `publishing()` requires `PROWL_GITHUB_PUBLISH=1` and non-replay backend; `requires_approval()` for HITL.
- Pre-flight re-checks PR open/head/base before each write; publication journaled before dispatch; uncertain deliveries reconciled on restart.
- `gh` CLI auth; app never sees the token.
- **Strong.** No merge/approve/force-push exists in code.

### 4.13 Database security

- No database. File-based state under `PROWL_HOME`; security = filesystem permissions (0700 home, 0600 key file).
- Traces may contain source code, event text, and tool output (README:78 — keep private unless suitable for sharing).
- **Adequate for single-operator; not multi-tenant.**

### 4.14 Evidence signing

- HMAC-SHA256 hash-chained traces; `audit --strict` verifies signatures.
- Public projection separately signed with Ed25519 OpenSSH key; `allowed-signers.txt` + `evidence.json.sig`.
- Legacy unsigned traces rotated on first append.
- **Strong.**

### 4.15 Sensitive logging

- `Handler.log_message` suppressed (no request logging).
- Outbound text scanned for credentials; `review.redact_credentials()` on PR bodies/logs; `Redactor` for Produck responses.
- `_configured_secret_hits()` blocks export containing configured secrets.
- Traces themselves are not scrubbed (they are private by design).
- **Adequate for private use.**

### 4.16 Blocker summary (before exposing the backend publicly)

| # | Blocker | Severity |
|---|---|---|
| B1 | No authentication/identity; dashboard reachable = fully operable | Critical |
| B2 | No rate limiting on any API endpoint | Critical |
| B3 | Dashboard bound to loopback only; public exposure breaks Host/Origin model | Critical |
| B4 | No global provider spend cap beyond per-run $1 | High |
| B5 | Test sandbox requires Docker daemon on the host; cannot run in Docker-daemon-less containers | High (architectural) |
| B6 | File-based `PROWL_HOME`; no multi-tenant isolation, no horizontal scaling | High (architectural) |
| B7 | `.env`/secrets on VM must be protected by filesystem permissions only | Medium |
| B8 | No CORS/CSRF model for cross-origin public access | Medium |

---

## Task 5 — Deployment roadmap

### Phase 9B: Production security hardening (no cloud provisioning)

1. Add authentication middleware / authenticated reverse-proxy requirement for any network-exposed dashboard endpoint; keep the dashboard bound to `127.0.0.1` by default and document SSH-tunnel or proxy-with-auth access.
2. Add rate limiting (token bucket) on `/api/kill`, `/api/resume`, `/api/issue`, `/api/blast-radius`, `/api/approve`.
3. Add a global provider-spend guardian (daily/monthly caps across runs) in addition to per-run caps.
4. Lock down `.env` and `PROWL_HOME` permissions (0600/0700) and document secret management for the VM.
5. Document that Docker socket must never be mounted into publicly reachable containers; public users get no Docker/shell access.
6. Add security headers review for any reverse proxy (HSTS, CSP, frame-ancestors).
7. Do **not** modify the recorded demo, the public site, or the demo video.

### Phase 9C: Backend deployment preparation (no cloud provisioning)

1. Provisioning runbook: Azure for Students Linux VM (B1s/B2s), Python 3.12, Docker Engine, Git, `gh` CLI.
2. systemd unit for `python -m mergemind watch --repo ...` with `PROWL_HOME` on persistent disk, `PROWL_BACKEND=replay` (or configured live backend), `PROWL_GITHUB_PUBLISH=0`, `PROWL_SANDBOX_STRICT=1`.
3. Build the sandbox image (`python -m mergemind sandbox`) and verify `docker_ready()`.
4. Configure `.env` with `PRODUCK_API_KEY`/`NVIDIA_API_KEY` only when live evidence is wanted; default to replay (`$0`).
5. Smoke test locally: `python -m mergemind demo --no-browser`, `python -m mergemind judge`, `python -m mergemind audit --all --strict`.
6. Prepare the static public artifact (`python -m mergemind.public_demo --output ...`) and confirm it contains no credentials (`public_demo.py`/`public_platform.py` already scan).

### Phase 9D: Cloud deployment

1. Deploy the static frontend to Cloudflare Pages (already live at the workers.dev URL) — keep as recorded/projection-only; no backend API calls.
2. Deploy the backend to the Azure for Students VM; expose only SSH (or a reverse proxy with auth on a separate port if operator UI access over the network is required).
3. Do **not** expose port 8765 directly to the public internet.
4. Verify the watcher heartbeats (`/readyz`) and the dashboard is reachable via the authorized path only.

### Phase 9E: Frontend API integration

- **Decision:** The public frontend remains static and recorded. No live API integration from `calm-mode-99b7...workers.dev` to the backend (that would require exposing the backend and solving B1–B8).
- Optionally, the operator can view the local dashboard via SSH tunnel; the public site links to the recorded evidence downloads only.
- If a public operator portal is desired later, it is a new build outside this roadmap.

### Phase 9F: Live functionality verification

1. Run `python -m mergemind judge` (keyless) and `python -m mergemind audit --all --strict` on the VM.
2. Run `python -m mergemind public_demo --output ...` (replay, no keys) and confirm the static artifact builds and passes the credential scan.
3. With credentials configured, run `python -m mergemind public_demo --live --output ...` (requires Docker + Produck + NVIDIA keys) and verify the 24/100 → 66/100 comparison.
4. Verify the kill switch (`python -m mergemind kill` / demo-kill) and Stop/Resume behavior.
5. Confirm no credentials appear in the public artifact (`public_platform.py`/`public_demo.py` scans already enforce this).

### Phase 9G: Final production release

1. Tag the release; preserve LICENSE, THIRD_PARTY_NOTICES.md, and prOwl attribution (README.md:80–86).
2. Publish the GitHub repository (per DEPLOYMENT.md) and the Cloudflare Pages static site (already deployed).
3. Record the public URL and the SHA-256 of the public ZIP; do **not** modify the demo video.
4. Handoff: operator runbook (start/stop watcher, audit, rotate keys, budget monitoring).

---

## Final verdict

**Overall: CONDITIONAL PASS.**

- Locally: **PASS** — the application is fully functional as a private, single-operator, replay-first desktop tool with strong guardrails, signed audit trails, Docker sandboxing, and verified Produck/NVIDIA/OSV integrations.
- Public website (static): **PASS** — recorded demo works on Cloudflare Workers/Pages; makes no provider or agent calls.
- Public backend: **FAIL** — cannot be exposed publicly today. Blockers B1–B8 (notably no authentication, no rate limiting, loopback-only dashboard, Docker-daemon dependency, file-based single-tenant state) must be remediated first.

**Recommended hosting:** **Azure for Students Linux VM** for the backend (Docker daemon, persistent disk, background watcher, within student credits) + **Cloudflare Pages** for the static frontend (already live). Render Free and Azure Container Apps are unsuitable because they provide no Docker daemon at runtime and no persistent background execution.

**Immediate next steps (do not modify source, do not provision, do not spend):**
1. Write the Phase 9B security-hardening spec (auth, rate limiting, global budget, permissions) — implementation only in Phase 9B.
2. Document the Azure for Students VM runrunbook (Python 3.12, Docker, systemd, `.env` permissions, SSH-only access).
3. Verify locally: `python -m pytest -q`, `python -m mergemind judge`, `python -m mergemind audit --all --strict`, `python -m mergemind public_demo --output .local/demo-public`.
4. Keep the recorded demo, public site, and demo video unchanged.
