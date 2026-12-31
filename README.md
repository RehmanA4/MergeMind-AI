# MergeMind AI

MergeMind AI is an engineering agent that monitors CI failures, reviews pull requests and triages issues. It isolates test execution, verifies repairs in a clean checkout, and records evidence for maintainers. The working baseline derives from prOwl. [Third-party notices and attribution](THIRD_PARTY_NOTICES.md)

## Run locally

Install Python 3.12+, Git and Docker Desktop with a running Linux engine. From this checkout on Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m mergemind sandbox
$env:PROWL_HOME = (New-Item -ItemType Directory -Force -Path .local/runtime).FullName
$env:PROWL_SANDBOX = 'docker'
$env:PROWL_SANDBOX_STRICT = '1'
$env:PROWL_GITHUB_PUBLISH = '0'
.\.venv\Scripts\python.exe -m mergemind demo --no-browser
```

The monitor is at [127.0.0.1:8765](http://127.0.0.1:8765/) and the [walkthrough](http://127.0.0.1:8765/walkthrough) uses the same server. The demo runs scripted decisions against real Git and tests. It needs no API key. Use `python -m mergemind --help` for the CLI or install the source checkout with `python -m pip install -e . --no-deps` to use the `mergemind` command. Run the demo and judge from the source checkout so examples and tracked evidence are available.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe -m mergemind judge
.\.venv\Scripts\python.exe -m mergemind audit --all --strict
```

On Windows, point the test process's `TEMP` and `TMP` at a short writable directory outside the checkout. The audit tests check that fixture key location. The judge's Git-hook and loopback tests need a normal Windows shell with Docker access for Docker-specific checks.

For live operation, authenticate `gh`, configure one supported inference backend from [.env.example](.env.example), and start with `python -m mergemind preview owner/repo 123 --checks-only` against an authorized repository. The GitHub watcher stages output by default. Existing `PROWL_*` settings remain supported to preserve runtime configuration. [Architecture](docs/ARCHITECTURE.md) · [Safety](SAFETY.md) · [Review design](docs/review-design.md)

## Project layout

| Path | Responsibility |
| --- | --- |
| `mergemind/` | CLI, agent, events, watcher, GitHub and model adapters, workspace tools and audit |
| `mergemind/web/` | Loopback HTTP server, frontend assets, review presentation and static evidence export |
| `mergemind/verification/` | Judge, replay scenarios, benchmarks and cancellation drills |
| `examples/` and `tests/` | Demo, replay recordings, tests and archived evidence |
| `docs/` | Architecture, migration record and Phase 0 reports |

[Phase 2 migration and Blast Radius Intelligence extension points](docs/PHASE_2.md) · [Pinned upstream README and historical demos](https://github.com/TushxrTxndon/prOwl/blob/4e3c12aff25c8057449614628fdf5b12e9072f53/README.md)
