"""Loopback-only storage and backend processes for the workerd browser test."""
import http.client
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from mergemind.__main__ import load_env


def serve_storage():
    import fakeredis

    redis = fakeredis.FakeRedis(decode_responses=True)
    prefix = "mergemind:browser-test:"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            key = self.path.removeprefix("/get/")
            self.reply(["GET", key], [key])

        def do_POST(self):
            command = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            name = command[0]
            if name == "EVAL":
                keys = command[3:3 + command[2]]
            elif name in {"LRANGE", "SET"}:
                keys = [command[1]]
            else:
                self.send_error(400)
                return
            self.reply(command, keys)

        def reply(self, command, keys):
            if not keys or not all(key.startswith(prefix) for key in keys):
                self.send_error(400)
                return
            try:
                result = redis.execute_command(*command)
                body = json.dumps({"result": result}).encode()
                status = 200
            except Exception:
                body = b'{"error":"local Redis command failed"}'
                status = 500
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", 8793), Handler).serve_forever()


def serve_backend():
    load_env()
    from mergemind import cloud_api, cloud_upstash

    if os.environ.get("MERGEMIND_BROWSER_TEST_PROVIDER_FAULT") == "1":
        from mergemind.produck.client import Client
        from mergemind.produck.transport import Response

        def fail_provider(*_args):
            Path(os.environ["PROWL_HOME"], "provider-fault-observed").touch()
            return Response(503, b'{"error":"controlled test outage"}', "0")

        Client.from_environment = classmethod(
            lambda cls, *, mode: cls("loopback-test-key", mode=mode, request=fail_provider)
        )

    def connect(host, **options):
        assert host == "browser-test.upstash.io"
        return http.client.HTTPConnection("127.0.0.1", 8793, **options)

    # Redirect only the test storage adapter. Provider HTTP clients are untouched.
    cloud_upstash.http = SimpleNamespace(client=SimpleNamespace(
        HTTPSConnection=connect, HTTPException=http.client.HTTPException,
    ))
    cloud_api.serve("127.0.0.1", 8792)


if __name__ == "__main__":
    if os.environ.get("MERGEMIND_BROWSER_TEST_MODE") == "storage":
        serve_storage()
    else:
        serve_backend()
