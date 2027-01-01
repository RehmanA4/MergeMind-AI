# Live AI and dependency security

The [Blast Radius workspace](http://127.0.0.1:8765/blast-radius) supports exact-version advisory evidence and a bounded NVIDIA NIM review. The existing agent's workspaces, read-only controls, signed audit, and publication gates are retained. Enable the optional post-review investigation with `MERGEMIND_BLAST_ON_REVIEW=1`. For NVIDIA, set `NVIDIA_API_KEY` in the ignored `.env`, use `PROWL_BACKEND=nvidia` for the agent, and optionally set `PROWL_NVIDIA_MODEL`. The current default is the verified `nvidia/nemotron-3.5-super-vl-120b-a12b`. Evidence review also accepts a configured OpenAI-compatible key and endpoint. [NVIDIA NIM API reference](https://docs.api.nvidia.com/nim/reference/nvidia-nemotron-3_5-super-vl-120b-a12b-infer)

```powershell
python -m mergemind blast-radius --repo <local-checkout> --base <base-sha> --head <head-sha> --live
```

Add `--public-github OWNER/REPO` when there is a public repository context. The automatic hook selects GitHub reads from review context and OSV reads from changed exact pins. A live run does not fall back to recordings. A replay watcher rejects an explicit live security request. The model receives compact validated evidence projections and can only submit actions with known evidence IDs. The deterministic assessment uses verified package-version advisory evidence independently of model output.

## Controlled investigation

The signed review `20261231-232944-99f8-phase-6-dependency-review` automatically started signed investigation `blast-82c7d73bb73f48c1897ca82c9c865cd2`. The synthetic checkout changed `requests==2.32.5` to `requests==2.19.1`. It compared the same pinned commits and signed review against local-only investigation `blast-88f4e4bef65b41acabf4a6fc09aeb04e`.

| Mode | Risk | Merge readiness | Investigation time |
| --- | ---: | --- | ---: |
| Local only | 24/100, medium | Security evidence required | 2.250 s |
| Live automatic run | 66/100, high | Security review required | 14.735 s |

OSV reported ten records for the head and two for the base. Alias matching grouped them into four introduced advisories and one existing advisory. The primary IDs were `GHSA-x84v-xcm2-53pg`, `GHSA-j8r2-6x86-q33q`, `GHSA-9hjg-9r4m-mvj7`, `GHSA-9wx4-h78v-vm56`, and `GHSA-gc5v-m9x4-r6x2` (existing). Static imports traced potential application impact to `shop/http_client.py` and suggested `tests/test_http_client.py`. The lookup confirms package-version applicability. Runtime reachability, deployment, and exploitability are outside that evidence. [OSV API](https://google.github.io/osv.dev/api/)

| Verified operation | Status | Evidence ID | Produck call ID |
| --- | --- | --- | --- |
| GitHub repository metadata | Router 200 / GitHub 200 | `github-repository` | `a72b2e30daef7ec7-MAA` |
| GitHub public PR list | Router 200 / GitHub 200 | `github-pulls` | `a72b2e3decca6115-MAA` |
| OSV head lookup | Router 200 / OSV 200 | `osv-962c76ba4b7059e8` | `a72b2e4ddfee2e93-MAA` |
| OSV base lookup | Router 200 / OSV 200 | `osv-d83c2d49893dfd6d` | `a72b2e52a81ffe6e-MAA` |

GitHub returned verified public data for `octocat/Hello-World`. No public PR matched the synthetic commits, so GitHub correlation stayed partial. The NVIDIA catalog returned HTTP 200 with 33 model IDs. The preferred model passed an authenticated native tool-call probe. It returned HTTP 200 in the automatic investigation, served the requested model, and submitted structured actions citing `github-repository` and `osv-962c76ba4b7059e8`. The inference took 4.484 s and returned request ID `fbf34cd9-0e8c-4508-a386-5ff55d8d4783`. Real evidence IDs, lookup metadata and accepted findings are recorded in the signed child trace and report.

## Coverage and verification

The scanner reads pinned Git blobs without installing or executing dependencies. It supports requirements files, PEP 621 and Poetry declarations, uv, Poetry, PDM and Pipfile lockfiles, npm declarations, package-lock and npm-shrinkwrap. Unresolved ranges, unsupported lockfile formats, workspace dependency resolution, and import aliases outside the supported mapping limit coverage. A run attempts at most four distinct package versions with a bounded lookup window and one evidence-review model request. Additional or missing lookups remain partial. The dashboard displays severity and fixed versions when returned.

The focused regression suite passed **66 tests**. The inherited judge passed **10/10 scenarios and 44/44 checks**. Desktop and mobile Chromium verified the signed report, advisory details, potential import paths, request provenance, evidence-backed AI actions, signed download and the local comparison. The active watcher at port 8765 uses NVIDIA with automatic post-review investigation enabled and publication disabled. Managed GitHub evidence remains unavailable. Sentry and Vercel were outside this phase.
