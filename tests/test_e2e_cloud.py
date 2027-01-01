"""End-to-end local verification of the CLOUD_LITE API server.

Upstash is required for persistent quotas. This test sets mock Upstash env
vars so the server starts, then verifies endpoints that work without live
storage (health, capabilities, auth) and confirms fail-closed behavior
for investigation endpoints when Upstash is unreachable.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

# Set env var BEFORE importing cloud_security so key material matches the server
os.environ["MERGEMIND_CLOUD_API_KEY"] = "test-api-key-12345"
os.environ["MERGEMIND_PROFILE"] = "CLOUD_LITE"
# Mock Upstash env vars so the server starts (Upstash is required).
os.environ["MERGEMIND_UPSTASH_REST_URL"] = "https://mock.upstash.io"
os.environ["MERGEMIND_UPSTASH_REST_TOKEN"] = "mock-token"

from mergemind import cloud_security

BASE = "http://127.0.0.1:18766"


def req(method, path, headers=None, body=None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    if headers:
        for k, v in headers.items():
            r.add_header(k, v)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def main():
    env = {**os.environ}
    env["MERGEMIND_ALLOWED_ORIGIN"] = "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"
    env["MERGEMIND_STORAGE_DIR"] = "/tmp/mergemind-cloud-state-e2e"

    proc = subprocess.Popen(
        [sys.executable, "-m", "mergemind", "serve-cloud", "--host", "127.0.0.1", "--port", "18766"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    # Wait for server to start
    time.sleep(3)
    if proc.poll() is not None:
        stdout, stderr = proc.communicate()
        print("SERVER FAILED TO START")
        print("STDOUT:", stdout)
        print("STDERR:", stderr)
        sys.exit(1)

    print("Server started, testing endpoints...\n")

    valid_token = cloud_security.make_api_token("session-e2e")
    auth_headers = {"X-API-Key": valid_token, "Origin": "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev"}

    passed = 0
    failed = 0

    def check(name, condition, detail=""):
        nonlocal passed, failed
        if condition:
            print(f"  PASS: {name}")
            passed += 1
        else:
            print(f"  FAIL: {name} {detail}")
            failed += 1

    # 1. Health endpoint (no auth)
    print("1. Health endpoint:")
    status, body = req("GET", "/health")
    check("status 200", status == 200, f"got {status}")
    check("profile CLOUD_LITE", body.get("profile") == "CLOUD_LITE", f"got {body.get('profile')}")
    print()

    # 2. Capabilities endpoint (no auth)
    print("2. Capabilities endpoint:")
    status, body = req("GET", "/capabilities")
    check("status 200", status == 200, f"got {status}")
    check("docker False", body.get("docker") is False, f"got {body.get('docker')}")
    check("shell False", body.get("shell") is False, f"got {body.get('shell')}")
    check("public_api True", body.get("public_api") is True, f"got {body.get('public_api')}")
    print()

    # 3. Unauthorized access rejection
    print("3. Unauthorized access rejection:")
    status, body = req("POST", "/investigations", body={"repo_slug": "octocat/Hello-World"})
    check("status 401", status == 401, f"got {status}")
    print()

    # 4. Fail-closed: investigation creation rejected when Upstash unavailable
    print("4. Fail-closed: investigation creation rejected (Upstash unavailable):")
    status, body = req("POST", "/investigations", headers=auth_headers, body={"repo_slug": "octocat/Hello-World"})
    check("status 503", status == 503, f"got {status}")
    check("error type StorageUnavailable", body.get("type") == "StorageUnavailable", f"got {body.get('type')}")
    print()

    # 5. Non-existent investigation (auth required, no storage access)
    print("5. Non-existent investigation:")
    status, body = req("GET", "/investigations/nonexistent-id", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 6. Invalid investigation ID (traversal blocked before storage)
    print("6. Invalid investigation ID:")
    status, body = req("GET", "/investigations/../etc/passwd", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 7. Disallowed route
    print("7. Disallowed route:")
    status, body = req("GET", "/api/dashboard", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 8. Wrong origin (CORS)
    print("8. Wrong origin (CORS):")
    status, body = req("GET", "/health", headers={"Origin": "https://evil.example.com"})
    # Public endpoint - CORS enforced by Worker gateway, not the API server
    print("   (Public endpoint - CORS enforced by Worker gateway)")
    print()

    # Shutdown server
    proc.terminate()
    proc.wait()

    print(f"Results: {passed} passed, {failed} failed")
    if failed > 0:
        sys.exit(1)
    print("\nAll end-to-end tests PASSED!")


if __name__ == "__main__":
    main()
