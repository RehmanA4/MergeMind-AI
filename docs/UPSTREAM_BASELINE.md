# MergeMind AI upstream baseline

## Integration and permission record

The workspace is based on [prOwl commit `4e3c12aff25c8057449614628fdf5b12e9072f53`](https://github.com/TushxrTxndon/prOwl/commit/4e3c12aff25c8057449614628fdf5b12e9072f53), tree `b107e8c5f7f98506069f5f59f3530c0bedf51311`. The local branch starts at that commit and retains its 80-commit ancestry through the local `upstream/main` ref. All 516 tracked paths were imported. At import, 515 files matched byte-for-byte and the existing ignore rules were combined with the upstream rules. The five Phase 0 reports and local `.env` were preserved. `.env` stays ignored and untracked.

Integration proceeded at the project owner’s instruction under the assumption that the organizer had confirmed an exception. No organizer confirmation was supplied or independently verified. The public December rules prohibit pre-built projects. The official site and Unstop listing give different kickoff dates but agree on that restriction. Before entering a submission, retain the organizer’s written exception covering reuse of the full application and verify any separate build-trace requirements. [Produck event site](https://hack.produck.dev/quack/) · [Produck’s Unstop listing](https://api.unstop.com/hackathons/quackathon-24-hour-coding-agent-hackathon-by-produck-produck-1864011)

[The MIT license](../LICENSE) remains verbatim and credits the prOwl team. It permits use, modification and redistribution subject to carrying the original copyright and permission notices. The [Agentware Trap Pack notice](../tests/trap-pack/pack/NOTICE.md) retains Hackathon Raptors’ credit and CC BY 4.0 terms. Preserve that attribution and indicate any modifications if redistributing the fixtures. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

| Attribution | Scope |
| --- | --- |
| Upstream prOwl | Python backend, local UI, agent loop, model adapters, GitHub polling and publication, file storage, demos, fixtures, guards and evidence. Historical upstream artifacts retain their attribution. |
| MergeMind AI, Phase 1 | Workspace integration, application-facing display name, local runtime setup, verification and this report. The internal `prowl` CLI, package, API contract, settings and branch namespace are retained for compatibility. |
| MergeMind AI, proposed | Premium UI/UX redesign, hosted Produck adapter and Autonomous Cross-Platform Incident Investigator. |

## Installation and running application

Python 3.12.10, Git and Docker Desktop 29.6.2 (Linux engine) are available. All Windows-applicable packages from `requirements.lock` were installed into `.venv` with hashes enforced. `pip check` passed. GitHub CLI 2.108.0 was installed as a checksum-verified portable binary under `.local/tools/`. The upstream Docker image `prowl-sandbox:py3.12-pytest9.2` was built with the existing sandbox command. The demo uses Docker in strict mode and a writable, short Windows temporary path under `.local/`.

| Surface | Running location |
| --- | --- |
| Monitor | [http://127.0.0.1:8765/](http://127.0.0.1:8765/) |
| Walkthrough | [http://127.0.0.1:8765/walkthrough](http://127.0.0.1:8765/walkthrough) |
| Backend state | [http://127.0.0.1:8765/api/state](http://127.0.0.1:8765/api/state) |
| Run details | `GET /api/run?id=<run-id>` on the same server |
| Operator controls | `POST /api/kill`, `/api/resume`, `/api/issue` and `/api/approve` with the UI’s local request token |
| State and logs | `.local/live/` with file inbox, run traces, outbox, signing key and redirected service logs. |

The running watcher uses the upstream sandbox shop and recorded model decisions. It processed all three demo cases and is left running with remote publishing disabled. The original application is one Python process with an HTTP server thread and local watcher. HTML, JavaScript, CSS and JSON are served on one port. Persistence is file-backed under `PROWL_HOME`. There is no database service, frontend package install or schema migration.

### Reproduce on Windows

From the repository root, when port 8765 is free:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
$env:TEMP = (New-Item -ItemType Directory -Force -Path .local/t).FullName
$env:TMP = $env:TEMP
$env:PROWL_HOME = (New-Item -ItemType Directory -Force -Path .local/live).FullName
$env:PROWL_TRACE_KEY = Join-Path $env:PROWL_HOME 'trace.key'
$env:PROWL_SANDBOX = 'docker'
$env:PROWL_SANDBOX_STRICT = '1'
$env:PROWL_GITHUB_PUBLISH = '0'
$env:PROWL_NOTIFY_WEBHOOK = ''
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -m prowl sandbox
.\.venv\Scripts\python.exe -m prowl demo --no-browser
```

Use the same environment with `python -m prowl audit --all --strict` to verify the local run traces. For `python -m pytest -q -rs`, set `TEMP` and `TMP` to a short writable path outside the checkout since one audit fixture requires that layout. Run `python -m prowl judge` in the venv from a normal Windows shell that permits Git hooks and loopback requests. Tests create independent queue state. Docker Desktop must be running for Docker-specific tests. [Upstream commands and service settings](../README.md#quickstart)

## Workflows and verification

| Existing upstream workflow | Phase 1 result |
| --- | --- |
| Detect failed local CI and create an independently verified repair | Live fixture run reproduced the discount-threshold failure, generated the original one-line repair on its own branch and passed the clean-checkout Docker re-test. |
| PR change inventory, paged diff, base/head verification and review | Live fixture review produced a `report:review` with review files and readable evidence. |
| Queue and triage an issue | The seeded issue produced `report:triage`. The monitor accepted a separate handoff and escalated it when offline replay had no matching recording. The issue endpoint also rejected invalid input. |
| Monitor, walkthrough and evidence API | Both branded pages and five assets returned HTTP 200. State and all three run details decoded successfully with evidence and intact chains. |
| Stop/Resume and publication controls | HTTP smoke test confirmed token-free Stop is refused, authorized Stop advances the epoch, Resume clears the stopped state and approval is refused with publishing disabled. Invalid run IDs return 404. |
| Audit, digest and export | Strict audit passed for four application runs plus the sentinel trace. A local digest was generated. The upstream static-site exporter produced an 18-case archive and a separate export of the three initial local cases under ignored directories. |
| GitHub watcher, live inference and remote delivery | Local workflow and automated suites exercise these paths with fixtures and mocked transport. Actual GitHub authentication, live inference and external publishing were outside the successful local validation. |

### Automated checks

| Check | Result |
| --- | --- |
| Locked dependencies and Ruff CI rule set | Passed. Both changed JavaScript files also passed syntax checks. |
| Real Git commit Stop proof | Passed after rerunning with normal Windows permissions. Stop cancelled the in-flight commit, Resume refused the stale publication, and the signed receipt showed zero commits, branches or outbound writes. |
| Complete 260-case upstream pytest suite | 259 passed and one Linux-only network-namespace case skipped, aggregated across the Windows shards and focused reruns. Two monitor checks were updated to assert the renamed titles and passed. The audit-path case passed with a temp folder outside the checkout. The original Stop timing case passed in isolation. |
| Upstream keyless judge | Passed 10/10 scenarios and 44/44 checks, including strict audit, replay, evidence ledger and the real commit Stop proof. The initial restricted-shell run failed when Git could not reach the hook. The complete rerun from a normal Windows shell passed. |
| Seeded guard fuzz, 10,000 tool calls | 0 escapes. All 50 post-Stop probe calls were cancelled and the trace chain stayed intact. New receipts are under `.local/fuzz-evidence/`. The upstream recorded receipts are preserved. |
| Docker Stop sweep | 19/19 checkpoints passed. The simulated GitHub transport recorded zero writes after Stop and exactly one draft per case after Resume. Receipt in `.local/stop-results/`. |
| Standalone example shop tests | Six pass and one intentionally fails on the broken fixture. The running workflow produced a separately verified repair and the baseline fixture was preserved. |

## Credentials and remaining limits

- **Demo and offline checks:** No API credentials. Replay runs the actual local code, Git and tests using recorded decisions.
- **Live GitHub:** `gh` is present, but there is no authenticated GitHub CLI session in this environment. Use an authorized read-only demo repository to validate PR preview, issue reads and failed Actions ingestion first. Publishing requires separately authorized write permissions. The portable CLI directory must be on `PATH` for the upstream adapter.
- **Live model:** Choose one configured upstream backend, such as `ANTHROPIC_API_KEY`, `TREG_TOKEN`, an OpenAI-compatible key and model configuration, a compatible local endpoint, or an authenticated Claude Code CLI. No usable live credentials were confirmed. Claude Code is installed and reported signed out.
- **Upcoming Produck adapter:** The local Produck key is already present, and Phase 0 validated public REST calls. Managed GitHub and secondary-provider reads require their own Produck connections. [Phase 0 validation](PRODUCK_API_VALIDATION.md) · [Integration inventory](AVAILABLE_INTEGRATIONS.md)
- **Platform coverage:** The separate `crashtest` benchmark uses POSIX `SIGKILL` and `os.killpg`. It requires a Linux run to reproduce its full crash trial. The Windows pytest suite covers application recovery behavior through its fixtures. The network-namespace sandbox is Linux-only. Docker is the isolated execution path on this host.
- **Stop timing under load:** The 2-second Git-hook timing assertion exceeded its bound during overlapping workload (2.57 seconds, then 2.26 seconds). The isolated rerun passed at 1.32 seconds. The cancellation and stale-epoch checks passed with zero writes, and the timing threshold was retained.

## Redesign inventory and investigator extension point

| Area | File and contract |
| --- | --- |
| Operator dashboard | `prowl/static/monitor.html`, `monitor.js`, `workspace.css`. Redesign the repository picker, queue and run table, status and stage view, run detail, approval and Stop/Resume controls. Preserve the existing JSON and request-token contracts. |
| Walkthrough and evidence | `prowl/static/walkthrough.html`, `walkthrough.js`, `review-overview.js`, `refresh.js`. Redesign incident navigation, timeline/replay, base/head comparison, trace/receipt display and static evidence presentation. |
| HTTP server | `prowl/dashboard.py` serves `/`, `/walkthrough`, state and run-detail reads, and authenticated local control POSTs. An incident read endpoint could be added here. |
| Normalized event boundary | `prowl/daemon.py` accepts validated CI failures, PRs and issues and persists outcomes. The cleanest extension is a separate incident job enqueued from a validated event or completed run. Key it by repository, run attempt and immutable commit or release IDs. Keep incident retries separate from repair and publication. |
| Provider lookup | A server-side, allowlisted Produck REST adapter can read GitHub Actions and one authorized secondary provider such as Sentry or Vercel. Store each source reference, correlation basis and missing evidence with the incident. Keep the upstream GitHub adapter and safety gates as the owners of existing actions. |

Validate a read-only GitHub preview and one live model run with authorized credentials after the local baseline. Then confirm a shared correlation ID across the chosen provider pair before implementing the investigator. [Architecture and prior evidence](ARCHITECTURE.md) · [Phase 0 source audit](REPOSITORY_AUDIT.md)

