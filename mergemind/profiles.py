"""Execution profiles: LOCAL_FULL (existing operator) and CLOUD_LITE (daemon-less cloud).

MERGEMIND_PROFILE=LOCAL_FULL   -- existing private operator behaviour (Docker, shell, watcher, dashboard)
MERGEMIND_PROFILE=CLOUD_LITE   -- secure cloud profile: no Docker, no shell, no untrusted code execution,
                                  Produck read-only, NVIDIA reasoning, OSV, static analysis, signed evidence.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

LOCAL_FULL = "LOCAL_FULL"
CLOUD_LITE = "CLOUD_LITE"

_VALID_PROFILES: frozenset[str] = frozenset({LOCAL_FULL, CLOUD_LITE})


def profile() -> str:
    """Return the active execution profile. Defaults to LOCAL_FULL."""
    value = os.environ.get("MERGEMIND_PROFILE", LOCAL_FULL).strip().upper()
    if value not in _VALID_PROFILES:
        return LOCAL_FULL
    return value


def is_cloud_lite() -> bool:
    return profile() == CLOUD_LITE


def is_local_full() -> bool:
    return profile() == LOCAL_FULL


@dataclass(frozen=True)
class ProfileCapabilities:
    """Capabilities advertised for the active profile."""

    profile: str
    docker: bool
    shell: bool
    untrusted_code_execution: bool
    operator_dashboard: bool
    produck_readonly: bool
    nvidia_reasoning: bool
    osv_intelligence: bool
    static_analysis: bool
    risk_scoring: bool
    signed_evidence: bool
    public_api: bool


def capabilities() -> ProfileCapabilities:
    """Return the capability set for the active profile."""
    prof = profile()
    if prof == LOCAL_FULL:
        return ProfileCapabilities(
            profile=LOCAL_FULL,
            docker=True,
            shell=True,
            untrusted_code_execution=True,
            operator_dashboard=True,
            produck_readonly=True,
            nvidia_reasoning=True,
            osv_intelligence=True,
            static_analysis=True,
            risk_scoring=True,
            signed_evidence=True,
            public_api=False,
        )
    return ProfileCapabilities(
        profile=CLOUD_LITE,
        docker=False,
        shell=False,
        untrusted_code_execution=False,
        operator_dashboard=False,
        produck_readonly=True,
        nvidia_reasoning=True,
        osv_intelligence=True,
        static_analysis=True,
        risk_scoring=True,
        signed_evidence=True,
        public_api=True,
    )


def require_cloud_lite() -> None:
    """Raise if not running in CLOUD_LITE profile."""
    if not is_cloud_lite():
        raise RuntimeError(f"operation requires CLOUD_LITE profile, active: {profile()}")


def require_local_full() -> None:
    """Raise if not running in LOCAL_FULL profile."""
    if not is_local_full():
        raise RuntimeError(f"operation requires LOCAL_FULL profile, active: {profile()}")
