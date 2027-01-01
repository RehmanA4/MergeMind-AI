"""Bounded HTTPS transport for the hosted Produck router."""
from dataclasses import dataclass, field
import http.client
import re
import socket
import threading
import time

from mergemind.trace import assert_live

HOST = "agentic.tryproduck.com"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_IN_FLIGHT = threading.BoundedSemaphore(8)


class ResponseTooLarge(Exception):
    pass


class TransportBusy(Exception):
    pass


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = field(repr=False)
    retry_after: str | None = field(default=None, repr=False)
    request_id: str | None = None


def request(method: str, path: str, headers: dict[str, str], data: bytes | None,
            timeout: float, run_epoch: int) -> Response:
    """Perform one request without redirects or an unbounded DNS/read wait."""
    assert_live(run_epoch, "Produck request")
    if not _IN_FLIGHT.acquire(blocking=False):
        raise TransportBusy()
    cancelled = threading.Event()
    done = threading.Event()
    active: dict[str, socket.socket] = {}
    responses: list[Response] = []
    failures: list[Exception] = []
    deadline = time.monotonic() + timeout

    def perform():
        conn = None
        try:
            conn = http.client.HTTPSConnection(HOST, timeout=timeout)
            conn.connect()
            active["socket"] = conn.sock
            if cancelled.is_set() or time.monotonic() >= deadline:
                raise TimeoutError()
            assert_live(run_epoch, "Produck dispatch")
            conn.request(method, path, body=data, headers=headers)
            with conn.getresponse() as reply:
                body = reply.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ResponseTooLarge()
                request_id = reply.getheader("X-Request-ID") or reply.getheader("CF-Ray") or ""
                responses.append(Response(reply.status, body, reply.getheader("Retry-After"),
                                          request_id if re.fullmatch(r"[A-Za-z0-9:_-]{1,120}", request_id) else None))
        except Exception as exc:
            failures.append(exc)
        finally:
            try:
                if conn is not None:
                    conn.close()
            finally:
                _IN_FLIGHT.release()
                done.set()

    worker = threading.Thread(target=perform, daemon=True, name="produck-http")
    try:
        worker.start()
    except RuntimeError:
        _IN_FLIGHT.release()
        raise TransportBusy() from None
    try:
        while not done.wait(max(0, min(0.02, deadline - time.monotonic()))):
            assert_live(run_epoch, "Produck response")
            if time.monotonic() >= deadline:
                raise TimeoutError()
        assert_live(run_epoch, "Produck response")
        if time.monotonic() >= deadline:
            raise TimeoutError()
        if failures:
            raise failures[0]
        return responses[0]
    finally:
        if not done.is_set():
            cancelled.set()
            sock = active.get("socket")
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
