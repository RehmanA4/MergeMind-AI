# Phase 5 frontend redesign

The [local dashboard](http://127.0.0.1:8765/) uses a shared responsive shell with persistent sidebar collapse, repository context, watcher status, and global Stop/Resume. The interface uses self-hosted Inter, an original MergeMind mark, and inline icon graphics with no external asset requests or frontend runtime dependencies.

| Workspace | Local route | Data and actions |
| --- | --- | --- |
| Engineering overview | `/` | Recorded run counts, seven-day activity, verification outcomes, watcher status, and recent runs |
| Repositories | `/repositories` | Watched repositories, context selection, and associated runs |
| Pull requests | `/pull-requests` | Findings, snapshot test evidence, artifacts, and guarded publication |
| CI repair | `/ci-repair` | Failure runs, proposed changes, and independent verification |
| Issue triage | `/issue-triage` | Existing agent inbox handover and recorded triage |
| Blast Radius Intelligence | `/blast-radius` | Zoom, pan, filters, base/head switching, pinned source evidence, and signed report download |
| Agent activity | `/activity` | Run timelines, problem filtering, inbox queue, and watcher signals |
| Evidence explorer | `/evidence` | Artifact inspection, signature verification, and original JSONL trace download |
| Integrations | `/integrations` | Hosted router and provider status from the configured execution mode |
| Settings | `/settings` | Stop, Resume, epoch, watcher and publishing configuration, and attribution |
| Walkthrough | `/walkthrough` | Recorded decisions, run replay, safety evidence, and the inherited static walkthrough export |

The layout is served by the existing loopback HTTP server. The frontend uses the existing state, run, provider, Blast Radius, and operator APIs. A same-origin, token-gated trace download serves the original audit bytes. Publication requires staged actions and a verified signed trace, and the server's existing authorization checks remain in force.

## Verification

The [Chrome automation](../tests/browser/phase5.mjs) traversed all 11 pages at 1440 × 960, 820 × 1024, and 390 × 844. It checked navigation, repository context, control labels, document overflow, and browser errors. It exercised graph zoom, pointer panning, file and impact filters, node evidence, snapshot switching, signed downloads, provider status, Stop/Resume, and an issue handover into an isolated queue. The replay workspace does not perform live provider discovery. The isolated provider check reported its missing key.

The combined monitor, Blast Radius, Produck, and Stop/publishing regression suite passed **56 tests**. The inherited judge passed **10/10 scenarios and 44/44 checks**. JavaScript syntax, Python lint checks for changed backend files, and Git whitespace checks passed. Chrome was the browser used for interactive verification.

The browser harness writes desktop overview, pull request, evidence and graph screenshots, a tablet graph screenshot, and mobile overview, graph and walkthrough screenshots to its supplied output directory. See [third-party notices](../THIRD_PARTY_NOTICES.md) for attribution.
