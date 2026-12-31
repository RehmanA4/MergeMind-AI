# Phase 2 independent product baseline

## Repository and recovery

The independent repository starts on `main` with a new local root commit and no upstream parent or configured remote. The pinned input was prOwl commit `4e3c12aff25c8057449614628fdf5b12e9072f53`. [Third-party notices](../THIRD_PARTY_NOTICES.md) preserve the source URL, copyright, MIT license and CC BY 4.0 fixture attribution. The archived prOwl workflows, code and evidence remain attributable to prOwl. No organizer permission was independently verified.

The verified local backup contains a complete Git bundle, a hashed copy of all 522 Phase 1 working-tree files, the previous Git metadata, original package directory and previous synthetic demo repository. The local `.env` was excluded from the backup and Git, and remained in place, ignored and untracked. The five Phase 0 reports were preserved byte-for-byte. Original Phase 1 runtime traces and their key remain in the ignored `.local/live/` directory. Phase 2 uses `.local/phase2-live/`.

For recovery, clone the backup bundle into a separate empty directory and overlay its `worktree/` snapshot to restore the Phase 1 local changes. Use the preserved package, demo and Git metadata as additional recovery sources. Recreate the virtual environment from the lockfile and use the original secret file only on the authorized machine.

## Layout and migration

```text
mergemind/
  __main__.py           CLI and command dispatch
  agent.py, daemon.py    Agent loop, validated queue and watcher
  github.py, models.py   GitHub and inference adapters
  review.py, tools.py    Pinned review context and isolated workspace tools
  guard.py, trace.py     Policy, Stop epochs and audit verification
  web/
    dashboard.py        Loopback pages and JSON API
    presentation.py     Review presentation
    site.py             Read-only static export
    static/             Existing monitor and walkthrough assets
  verification/         Judge, scenarios, benchmarks and Stop drills
examples/                Demo repo, event inputs and replay histories
tests/                   Automated tests, fixtures and recorded evidence
docs/                    Architecture, Phase 0 reports and baseline records
.github/workflows/        CI and read-only PR proof
THIRD_PARTY_NOTICES.md    Upstream and fixture attribution
```

- The import namespace is `mergemind`, the distribution is `mergemind-ai`, and both `python -m mergemind` and the installed editable `mergemind` entry point work. Module references in CI, subprocess commands, monkeypatch targets, tests and operator docs were migrated. The demo and judge use the checkout's examples and tracked evidence.
- The Docker base sandbox tag is `mergemind-sandbox:py3.12-pytest9.2`, with dependency-image tags in the `mergemind-env:` namespace. The local base image was retagged to the same image ID. Network isolation, unprivileged execution, read-only source mounts, CPU/memory limits and strict-mode behavior are inherited.
- `PROWL_*` settings, the `prowl/` branch namespace, the GitHub self-post marker, review policy filename, request-token wire format, signing key location and trace domain were retained for compatibility. Historical exports retain prOwl attribution. New in-app pages and generated reports use MergeMind branding.
- The root app retains a file-backed queue, state and outbox. There is no separate database service or frontend build. The independent structure preserves publication gates and supports strict verification of the original evidence.

## Running service and verification

| Surface | Location |
| --- | --- |
| Monitor | [http://127.0.0.1:8765/](http://127.0.0.1:8765/) |
| Walkthrough | [http://127.0.0.1:8765/walkthrough](http://127.0.0.1:8765/walkthrough) |
| Backend API | [http://127.0.0.1:8765/api/state](http://127.0.0.1:8765/api/state), plus run detail and the existing operator routes |
| Runtime mode | Strict Docker sandbox, offline replay, remote publishing disabled |

The live smoke test verified monitor and walkthrough HTML, all five frontend assets, CI repair and independent Docker verification, PR review, local issue triage and outbox/trace reads. It verified Stop/Resume, rejection of requests without the operator token, invalid issue/run input, and refusal to approve publication while publishing was disabled.

| Check | Result |
| --- | --- |
| Editable CLI and dependency consistency | Installed, help verified, and `pip check` passed. |
| Ruff CI rules and changed JavaScript syntax | Passed. |
| Full 260-case pytest suite | 259 passed and one Linux-only network namespace test skipped after a focused rerun. One test inherited a Stop state from an earlier watcher test in a parallel shard. The guard refused to post, and the original test passed in a fresh runtime. No guard or test assertion was weakened. |
| Keyless judge | Passed 10/10 scenarios and 44/44 checks, including the real Git commit Stop proof, strict audit, archived evidence ledger and Trap Pack checks. |
| Existing and new audit data and export | The renamed CLI passed strict audit for all Phase 1 and Phase 2 local run traces. The new exporter produced three fresh run records. All three demo runs reported Docker mode. Compared 429 archival, notice and report files byte-for-byte with the backup. |

The intentionally broken example fixture remains the input to the automated repair demo. Live GitHub and model calls require an authorized GitHub CLI session and one configured inference backend. The Produck key remains local. Managed GitHub and secondary-provider routes require their own Produck connections. No GitHub writes were needed to verify this phase.

## Blast Radius Intelligence extension points

| Existing seam | Intended use |
| --- | --- |
| `daemon.handle_claimed_event` and GitHub PR snapshot metadata | After a validated PR event is persisted, dispatch a separate read-only analysis job keyed by repository, PR, head SHA and merge-base SHA. Preserve ordinary review and recovery behavior. |
| `review.changes`, `review.patch` and `Workspace.who_uses` | Reuse immutable change inventory and symbol dependency lookup (Graphify or the AST fallback). Record exact paths, graph evidence and gaps. Distinguish observed edges from inferred impact. |
| `github.py` and a future server-side Produck connector | Correlate CI and external evidence by immutable identifiers. Use allowlisted, scoped reads and keep provider credentials on the server. Represent unavailable, stale or truncated provider responses explicitly. |
| Outbox, traces and `web/dashboard.py` | Store a separate analysis result with impacted modules, evidence citations, confidence basis, and suggested verification steps. Expose an additive read view through the web package. Keep existing audit and publication gates in charge of upstream actions. |

The extension contract is documented here for future implementation. This phase contains no new dependency-graph workflow, Produck connector or premium redesign.
