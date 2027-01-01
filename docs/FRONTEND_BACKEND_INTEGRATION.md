# Phase 10A frontend and backend integration

This local candidate starts from recovery commit `198dd996848dab49fa6fe518ad568f0bdbedc37a`. The submitted GitHub branch and Cloudflare Worker remain unchanged. [API contract and endpoint compatibility matrix](API_CONTRACT.md)

## Workspace audit

| Workspace | Data source and scope |
|---|---|
| Engineering Overview | Recorded engineering and agent summaries from the sanitized workspace snapshot. |
| Repositories | Recorded public demo repositories and their recorded run inventory. Private repository discovery is unavailable. |
| Pull Request Review | Recorded review and rationale. New reviews, approval and GitHub publication are private. |
| CI Repair | Recorded Docker-backed verification, failure and repair evidence. Public live Docker execution is unavailable. |
| Issue Triage | Recorded classifications and triage output. Submitting an issue is private. |
| Blast Radius Intelligence | Recorded graph, dependency selection, security assessment and signed evidence. The recorded comparison is 24/100 local versus 66/100 with live evidence at recording time. |
| Agent Activity | Recorded run timelines, agent outcomes and evidence references. |
| Evidence Explorer | Recorded evidence views and downloadable signed demonstration bundle. |
| Integrations | Verified recorded provider history and limitations. This workspace does not claim current provider connectivity. |
| Settings | Recorded configuration context and attribution. Stop, Resume and operator authorization are private. |
| Walkthrough | Recorded inherited workflows and architecture. |
| Live Investigation | Same-origin API requests to Cloud Lite for the single controlled dependency downgrade. Report creation, storage, risk, advisory and evidence requests are live. Unavailable provider evidence is explicitly partial. Arbitrary public URLs and private repositories are unavailable in this workspace. |

## Architecture

```mermaid
flowchart LR
    B[Browser] --> W[Cloudflare Worker]
    W --> A[Recorded assets]
    W -->|Signed session bearer| R[Render Cloud Lite]
    R -->|Atomic quota and owner-bound reports| U[Upstash Redis REST]
    R -->|Read-only discovery and execution| P[Produck]
    P --> G[Public GitHub]
    P --> O[OSV]
    R -->|Evidence-cited inference| N[NVIDIA Nemotron]
    R --> S[Static analysis, risk and signed evidence]
```

The same browser API client handles timeouts, authorization, storage unavailability, cold starts and rate limits. It uses the read-only history request to establish the cookie before creating work. It keeps an accepted investigation recoverable through the owner history after navigation, reload or an ambiguous network failure. The Worker accepts a fixed fixture launch with read-only provider access and a fixed Render destination. Render persists public report projections and enforces quotas before invoking providers.

## Local verification procedure

Run the following from the project root in PowerShell with Node.js 24, Python 3.12, and Chromium. The optional `--live` run requires existing provider credentials in `.env` and incurs one controlled investigation. Generated keys below are ephemeral test state, isolated from the deployed credentials and Upstash database.

```powershell
$python = '.local/p7/venv/Scripts/python.exe'
npm.cmd install --prefix .local/phase10a/tools --no-audit --no-fund wrangler@4.177.0 miniflare@5.20261217.1 playwright-core@1.66.1
& $python -m pip install --target .local/phase10a/python-tools 'fakeredis[lua]==2.42.1'
$env:PROWL_HOME = (Resolve-Path '.local/p7/public-demo-aawun1iz').Path
$env:PROWL_TRACE_KEY = Join-Path $env:PROWL_HOME '.trace.key'
& $python -B -m mergemind.web.public_platform --cloud --output .local/phase10a/assets --local-id blast-27d1e1e2838f4c4dbfb67e58642c97ef --live-id blast-f1d35a2449664568b4ee2ef2011eeb8d --signed-assets .local/final-submission/cloudflare-pages
node --test tests/test_cloud_gateway.mjs
node tests/cloud_lite_browser.mjs --provider-fault
# Optional one-run external provider verification
node tests/cloud_lite_browser.mjs --live
```

