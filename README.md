# MergeMind AI

MergeMind AI helps engineering teams decide what a change can break and what to verify before merging. It combines pinned Git snapshots, CI and review evidence, dependency advisories, and a signed trail so reviewers can distinguish observed facts from potential impact.

The private application monitors CI failures, reviews pull requests, triages issues, and can independently verify proposed repairs. Its security-aware Blast Radius workspace traces source imports and dependency changes, suggests candidate tests, and displays why an advisory affected risk or merge readiness.

## Architecture

```mermaid
flowchart LR
    Events["Watched Git repos and inbox"] --> Agent["Private MergeMind agent"]
    Agent --> Sandbox["Isolated Git workspaces and Docker tests"]
    Agent --> Blast["Pinned Blast Radius analysis"]
    Blast --> Produck["Produck discovery and read-only execution"]
    Produck --> GitHub["GitHub public metadata"]
    Produck --> OSV["OSV exact-version advisories"]
    Produck --> Evidence["Validated evidence"]
    Evidence --> Risk["Deterministic risk and readiness"]
    Evidence --> NIM["NVIDIA NIM structured findings"]
    Sandbox --> Audit["Local signed audit and artifacts"]
    Risk --> Audit
    NIM --> Audit
    Audit --> UI["Loopback operator dashboard"]
    Audit --> Build["Filtered static demo projection"]
    Build --> Static["Public static host"]
```

Produck is the live evidence gateway. It discovers compatible routes, checks their schemas, and executes only locally authorized operations. OSV matches for exact package versions can change the deterministic assessment. GitHub supplies repository context and PR correlation when both pinned commits match. NVIDIA NIM consumes validated evidence summaries and returns native tool arguments whose evidence IDs are checked before display. [Produck usage audit](docs/PRODUCK_USAGE_AUDIT.md) · [Phase 6 verification](docs/PHASE_6.md)

## Run locally

Use Python 3.12+, Git, and Docker with its Linux engine. Run from the source checkout so the demo fixtures and inherited judge are available.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements.lock
python -m mergemind sandbox
mkdir -p .local/runtime
export PROWL_HOME="$PWD/.local/runtime"
python -m mergemind demo --no-browser
```

On Windows, activate with `.\.venv\Scripts\Activate.ps1` and set `$env:PROWL_HOME = (New-Item -ItemType Directory -Force .local/runtime).FullName` in PowerShell. The dashboard is at [127.0.0.1:8765](http://127.0.0.1:8765/), with [Blast Radius](http://127.0.0.1:8765/blast-radius) and the [walkthrough](http://127.0.0.1:8765/walkthrough) on the same server.

For live operation, copy [.env.example](.env.example) to the ignored `.env`. Set `PRODUCK_API_KEY`, `NVIDIA_API_KEY`, `PROWL_BACKEND=nvidia`, and `MERGEMIND_BLAST_ON_REVIEW=1`. The verified default NIM model is `nvidia/nemotron-3.5-super-vl-120b-a12b`. Run `python -m mergemind watch --repo <local-checkout>`. Authenticate GitHub CLI separately for the inherited private GitHub watcher if needed. The example is replay-first and keeps remote publication disabled. [Runtime and deployment guidance](docs/DEPLOYMENT.md)

| Mode | Evidence behavior |
| --- | --- |
| Local | Pinned repository and signed local evidence |
| Replay | Recorded decisions or controlled fixtures with no provider calls |
| Live | Fresh Produck and model calls. Failed, unavailable, and uncorrelated evidence remains partial |

## Reproduce the final demo

With Docker ready and the two keys configured, run:

```bash
python -m mergemind.public_demo --live --output .local/demo-public
```

Use a new output directory. The demo creates a disposable checkout and changes `requests` from 2.32.5 to 2.19.1. A sandboxed review automatically starts the live investigation. Both assessments use the same pinned commits and signed review. The command prints the private runtime and report IDs and creates a separate static export suitable for review. Run without `--live` for the same local assessment with no hosted requests. See [Phase 7 verification](docs/PHASE_7.md) for observed calls, scores, timing and the signed export procedure.

The Phase 6 verified comparison was **24/100, security evidence required**, locally and **66/100, security review required**, after live OSV evidence. Static imports indicated potential impact to `shop/http_client.py` and suggested `tests/test_http_client.py`. Advisory matches establish the affected package version. Application exploitability requires separate evidence.

The public demo presents the Phase 7 investigation pair with an interactive dependency path, risk comparison, vulnerability findings, and a separately signed evidence download. The live assessment was recorded during an authenticated run. Opening the public page does not execute agents or providers. See the [Windows deployment and verification guide](docs/DEPLOYMENT.md) and [submission checklist](docs/SUBMISSION.md).

## Tests and operational limits

```bash
python -m pytest -q -rs
python -m mergemind judge
python -m mergemind audit --all --strict
```

GitHub public repository reads are verified. Managed GitHub reads remain blocked. Dependency support covers exact versions in common Python manifests and lockfiles plus npm manifests and npm lockfiles. Unresolved ranges, other lockfile formats, runtime imports, and incomplete provider coverage can leave gaps. Merge readiness is advisory.

The live dashboard is a single-operator loopback application. Its local browser token protects operator actions against cross-origin requests. Keep the operator service private and use the static projection for a public demo.

## Attribution and original contributions

MergeMind starts from the MIT-licensed [prOwl snapshot](https://github.com/TushxrTxndon/prOwl/tree/4e3c12aff25c8057449614628fdf5b12e9072f53).

- **Inherited from prOwl** — watcher, agent, PR and CI workflows, issue triage, test isolation, security gates, signed traces, judge, and historical fixtures.
- **Original MergeMind contributions** — redesigned workspaces, hosted Produck integration, dependency and import graphs, OSV advisory correlation, evidence-backed NIM review, and the controlled security demonstration.

[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Architecture notes](docs/ARCHITECTURE.md)
