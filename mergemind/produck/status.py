"""Credential-free connection summaries for the operator dashboard."""
from concurrent.futures import ThreadPoolExecutor
import threading
import time

from mergemind.produck.client import Client
from mergemind.produck.policy import STATUS_OPERATIONS, ProduckError
from mergemind.trace import Cancelled, assert_live, epoch

CONNECT_URL = "https://agentic.tryproduck.com/dashboard"
_PROVIDERS = ("github", "sentry", "vercel")


class ProviderStatus:
    def __init__(self, client: Client):
        self._client = client
        self._lock = threading.Lock()
        self._cached: tuple[int, float, dict] | None = None

    def _snapshot(self, router: str, providers: dict | None = None) -> dict:
        return {"mode": self._client.mode, "configured": self._client.configured,
                "router": router, "connect_url": CONNECT_URL,
                "providers": providers if providers is not None else {name: {"state": "not_checked"} for name in _PROVIDERS}}

    def get(self) -> dict:
        if self._client.mode == "replay":
            return self._snapshot("replay")
        if not self._client.configured:
            return self._snapshot("not_configured")
        try:
            run_epoch = epoch()
            assert_live(run_epoch, "Produck status")
        except Cancelled:
            return self._snapshot("paused")
        if self._cached and self._cached[0] == run_epoch and self._cached[1] > time.monotonic():
            return self._cached[2]
        if not self._lock.acquire(blocking=False):
            return self._snapshot("checking")
        try:
            result = self._refresh(run_epoch)
            assert_live(run_epoch, "Produck status")
            self._cached = (run_epoch, time.monotonic() + 30, result)
            return result
        except Cancelled:
            return self._snapshot("paused")
        finally:
            self._lock.release()

    def _refresh(self, run_epoch: int) -> dict:
        try:
            catalog = {row["id"] for row in self._client.services(run_epoch=run_epoch)}
        except ProduckError as exc:
            return self._snapshot(exc.code)

        def check(name: str) -> tuple[str, dict]:
            provider = name.split(".", 1)[0]
            if provider not in catalog:
                return provider, {"state": "not_listed"}
            try:
                route = self._client.inspect(name, run_epoch=run_epoch)
            except ProduckError as exc:
                return provider, {"state": "check_failed", "error": exc.code, "operation": name}
            return provider, {"state": route["auth_status"], "auth_policy": route["auth_policy"], "operation": name}

        with ThreadPoolExecutor(max_workers=len(STATUS_OPERATIONS)) as pool:
            return self._snapshot("ok", dict(pool.map(check, STATUS_OPERATIONS)))
