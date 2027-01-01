"""Cloud investigation workflow for the CLOUD_LITE profile.

Runs genuine investigations using the existing investigation pipeline
(blast_radius, dependency_security, evidence_reasoning, Produck) without
Docker, without shell execution, and without running untrusted repository code.

The controlled dependency downgrade scenario (requests 2.32.5 -> 2.19.1) is
supported out of the box. Arbitrary public repositories are supported for
static, read-only analysis only.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import uuid
import threading
from pathlib import Path
from typing import Optional

from mergemind import blast_demo, investigator, trace, profiles
from mergemind.produck.client import Client
from mergemind.tools import scrubbed_env


class CloudInvestigationError(RuntimeError):
    pass


# The controlled public demo fixture.
CONTROLLED_REPO_SLUG = "octocat/Hello-World"
CONTROLLED_BASE = "199dbcfb235f91da9a02cdf9139444f1b07fe822"
CONTROLLED_HEAD = "baf5d8e824984235e8b9513f6f2773443c4b0a86"


class CloudInvestigation:
    """A single bounded investigation run in CLOUD_LITE mode."""

    def __init__(self, repo_slug: str, base: str, head: str,
                 client: Optional[Client] = None, run_epoch: Optional[int] = None, *, owner_session: str | None = None):
        profiles.require_cloud_lite()
        self.investigation_id = "blast-" + uuid.uuid4().hex
        self.repo_slug = repo_slug
        self.base = base
        self.head = head
        self.client = client
        self.run_epoch = run_epoch or trace.epoch()
        self.repo_path: Optional[Path] = None
        self._temp_dir: Optional[tempfile.TemporaryDirectory] = None
        self.report: Optional[dict] = None
        self.started = time.monotonic()
        self.status = "pending"
        self.error: Optional[str] = None
        self.owner_session = owner_session

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        self.status = "running"
        trace.assert_live(self.run_epoch, "cloud investigation start")

        try:
            self._prepare_repo()
            self._run_pipeline()
        except Exception:  # keep the investigation record even on failure
            self.status = "failed"
            self.error = "The investigation could not complete."
            trace.assert_live(self.run_epoch, "cloud investigation failure")
            raise
        finally:
            self._cleanup()

    def _prepare_repo(self) -> None:
        """Obtain a local, read-only copy of the repository for static analysis.

        No Docker, no shell execution of repo code, no test execution.
        """
        if self.repo_slug == CONTROLLED_REPO_SLUG:
            # Controlled public demo fixture: build locally without network.
            self._temp_dir = tempfile.TemporaryDirectory(prefix="mergemind-cloud-")
            dest = Path(self._temp_dir.name) / "repo"
            with blast_demo.demo_repo("security", self.run_epoch) as (repo, base, head):
                shutil.copytree(repo, dest)
            self.repo_path = dest
            # Override base/head with the controlled fixture's actual SHAs.
            self.base = base
            self.head = head
            return

        # Arbitrary public repo: shallow clone for static read-only analysis.
        self._temp_dir = tempfile.TemporaryDirectory(prefix="mergemind-cloud-")
        clone_dest = Path(self._temp_dir.name) / "repo"
        url = f"https://github.com/{self.repo_slug}.git"
        environment = scrubbed_env(Path(self._temp_dir.name))
        environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
        try:
            subprocess.run(
                ["git", "-c", "http.followRedirects=false", "clone", "--depth", "1", "--no-tags",
                 "--no-checkout", url, str(clone_dest)],
                capture_output=True, text=True, timeout=60, env=environment,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise CloudInvestigationError(f"could not clone repository: {exc}") from exc
        if not (clone_dest / ".git").is_dir():
            raise CloudInvestigationError(
                f"repository not found or inaccessible: {self.repo_slug}"
            )
        self.repo_path = clone_dest

    def _run_pipeline(self) -> None:
        if self.repo_path is None:
            raise CloudInvestigationError("no repository available for analysis")

        # Delegate to the existing investigation pipeline. This performs:
        #   1. Static blast-radius analysis (import impact, dependency paths)
        #   2. Produck public GitHub reads (repository, PR list)
        #   3. OSV exact-version vulnerability lookups
        #   4. NVIDIA Nemotron evidence-based reasoning
        #   5. Deterministic risk scoring
        #   6. Signed report generation
        client = self.client or Client.from_environment(mode="live")
        self.report = investigator.investigate(
            self.repo_path,
            self.base,
            self.head,
            public_repo=self.repo_slug,
            mode="live",
            run_epoch=self.run_epoch,
            client=client,
        )
        self.report["investigation_id"] = self.investigation_id
        self.report["profile"] = "CLOUD_LITE"
        self.status = "completed"

    def _cleanup(self) -> None:
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except OSError:
                pass
        self._temp_dir = None
        self.repo_path = None

    # -- serialization -----------------------------------------------------

    def summary(self) -> dict:
        return {
            "investigation_id": self.investigation_id,
            "repo_slug": self.repo_slug,
            "base": self.base,
            "head": self.head,
            "status": self.status,
            "error": self.error,
            "profile": "CLOUD_LITE",
            "duration_ms": round((time.monotonic() - self.started) * 1000),
        }

    def to_dict(self) -> dict:
        result = self.summary()
        if self.report is not None:
            result["report"] = self.report
        return result


# In-memory investigation registry (single-instance cloud service).
_INVESTIGATIONS: dict[str, CloudInvestigation] = {}
_INVESTIGATIONS_LOCK = threading.Lock()


def register(inv: CloudInvestigation) -> None:
    with _INVESTIGATIONS_LOCK:
        _INVESTIGATIONS[inv.investigation_id] = inv


def get(investigation_id: str) -> Optional[CloudInvestigation]:
    with _INVESTIGATIONS_LOCK:
        return _INVESTIGATIONS.get(investigation_id)


def get_owned(investigation_id: str, session_id: str) -> Optional[CloudInvestigation]:
    inv = get(investigation_id)
    return inv if inv is not None and inv.owner_session == session_id else None


def list_all(session_id: str | None = None) -> list[str]:
    with _INVESTIGATIONS_LOCK:
        return sorted(identifier for identifier, inv in _INVESTIGATIONS.items()
                      if session_id is None or inv.owner_session == session_id)
