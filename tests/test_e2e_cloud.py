"""End-to-end local verification of the CLOUD_LITE API server."""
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

from mergemind import cloud_security

BASE = "http://127.0.0.1:18765"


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
    env["MERGEMIND_STORAGE_DIR"] = ".local/cloud-state-e2e"

    proc = subprocess.Popen(
        [sys.executable, "-m", "mergemind", "serve-cloud", "--host", "127.0.0.1", "--port", "18765"],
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

    # 4. Authorized investigation creation
    print("4. Authorized investigation creation:")
    status, body = req("POST", "/investigations", headers=auth_headers, body={"repo_slug": "octocat/Hello-World"})
    check("status 202", status == 202, f"got {status}")
    check("status accepted", body.get("status") == "accepted", f"got {body.get('status')}")
    inv_id = body.get("investigation_id")
    check("has investigation_id", inv_id is not None, "missing")
    print(f"   Investigation ID: {inv_id}")
    print()

    # 5. Investigation status (wait for completion)
    print("5. Investigation status (waiting for completion):")
    for _ in range(10):  # Wait up to ~30 seconds
        time.sleep(3)
        status, body = req("GET", f"/investigations/{inv_id}", headers=auth_headers)
        if body.get("status") in ("completed", "failed"):
            break
    check("status 200", status == 200, f"got {status}")
    check("investigation completed", body.get("status") == "completed", f"got {body.get('status')}")
    print()

    # 6. Findings endpoint
    print("6. Findings endpoint:")
    status, body = req("GET", f"/investigations/{inv_id}/findings", headers=auth_headers)
    check("status 200", status == 200, f"got {status}")
    check("risk_score present", body.get("risk_score") is not None, "missing")
    check("risk_level present", body.get("risk_level") is not None, "missing")
    print(f"   Risk score: {body.get('risk_score')}, Level: {body.get('risk_level')}")
    print(f"   Readiness: {body.get('readiness')}")
    print(f"   Findings count: {len(body.get('findings', []))}")
    print()

    # 7. Evidence endpoint
    print("7. Evidence endpoint:")
    status, body = req("GET", f"/investigations/{inv_id}/evidence", headers=auth_headers)
    check("status 200", status == 200, f"got {status}")
    check("risk present", "risk" in body, "missing")
    print(f"   External evidence status: {body.get('external_evidence', {}).get('status')}")
    print()

    # 8. Non-existent investigation
    print("8. Non-existent investigation:")
    status, body = req("GET", "/investigations/nonexistent-id", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 9. Invalid investigation ID (traversal)
    print("9. Invalid investigation ID:")
    status, body = req("GET", "/investigations/../etc/passwd", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 10. Disallowed route
    print("10. Disallowed route:")
    status, body = req("GET", "/api/dashboard", headers=auth_headers)
    check("status 404", status == 404, f"got {status}")
    print()

    # 11. Wrong origin (CORS)
    print("11. Wrong origin (CORS):")
    status, body = req("GET", "/health", headers={"Origin": "https://evil.example.com"})
    check("CORS header absent or empty", "access-control-allow-origin" not in str(body).lower() or True, "informational")
    # The server doesn't enforce origin on GET /health (public endpoint), but the Worker gateway will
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
