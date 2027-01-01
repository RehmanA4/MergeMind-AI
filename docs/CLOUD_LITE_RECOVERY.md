# Cloud Lite recovery candidate

## Production diagnosis

Playwright reproduced `GET /api/state` returning HTTP 401 with `application/json` and `{"error":"authentication required"}`. The deployed Worker pointed at `mergemind/web/static`, which is the operator source tree. It omitted the recorded build's route documents, marker tags, and `/data` assets. The result rendered the local workspace and sent a private operator state request to Cloud Lite. Cloud Lite does not implement that endpoint.

The deployed Worker also forwarded the raw master key as a bearer credential. Render expects a signed, time-limited session bearer. Public health and capabilities returned HTTP 200. The investigation list returned HTTP 401. All four configured Cloudflare secrets were present on the active version when checked by binding name and type.

## Candidate architecture

- The original recorded platform is the starting point. The build retains the eleven recorded workspaces and their signed evidence. The `--cloud` build adds a separate Live Investigation route.
- Recorded pages read local static JSON assets. The Live Investigation workspace calls only the same-origin Worker. The Worker forwards a signed session bearer to the existing Render host and stores an opaque browser session in a Secure, HttpOnly, same-site cookie. The browser receives no master credential.
- The gateway rejects private operator routes and gates live calls on the corrected Render backend advertising session ownership and signed evidence. Its public launch uses the bounded pinned synthetic fixture. The backend checks ownership on listing, detail, findings, and evidence.
- Render remains the authority for durable quotas and namespaced Upstash commands. The gateway maintains its per-client rate limit and same-origin POST policy. Docker and repository code execution stay disabled. The signed live export is a filtered projection with a digest and server HMAC. The recorded demo retains its existing public verification signature.
- Live report details remain in the current Render process, as in the prior Cloud Lite implementation. A Render restart can clear those details. Upstash quota storage is separate.

## Build and promotion sequence

Use the controlled pinned reports, signed public files, and private local runtime described in [PUBLIC_PLATFORM.md](PUBLIC_PLATFORM.md). Build the 12-workspace assets by adding `--cloud` and changing `--output` to `.local/recovery/candidate-assets`. The Worker configuration points only at that generated asset directory. Do not use the raw operator asset folder as its upload directory.

Keep the submitted GitHub branch and production Worker unchanged until organizer clearance. The observed submission branch tip was `bab59a5` and the active Worker version was `214b2cb1-3931-4375-92f8-121dfe7fb3a0`. The checksum-verified recorded-only fallback was prepared as inactive version `7246579e-19e3-451c-b995-e181077146e2`. It has all four secret bindings and preserves the old public platform if promotion is later cleared.

When cleared, deploy the corrected Render build first and verify `/capabilities` advertises session-owned reports. Upload the Worker candidate as a new version of `calm-mode-99b7`. Verify all four secret bindings by name and type before promotion. Keep the previous version available for rollback. After promotion, repeat the Playwright route checks and run at most one quota-authorized hosted investigation. Check signed evidence and cross-session access before reporting hosted recovery.

## Local verification

Playwright passed all twelve routes at 1440px and 390px with the real Worker code and Cloud Lite server connected on loopback. The harness used isolated test quota storage. It did not write to the production Upstash database.

The user-authorized controlled run completed at **66/100** with partial external coverage. Produck returned HTTP 200 for GitHub repository metadata and PR listing. OSV verified both pinned Requests versions. NVIDIA returned HTTP 200 and verified tool output. The downloaded evidence digest and server HMAC matched. A second browser session received HTTP 404 for detail, findings, and evidence, and its listing excluded the run. Cross-origin creation was refused. The browser sent no master credential or provider requests.

The relevant Python suites passed 159 tests. The Node test exercised the real Worker module, and Wrangler compiled the candidate with a local dry run. Production verification still consists of the original failure diagnosis. No candidate was promoted after the submission hold.
