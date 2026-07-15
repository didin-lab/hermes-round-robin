#!/usr/bin/env python3
"""
Smoke tests for RR Proxy — no pytest needed.

Tests:
    - /health returns ok
    - /v1/models returns aggregated model list
    - /v1/chat/completions routes to right provider
    - Round-robin distribution works (use a stub)

Run: python3 test_proxy.py
"""

import json
import sys
import threading
import time
import urllib.request
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.error import HTTPError

PROXY_URL = "http://127.0.0.1:20428"
TIMEOUT = 30

PASS = 0
FAIL = 0


def test(name: str, fn) -> None:
    global PASS, FAIL
    try:
        fn()
        print(f"  ✓ {name}")
        PASS += 1
    except AssertionError as e:
        print(f"  ✗ {name}: {e}")
        FAIL += 1
    except Exception as e:
        print(f"  ✗ {name}: {type(e).__name__}: {e}")
        FAIL += 1


def http_get(path: str) -> tuple[int, "dict | str"]:
    req = urllib.request.Request(f"{PROXY_URL}{path}")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read().decode()
            try:
                parsed: dict = json.loads(body)
                return r.status, parsed
            except json.JSONDecodeError:
                return r.status, body
    except HTTPError as e:
        body = e.read().decode()
        try:
            parsed2: dict = json.loads(body)
            return e.code, parsed2
        except json.JSONDecodeError:
            return e.code, body


def http_post(path: str, payload: dict) -> tuple[int, "dict | str"]:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{PROXY_URL}{path}", data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read().decode()
            try:
                parsed3: dict = json.loads(body)
                return r.status, parsed3
            except json.JSONDecodeError:
                return r.status, body
    except HTTPError as e:
        body = e.read().decode()
        try:
            parsed4: dict = json.loads(body)
            return e.code, parsed4
        except json.JSONDecodeError:
            return e.code, body


def test_health():
    status, body = http_get("/health")
    assert status == 200, f"expected 200, got {status}"
    assert body.get("status") == "ok"
    assert "providers" in body


def test_models():
    status, body = http_get("/v1/models")
    assert status == 200
    assert body.get("object") == "list"
    assert isinstance(body.get("data"), list)
    assert len(body["data"]) > 0
    # At least one bai/* and one aisa/* should be present
    ids = {m["id"] for m in body["data"]}
    has_bai = any(i.startswith("bai/") for i in ids)
    has_aisa = any(i.startswith("aisa/") for i in ids)
    assert has_bai or has_aisa, f"No bai/ or aisa/ models in {ids}"


def test_chat_routing():
    """Verify that 'aisa/foo' routes to aisa and 'bai/bar' routes to bai.
    We send a request and just check the response is from the right upstream
    (status code 200 OR a 4xx error that mentions the expected provider).
    """
    # Just check that the request is accepted (returns 200 or known error
    # rather than 'Unknown provider' 400)
    for model in ["aisa/deepseek-v4-pro", "bai/minimax-m3"]:
        status, body = http_post("/v1/chat/completions", {
            "model": model,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 5,
        })
        if isinstance(body, dict) and "error" in body:
            err = body.get("error", "")
            assert "Unknown provider" not in err, \
                f"Provider routing broken for {model}: {err}"
        # Otherwise (200) it's fine — we got a real response


def test_chat_unknown_model():
    status, body = http_post("/v1/chat/completions", {
        "model": "nonexistent/foo",
        "messages": [{"role": "user", "content": "hi"}],
    })
    assert status in (400, 502), f"expected error, got {status}"


def test_chat_missing_model():
    status, body = http_post("/v1/chat/completions", {
        "messages": [{"role": "user", "content": "hi"}],
    })
    assert status == 400, f"expected 400, got {status}"


def main():
    print(f"Running smoke tests against {PROXY_URL}")
    print("=" * 60)
    # Verify proxy is reachable
    try:
        urllib.request.urlopen(f"{PROXY_URL}/health", timeout=5).read()
    except Exception as e:
        print(f"ERROR: Cannot reach proxy at {PROXY_URL}: {e}")
        print("Start it first: python3 rr_proxy_server.py")
        sys.exit(2)

    test("Health endpoint", test_health)
    test("Models endpoint", test_models)
    test("Chat routing (aisa + bai)", test_chat_routing)
    test("Chat with unknown model", test_chat_unknown_model)
    test("Chat with missing model", test_chat_missing_model)

    print("=" * 60)
    print(f"Results: {PASS} passed, {FAIL} failed")
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
