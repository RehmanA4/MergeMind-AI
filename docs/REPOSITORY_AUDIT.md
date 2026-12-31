# prOwl repository audit

## Scope and provenance

Audited the public default-branch snapshot at commit `4e3c12aff25c8057449614628fdf5b12e9072f53` (2026-11-30). A shallow clone provided the complete tracked tree at that commit. The audit inventories all top-level areas, follows the production execution paths through source, and reviews test harnesses and representative recorded evidence. Historical revisions, every recorded run's contents, and binary artwork were outside the code audit. [Pinned source tree](https://github.com/TushxrTxndon/prOwl/tree/4e3c12aff25c8057449614628fdf5b12e9072f53)

| Tracked area | Files | Purpose |
| --- | ---: | --- |
| `prowl/` | 35 | 28 Python modules and 7 static UI assets |
| `tests/` | 396 | Pytest tests, synthetic fixtures, evals, live recordings and evidence |
| `docs/` | 51 | Architecture, review design, site and published traces |
| `examples/` | 19 | Sample shop application, event examples and replay inputs |
| `.github/` | 2 | Main CI and hosted read-only PR proof |
| Root and `traces/` | 13 | Project configuration, license, docs, dependency files and trace directory |
| **Total** | **516** | Tracked snapshot |

## Implementation

| Component | Behavior observed in source |
| --- | --- |
| CLI and configuration | `__main__.py` wires setup, execution, watch, preview, audit, replay and benchmark commands. Runtime state lives under `PROWL_HOME`. |
| Work intake | `github.py` uses Git and the `gh` CLI to mirror configured repositories, synchronize open PR heads and bases, and collect issues and failed Actions runs. `sentinel.py` watches local refs, verifies candidate regressions with a second run and tracks branch and merge-base changes. `daemon.py` validates file-inbox events, claims them on disk, prioritizes CI failures and handles retry/recovery. |
| Agent loop | `agent.py` owns a bounded model/tool loop and dispatches a limited tool set. `models.py` implements Anthropic, Claude Code, Treg, OpenAI-compatible and scripted/replay backends. `memory.py` stores concise repository-local history. |
| Workspace and gates | `tools.py` materializes a disposable exact-ref tree, implements bounded reads/edits and fixed test runners, records test counts and failure IDs, and produces local reports or proposed changes. `guard.py` constrains paths, protected edits, patch size, outbound text, branch namespace and GitHub calls. A proposal needs a passing result for its current tree. The daemon subsequently re-tests the candidate branch in a clean checkout. |
| PR review | `review.py` and `tools.py` obtain change inventory and paged patches from pinned commits, load bounded path guidance from the merge base, map right/left diff anchors, and track coverage. The review compares comparable head/base test failures and surfaces unavailable or partial evidence. A cosmetic fixup uses an agent-owned branch and constrained proof. |
| Isolation | GitHub-triggered tests require Docker. The container test process uses no network, read-only source, non-root execution, dropped capabilities and resource limits. Controlled dependency images use base-side manifests. The supported Docker test paths are Python/pytest, Node/npm and Go. Local execution also has Linux namespace and host modes. |
| Publication and cancellation | Explicit publication enables GitHub writes, with optional operator approval. Allowed actions are tightly scoped to draft PRs, reviews, issues, issue comments and agent branch creation. Review publication rechecks the live snapshot. Publication intent is journaled before dispatch and uncertain deliveries are held for reconciliation. `trace.py` carries cancellation epochs and signed, chained run records. Stop invalidates an older run's future actions. An upstream write already accepted can remain visible. |
| Operator UI | `dashboard.py` serves the local monitor and walkthrough via the standard-library HTTP server on loopback. It exposes queue state, run detail, Stop/Resume and publication approval. `site.py` exports demonstration assets. |

[production package](https://github.com/TushxrTxndon/prOwl/tree/4e3c12aff25c8057449614628fdf5b12e9072f53/prowl), [architecture](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/docs/ARCHITECTURE.md), [review design](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/docs/review-design.md), [documented boundaries](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/SAFETY.md).

## Dependencies and license

- Python 3.12 or later. `pyproject.toml` pins Anthropic 2.14.0 and pytest 9.2.0. The CI dependency group adds Ruff 0.14.0 and Graphify. `requirements.txt` supplies looser bounds, while CI installs the hash-pinned `requirements.lock` including transitives.
- Git is central to snapshots and patch verification. Live GitHub mode uses `gh` plus configured GitHub access. Docker is required for GitHub-triggered verification. Graphify is optional at runtime for local dependency inspection, with a Python AST fallback. The selected live inference backend determines its own credentials or CLI needs.
- The repository declares MIT, copyright 2026 The prOwl team. The license requires the notice and permission text to accompany copies or substantial portions. Bundled third-party fixtures have their own notices. This audit contains independent summaries and references. [License at the audited commit](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/LICENSE)

## Tests and evidence

- The checked-out tree has 17 `test_*.py` modules. The suite covers guardrails, model adapters, local end-to-end runs, GitHub adapter and publication recovery, review behavior, monitor, sandboxing, cancellation and replay. The CI workflow tests Ubuntu on Python 3.12/3.13 and Windows on 3.12. Linux adds seeded guard checks, Docker tests and the judge harness.
- The separate hosted proof accepts an open public PR, uses a read-only GitHub token, runs a checks-only comparison and verifies the generated receipt. It runs without a model and publishes a workflow artifact. [CI and proof workflows](https://github.com/TushxrTxndon/prOwl/tree/4e3c12aff25c8057449614628fdf5b12e9072f53/.github/workflows)
- The upstream ledger reports 131 recorded runs, 105 with intact hash chains and 26 legacy unchained runs. It includes live GitHub traces, held-out reviews, stop/restart drills, repeats and historical fixes. These are upstream evidence. The local run below is the independent verification performed during Phase 0. [Recorded run ledger](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/tests/LEDGER.md)

### Local verification

| Check | Result |
| --- | --- |
| Python source parsing | All 53 Python files under the package, tests and examples parsed on Python 3.12.10. |
| Pytest discovery | 260 tests collected. |
| Initial full pytest run | Stopped after multiple failures. Focused reruns using the default sandbox temp path reproduced a Git worktree setup error before the agent loop. |
| Model protocol and test-count checks | 10 passed after using a short, dedicated temp directory and disabling unrelated host pytest plugin autoload. This includes the end-to-end Treg protocol test that previously failed during workspace setup. |
| Docker and Ruff | Docker CLI was installed, but the Linux daemon pipe was unavailable. Ruff was absent. Hosted CI and live model/GitHub publishing were outside this local verification. |
| Focused worktree and sandbox tests | 4 passed and 5 Docker-dependent checks skipped. The CI repair-to-verified-branch case passed with the dedicated temp directory. A broader end-to-end and guardrail rerun was stopped before a suite summary. |
