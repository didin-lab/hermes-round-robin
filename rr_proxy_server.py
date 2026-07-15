#!/usr/bin/env python3
"""
Round-Robin LLM Proxy for Bai + Aisa — stdlib only.

Routes model requests across multiple API keys per provider using round-robin
distribution. Auto-retries on 429/503/empty body with the next key. Merges
DeepSeek-style `reasoning_content` into `content` for OpenAI compatibility.

Endpoints:
    GET  /health          — health check
    GET  /v1/models       — list all models (aggregated)
    POST /v1/chat/completions   — OpenAI-compatible chat (with provider/model routing)
    POST /v1/models       — proxy /v1/models to a specific provider

State file: /tmp/rr_proxy_state.json
"""

import datetime
import json
import os
import sys
import threading
import time
import traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

__version__ = "1.1.0"

# ── Config ──────────────────────────────────────────────
PORT = int(os.environ.get("RR_PROXY_PORT", "20428"))
HOST = os.environ.get("RR_PROXY_HOST", "127.0.0.1")
STATE_FILE = Path(os.environ.get("RR_PROXY_STATE", "/tmp/rr_proxy_state.json"))
MAX_RETRIES = int(os.environ.get("RR_PROXY_MAX_RETRIES", "3"))
REQUEST_TIMEOUT = int(os.environ.get("RR_PROXY_TIMEOUT", "120"))

# ── Logging ─────────────────────────────────────────────
LOG_LOCK = threading.Lock()


def log(level: str, msg: str) -> None:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    with LOG_LOCK:
        print(line, file=sys.stderr, flush=True)


# ── State ───────────────────────────────────────────────
def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception as e:
            log("ERROR", f"Failed to load state from {STATE_FILE}: {e}")
    return {
        "bai": {"keys": [], "base_url": "https://api.b.ai/v1", "models": []},
        "aisa": {"keys": [], "base_url": "https://api.aisa.one/v1", "models": []},
    }


STATE = load_state()
rr_counters = {p: 0 for p in STATE}
rr_lock = threading.Lock()


def get_next_key(provider: str) -> str | None:
    with rr_lock:
        keys = STATE.get(provider, {}).get("keys", [])
        if not keys:
            return None
        idx = rr_counters[provider] % len(keys)
        rr_counters[provider] += 1
        return keys[idx]


def get_all_models() -> list[str]:
    """Return all `provider/model` pairs in the proxy."""
    models = []
    for provider, data in STATE.items():
        for model in data.get("models", []):
            models.append(f"{provider}/{model}")
    return models


# ── Forwarding ──────────────────────────────────────────
def forward_request(provider: str, path: str, body: dict | None) -> tuple[int, dict | str]:
    """
    Forward a request to a provider using round-robin keys.
    Retries on 429, 503, and empty bodies up to MAX_RETRIES times.
    """
    provider_state = STATE.get(provider, {})
    keys = provider_state.get("keys", [])
    base_url = provider_state.get("base_url", "")

    if not keys:
        return 503, {"error": f"No keys configured for provider '{provider}'"}
    if not base_url:
        return 503, {"error": f"No base_url configured for provider '{provider}'"}

    max_retries = min(MAX_RETRIES, len(keys))
    last_error = None

    for attempt in range(max_retries):
        key = get_next_key(provider)
        if key is None:
            return 503, {"error": f"No keys available for provider '{provider}'"}

        # base_url already includes /v1, so path is relative
        url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
        data = json.dumps(body).encode() if body else None
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

        log("INFO", f"[{provider}] attempt {attempt + 1}/{max_retries} -> {url[:60]}")

        try:
            req = Request(url, data=data, headers=headers,
                          method="POST" if body else "GET")
            with urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                resp_body = resp.read().decode()
                if not resp_body.strip():
                    log("WARN", f"[{provider}] empty response body, retrying with next key")
                    last_error = "Empty response body"
                    continue
                log("INFO", f"[{provider}] {resp.status} OK ({len(resp_body)} bytes)")
                try:
                    return resp.status, json.loads(resp_body)
                except json.JSONDecodeError as e:
                    log("WARN", f"[{provider}] non-JSON response: {e}")
                    return resp.status, {"raw": resp_body, "warning": "non-JSON response"}

        except HTTPError as e:
            err_body = e.read().decode(errors="replace")[:200]
            last_error = f"HTTP {e.code}: {err_body}"
            if e.code in (429, 503):  # rate-limited or overload — try next key
                log("WARN", f"[{provider}] {e.code} (will retry): {err_body[:100]}")
                continue
            log("ERROR", f"[{provider}] {e.code} (fatal): {err_body[:100]}")
            return e.code, {"error": last_error}

        except URLError as e:
            last_error = f"URLError: {e.reason}"
            log("WARN", f"[{provider}] {last_error} (will retry)")
            continue

        except Exception as e:
            last_error = f"{type(e).__name__}: {str(e)[:200]}"
            log("ERROR", f"[{provider}] {last_error} (will retry)")
            continue

    return 502, {"error": f"All {max_retries} keys failed. Last: {last_error}"}


