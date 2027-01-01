# Phase 3 hosted Produck integration

`mergemind/produck/` is original MergeMind integration code. It uses direct HTTPS to the hosted router, an environment key, dynamic discovery, and a fixed allowlist of upstream GETs. It checks the discovered route identity and request schema before dispatch. Retries and response size are bounded. Signed execution records contain the operation, outcome, duration, HTTP status and evidence references. They contain no raw provider payloads, authorization headers or broker error messages.

```powershell
python -m mergemind produck --mode live status
python -m mergemind produck --mode live inspect github.pull_files
python -m mergemind produck --mode live call github.repository --path '{"owner":"octocat","repo":"Hello-World"}'
```

Set the same `PROWL_HOME` for the CLI and watcher to share Stop state. Replay mode refuses network dispatch and produces an explicit error for a live-read request. The frontend can read `GET /api/produck/status` using the existing same-origin operator token. The status route returns connection metadata only. Its replay response does not check provider availability.

| Provider | Verified live evidence |
| --- | --- |
| GitHub | Repository, PR list and issue list returned upstream HTTP 200. The public lists honored `per_page=1`. Managed PR files and Actions runs returned router HTTP 401 with `provider_connection_required`. |
| Sentry | Organization and issue list schemas were discovered and validated. The organization list returned router HTTP 401 with `provider_connection_required`. |
| Vercel | Deployment list and detail schemas were discovered and validated. The deployment list returned router HTTP 401 with `provider_connection_required`. |

The authenticated catalog returned 55 providers. Vercel is the provisional second provider because its deployment detail schema supports `withGitRepoInfo`, which can provide a commit SHA for correlation. Sentry remains a candidate for runtime regression evidence. Neither secondary provider has a verified connected read.

Verification passed with 49 focused and adjacent regression tests, plus 10/10 judge scenarios and 44/44 judge checks. Strict audit verified the live Produck execution trace. The local service on port 8765 continues in replay mode with remote publication disabled.

For an existing GitHub connection, see the [Phase 4 authentication findings](PHASE_4.md#hosted-github-verification) and verify the key and connection in the hosted Produck account before retrying managed reads. After GitHub, validate a Vercel demo deployment against the same SHA. [Produck REST quickstart](https://agentic.tryproduck.com/quickstart)

For Phase 4, dispatch a separate analysis job from the validated PR event. Pin its base and head SHAs, use `Client.execute` with the existing run trace and epoch, and treat truncated or blocked reads as missing evidence. Combine the resulting references with the existing dependency analysis and keep proposed verification steps in a separate outbox result.
