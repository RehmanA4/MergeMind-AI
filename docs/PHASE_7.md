# Phase 7 production readiness

The private operator application and a static public artifact have separate deployment boundaries. No remote deployment or publication was performed. See [deployment configuration and release instructions](DEPLOYMENT.md).

## Final controlled demo

The existing checks-only PR review automatically investigated a synthetic downgrade from `requests==2.32.5` to `requests==2.19.1`. The two reports used the same pinned commits and the same signed review.

| Investigation | Score | Readiness | Elapsed |
| --- | ---: | --- | ---: |
| Local only, `blast-27d1e1e2838f4c4dbfb67e58642c97ef` | 24/100 | Security evidence required | 3.969 s |
| Automatic live, `blast-f1d35a2449664568b4ee2ef2011eeb8d` | 66/100 | Security review required | 20.563 s |

The final score includes a 42-point factor from the verified security evidence. Exact-version checks found four introduced advisories and one existing advisory after alias grouping. Static imports indicated potential impact at `shop/http_client.py` and recommended `tests/test_http_client.py`. The synthetic commits did not match a public GitHub PR, so the overall live result remained partial. The OSV lookup coverage was verified. Both investigation traces passed strict verification, and export verified the signed digest for each report.

| Live operation | Upstream result | Evidence identifier | Sanitized provider-call request ID |
| --- | --- | --- | --- |
| GitHub repository metadata | HTTP 200 | `github-repository` | `a72b44f2ac4a7eda-MAA` |
| GitHub public PR listing | HTTP 200 | `github-pulls` | `a72b4504ae25e8a7-MAA` |
| OSV exact head version lookup | HTTP 200 | `osv-962c76ba4b7059e8` | `a72b45148ed525a9-MAA` |
| OSV exact base version lookup | HTTP 200 | `osv-d83c2d49893dfd6d` | `a72b4519094193d3-MAA` |
| NVIDIA native evidence tool | HTTP 200 | `github-repository`, `osv-962c76ba4b7059e8` | `eb1f7d58-fbd1-4ccf-b620-d044cac192f3` |

The hosted Produck operations used `POST /api/v1/search` and `GET /api/v1/routes/{route_id}` before dispatch through `POST /api/v1/call`. NVIDIA served `nvidia/nemotron-3.5-super-vl-120b-a12b` via `POST /v1/chat/completions` and returned valid structured tool arguments in 7.625 seconds.

## Security review

- The audit scanned the tracked and pending source against configured credential values, common encodings, and token patterns. It also scanned 791 reachable Git objects. It found no matches in the checked scope.
- Git ignores `.env`, private runtime folders, and signing keys. The public release excludes them and contains no configured credential bytes. `.env.example` contains placeholders and starts in replay with publication disabled.
- Private browser responses redact known configured secrets in JSON. The byte-exact signed export paths refuse content containing a configured secret, preserving signature integrity. The local Host, same-origin, CSRF token, repo allowlist, Stop epoch, and staged publication boundaries remain in force.
- The public image ran as UID 65532 with a read-only filesystem, all Linux capabilities dropped, and no mounts. The local smoke test returned 200 for health and public evidence. Private paths returned 404 and the operator POST returned 501. A public visitor has no route to the agent, repository host filesystem, or hosted spend.
- Full arbitrary-repository execution remains a private operator workflow. Keep the dashboard loopback-only and use strict Docker isolation. A future multi-user live service would require its own identity, per-user resource limits, and isolation design.

## Build and verification

A fresh hash-pinned Python 3.12 environment and credential-free source copies were used for regression verification. Across isolated processes and targeted reruns, **312 passed, one skipped, and zero failures remained** out of the 313 collected tests. The skip requires Linux network namespaces. A restricted runner initially skipped five Docker cases and failed Git operations on test repositories. The Docker cases passed with daemon access, and the Git cases passed in separate clean runs, using a short workspace-local pytest temporary path for the Treg workflow.

The inherited judge passed **10/10 scenarios and 44/44 checks**, including the signed Stop drill and the Trap Pack. The previous Stop-state failures came from a test fixture that simulated Ctrl+C and left global Stop engaged. Its teardown now joins the pause/resume thread and clears its test state. Docker image lookup now retries one transient timeout, and the Docker test retains its original security checks.

The regression checks cover provider authentication, missing credentials, a real socket timeout and cancellation, bounded rate-limit handling, malformed responses, persisted Stop epochs, and publication authorization. The demo's two original reports verified with their local signing key. Verification also rejected a modified trace record and a modified report in memory.

The Python wheel built and served its installed dashboard, font, and health route from an isolated install. The local static production image built and passed its HTTP smoke test. Headless Chromium rendered the public page at desktop and mobile widths with no horizontal overflow or scripted requests. The static ZIP contains only the seven public files. Cloudflare Pages is the recommended public target for that ZIP. Keep Docker-dependent execution on the private operator host.