# ── Response fixes ──────────────────────────────────────
def fix_response(response) -> dict:
    """Merge DeepSeek-style `reasoning_content` into `content` for OpenAI compat."""
    if not isinstance(response, dict):
        return response
    for choice in response.get("choices", []):
        if not isinstance(choice, dict):
            continue
        msg = choice.get("message", {})
        if not isinstance(msg, dict):
            continue
        if not msg.get("content") and msg.get("reasoning_content"):
            msg["content"] = msg["reasoning_content"]
    return response


# ── HTTP server ─────────────────────────────────────────
class ProxyHandler(BaseHTTPRequestHandler):
    server_version = f"RR-Proxy/{__version__}"

    def log_message(self, format, *args):
        # Log to stderr via the helper so it's timestamped.
        log("ACCESS", f"{self.client_address[0]} {self.command} {self.path} - {format % args}")

    def _send_json(self, status: int, data) -> None:
        try:
            body = json.dumps(data).encode()
        except (TypeError, ValueError) as e:
            log("ERROR", f"Failed to encode response: {e}")
            body = json.dumps({"error": "Internal encoding error"}).encode()
            status = 500
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            log("WARN", f"Client {self.client_address[0]} disconnected before response sent")

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {
                "status": "ok",
                "version": __version__,
                "providers": {p: len(d.get("keys", [])) for p, d in STATE.items()},
                "models": {p: len(d.get("models", [])) for p, d in STATE.items()},
            })
        elif self.path == "/v1/models":
            models = get_all_models()
            self._send_json(200, {
                "object": "list",
                "data": [{"id": m, "object": "model", "owned_by": "rr-proxy"} for m in models],
            })
        else:
            self._send_json(404, {"error": "Not found",
                                  "endpoints": ["/health", "/v1/models",
                                                "POST /v1/chat/completions"]})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode()) if raw else {}
        except (ValueError, json.JSONDecodeError) as e:
            self._send_json(400, {"error": f"Invalid JSON: {e}"})
            return

        if self.path == "/v1/chat/completions":
            self._handle_chat(body)
        elif self.path == "/v1/models":
            # Proxy to a specific provider's model list
            provider = body.get("provider", "aisa")
            if provider not in STATE:
                self._send_json(400, {"error": f"Unknown provider: {provider}"})
                return
            status, response = forward_request(provider, "models", None)
            self._send_json(status, response)
        else:
            self._send_json(404, {"error": "Not found"})

    def _handle_chat(self, body: dict) -> None:
        model = body.get("model", "")
        if not model:
            self._send_json(400, {"error": "Missing 'model' in request body"})
            return

        # Route: "provider/model" -> (provider, model)
        if "/" in model:
            provider, actual_model = model.split("/", 1)
        else:
            # No prefix: try Aisa first (broader model catalog), fall back to Bai
            provider = "aisa"
            actual_model = model

        if provider not in STATE:
            self._send_json(400, {
                "error": f"Unknown provider '{provider}'",
                "available": list(STATE.keys()),
                "hint": "Use 'provider/model' format, e.g. 'aisa/deepseek-v4-pro'",
            })
            return

        fwd_body = {**body, "model": actual_model}
        log("INFO", f"Routing to {provider} model={actual_model}")

        status, response = forward_request(provider, "chat/completions", fwd_body)
        response = fix_response(response)
        self._send_json(status, response)


# ── Entry point ─────────────────────────────────────────
def main():
    print(f"RR Proxy v{__version__} starting on {HOST}:{PORT}")
    for provider, data in STATE.items():
        print(f"  {provider}: {len(data.get('keys', []))} keys, "
              f"{len(data.get('models', []))} models -> {data.get('base_url', '?')}")

    server = HTTPServer((HOST, PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
