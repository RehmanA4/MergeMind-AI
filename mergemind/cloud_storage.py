"""Durable storage for cloud quotas and evidence metadata.

Uses the local filesystem by default (suitable for Render Free's ephemeral
disk with the caveat that data is lost on redeploy). The storage interface is
pluggable so a free external datastore can be wired in later without changing
the security or investigation code.

All operations fail closed: if storage is unavailable, the API refuses
state-changing requests rather than silently allowing unlimited usage.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Optional


class StorageUnavailable(RuntimeError):
    """Raised when the durable store cannot be read or written."""


class CloudStorage:
    """File-backed storage for session quotas, global quota, and evidence metadata."""

    def __init__(self, base_dir: Optional[str] = None):
        if base_dir:
            self._base = Path(base_dir)
        else:
            self._base = Path(os.environ.get("MERGEMIND_STORAGE_DIR", ".local/cloud-state"))
        self._base.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, name: str) -> Path:
        # Block path traversal in storage file names.
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise StorageUnavailable("invalid storage key")
        return self._base / f"{name}.json"

    def read_session(self, session_id: str) -> Optional[str]:
        with self._lock:
            try:
                p = self._path(f"session-{session_id}")
                if not p.is_file():
                    return None
                return p.read_text(encoding="utf-8")
            except OSError as e:
                raise StorageUnavailable(f"cannot read session: {e}") from e

    def write_session(self, session_id: str, data: str) -> None:
        with self._lock:
            try:
                p = self._path(f"session-{session_id}")
                tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
                tmp.write_text(data, encoding="utf-8")
                os.replace(tmp, p)
            except OSError as e:
                raise StorageUnavailable(f"cannot write session: {e}") from e

    def read_global(self) -> Optional[str]:
        with self._lock:
            try:
                p = self._path("global-quota")
                if not p.is_file():
                    return None
                return p.read_text(encoding="utf-8")
            except OSError as e:
                raise StorageUnavailable(f"cannot read global quota: {e}") from e

    def write_global(self, data: str) -> None:
        with self._lock:
            try:
                p = self._path("global-quota")
                tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
                tmp.write_text(data, encoding="utf-8")
                os.replace(tmp, p)
            except OSError as e:
                raise StorageUnavailable(f"cannot write global quota: {e}") from e

    def write_evidence(self, investigation_id: str, data: str) -> None:
        with self._lock:
            try:
                p = self._path(f"evidence-{investigation_id}")
                tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
                tmp.write_text(data, encoding="utf-8")
                os.replace(tmp, p)
            except OSError as e:
                raise StorageUnavailable(f"cannot write evidence: {e}") from e

    def read_evidence(self, investigation_id: str) -> Optional[str]:
        with self._lock:
            try:
                p = self._path(f"evidence-{investigation_id}")
                if not p.is_file():
                    return None
                return p.read_text(encoding="utf-8")
            except OSError as e:
                raise StorageUnavailable(f"cannot read evidence: {e}") from e


_STORAGE: Optional[CloudStorage] = None


def storage() -> CloudStorage:
    global _STORAGE
    if _STORAGE is None:
        _STORAGE = CloudStorage()
    return _STORAGE
