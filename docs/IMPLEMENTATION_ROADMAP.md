# 48-hour implementation roadmap

## Recommendation

Build a read-only incident triage agent with one GitHub intake, one connected secondary provider, one worker and one case view. Prefer GitHub Actions plus Sentry. Select Vercel if the demo team has a working connection and deployments with commit metadata. Confirm an accessible demo incident with a shared immutable identifier during the first four hours.

The agent automatically gathers allowlisted evidence, correlates records and prepares an evidence-backed handoff. A single model call may summarize the normalized evidence. A deterministic renderer can produce the same handoff fields if inference fails.

## Architecture

| Layer | Proposed design |
| --- | --- |
| UI and server | Python 3.12, FastAPI and a small server-rendered case list/detail page in one deployable process. Use a local SQLite database on a persistent volume. |
| Intake | Start with a repo allowlist and manual selection or scheduled polling of failed Actions runs. Use one configured repository or incident fixture for the demo. Identify events by provider, scope and external event ID. |
| Connector boundary | Server-only hosted Produck REST client. Use `/services`, `/search` and `/routes/:routeId` during setup to confirm availability and auth. Freeze a short allowlist with expected method and path. Invoke `/call` with validated identifiers and timeouts. Check both outer HTTP status and the upstream status, schema and truncation flag. |
| Storage and worker | Store cases, source observations, evidence links and job state. Use a unique case key for the GitHub repository and run attempt. Claim work transactionally, record evidence idempotently, bound retries and recover expired claims on restart. |
| Correlation | Prefer exact SHA, release revision or deployment ID and matching repository or project scope. Treat timestamps and branch names as supporting context. Record match reasons and conflicts, and allow one-sided or inconclusive outcomes. |
| Summarization | Pass bounded, sanitized observations with source IDs into a schema-validated model call. Validate citations against collected sources. Keep route selection and case state transitions in application code. |
| Evidence view | Show run and PR links, deployment or incident links, correlated IDs, timestamps, confidence basis, missing evidence and a shareable handoff. Display live/replay provenance and coverage per source. |

## Milestones

| Hours | Work | Exit criterion |
| --- | --- | --- |
| 0–4 | Connect GitHub and one secondary provider through Produck. Probe exact reads against an authorized demo project. Verify auth, scopes, delayed or missing data, response size and one common join key. | Both providers return usable data or the team selects the fallback and records why. |
| 4–12 | Implement request validation, allowlisted REST calls, worker and SQLite data model. Ingest a GitHub run and normalize PR, commit and job metadata. | A run can be pulled twice without duplicate cases. A restarted worker resumes safely. |
| 12–23 | Add Sentry or Vercel evidence, exact identifier matching and a partial-result path. | Known matching and mismatched cases produce distinct, traceable outcomes. |
| 23–34 | Build case detail and export. Add evidence citations, source health, optional summary and manual refresh. | A judge can inspect the source behind each conclusion. |
| 34–44 | Verify duplicate delivery, 401/403, rate limiting, 5xx, invalid/truncated data and source timeouts. Run a live demo and a labeled replay. | Live success and degraded outcomes are documented. The practice demo fits the judging slot. |
| 44–48 | Freeze features, run final smoke tests and prepare the demo and setup instructions. | One seeded case and one failure-mode case can be demonstrated reliably. |

## Release boundaries and fallback

- Scope the first release to provider reads and a local/exported recommendation. Keep publishing, merging, automatic patch generation, arbitrary shell execution and GitLab parity for future work. Repository text, comments and logs are data. They cannot expand tool permissions.
- Fetch status, job names and links first. Treat Actions log archives, signed redirects, large responses and restricted alerts as separate integration checks before including them in the demo. Start with minimal per-route permissions and never expose tokens or raw credentials in receipts.
- If GitHub managed routes are blocked, show the verified public Produck reads live and load a clearly labeled incident fixture for the Actions-only evidence. If the secondary connection is blocked, retain live GitHub intake where available and label the secondary input as replay. Keep a real cross-provider demo as the target, with fallback proof explicit.
- Phase 0 is the decision record. Start implementation only when authorized. Use the [validation results](PRODUCK_API_VALIDATION.md) and [route inventory](AVAILABLE_INTEGRATIONS.md) for the first connection checks.