The asset exporter requires an empty destination and the verified local signed recording inputs. The tests launch real Chromium and workerd with local port `8791`, the same Python Cloud Lite server used by the Render entry point on `8792`, and a Redis-compatible REST test service on `8793`. That service executes actual Redis command semantics and Lua against fakeredis. It is excluded from runtime artifacts. Cold-start, timeout and storage fault scenarios are induced locally. The hosted Render service is read-only for this phase.

## Promotion requirements

Retain the current deployment and existing credentials until the organizer approves maintenance. After approval, deploy the candidate backend before promoting the matching Worker. Contract version 1 is deliberately incompatible with the submitted backend's capability payload. Verify the hosted health, capability version and a read-only browser session before running a controlled production investigation. Keep both previous versions available for rollback. Render's in-flight work is process-local. Persistent records let the browser recover completed reports and identify interrupted ones, which are never rerun automatically.

## Observed live result

Chromium triggered `blast-7c771de9ed3c488da6b67d37d1ac3f8c` through local workerd and the Render-equivalent Python server. Real provider calls produced an assessment of **66/100** in **44.7 seconds** measured through the browser download. The investigation had partial external coverage, four introduced advisories, and one existing advisory.

| Operation | Observed status | Evidence |
|---|---|---|
| Produck `github.repository` | HTTP 200, verified | `github-repository` |
| Produck `github.pulls` | HTTP 200, verified | `github-pulls` |
| Produck `osv.query` for `requests` 2.19.1 | Verified exact-version response | `osv-962c76ba4b7059e8` |
| Produck `osv.query` for `requests` 2.32.5 | Verified exact-version response | `osv-d83c2d49893dfd6d` |
| NVIDIA `nvidia/nemotron-3.5-super-vl-120b-a12b` | HTTP 200, validated tool output | Cited `github-repository` and `osv-962c76ba4b7059e8` |

The downloaded report's SHA-256 is `0f560aa0c2e82ce5c8a1a835b13135dc940c581d616dfca341aa9b07485f925e`. The test verified the HMAC and rejected an altered payload.

## Verification coverage

- Playwright visited all 12 workspaces at 1440 and 390 pixels through workerd. It exercised recorded graph selection and the live workflow, and checked for browser exceptions, horizontal overflow, credential headers and unexpected network destinations.
- The complete live integration run verified a signed download, exact signature persistence across a backend restart, ownership denial for status, findings and evidence, a filtered history, expired-cookie recovery, session and global quotas, and rate limiting. A separate credential-disabled investigation returned partial evidence. Local fault injection exercised an HTTP 503 from the provider transport, a cold-start HTML response, gateway timeout and storage outage. The injected provider failure produced a partial report with unavailable provider evidence.
- The focused Python suite passed 148 tests, the Node gateway suite passed 2 tests, and the standalone Cloud Lite HTTP probe passed 12 checks. The inherited judge passed 10 scenarios, 44 checks and all 20 Trap Pack cases. The real Stop/Resume drill left its fixture with zero commits and zero GitHub writes.
- The Worker bundle passed Wrangler dry run. `.local/phase10a/mergemind-phase10a-worker.zip` contains 41 public assets, the Worker entrypoint and its asset configuration. It excludes Python backend code, test storage, private operator assets, `.env` and signing keys. Secret-value checks ran against the archive inputs and sanitized browser evidence without printing configured values. Archive SHA-256 is `60353a10643dd8be1aa18784e9b8e5a81f4677f060284d60816a33d8a0d2949e`.

The storage integration exercised the production Upstash command adapter against a loopback REST bridge to Redis-compatible storage. It did not write to hosted Upstash. Cloudflare's in-memory per-IP limits apply per isolate. A browser opening a new anonymous session gets a new session quota, with the shared durable global cap still enforced.

Read-only hosted checks returned HTTP 200 for the existing Render and Worker health and capability routes. The submitted Render capability response omits `contract_version`. A direct unauthenticated Render investigation list and the submitted Worker's `/api/state` both returned HTTP 401. No hosted investigation, storage write or deployment was attempted.
