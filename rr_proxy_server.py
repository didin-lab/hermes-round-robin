#!/usr/bin/env python3
"""
Round-Robin LLM Proxy for Bai + Aisa
No external dependencies — uses only Python stdlib.
"""

import json
import os
import sys
import time
import threading
import traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pathlib import Path

# ── Config ──────────────────────────────────────────────
PORT = int(os.environ.get("RR_PROXY_PORT", "20428"))
STATE_FILE = Path("/tmp/rr_proxy_state.json")

# ── Load state ──────────────────────────────────────────
def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"bai": {"keys": [], "base_url": "https://api.b.ai/v1", "models": []},
            "aisa": {"keys": [], "base_url": "https://api.aisa.one/v1", "models": []}}

STATE = load_state()

# Round-robin counters
rr_counters = {"bai": 0, "aisa": 0}
rr_lock = threading.Lock()

def get_next_key(provider):
    """Round-robin: get next API key for provider"""
    with rr_lock:
        keys = STATE[provider]["keys"]
        if not keys:
            return None
        idx = rr_counters[provider] % len(keys)
        rr_counters[provider] += 1
        return keys[idx]

def get_all_models():
    """Return combined model list"""
    models = []
    for provider, data in STATE.items():
        prefix = data.get("prefix", provider)
        for model in data.get("models", []):
            models.append(f"{provider}/{model}")
    return models

def forward_request(provider, path, body):
    """Forward request to provider with round-robin key"""
    keys = STATE[provider]["keys"]
    base_url = STATE[provider]["base_url"]
    
    if not keys:
        return 503, {"error": f"No keys for {provider}"}
    
    max_retries = min(3, len(keys))
    last_error = None
    
    for attempt in range(max_retries):
        key = get_next_key(provider)
        # base_url already has /v1, so path is relative (e.g., "chat/completions")
        url = f"{base_url}/{path}"
        
        data = json.dumps(body).encode() if body else None
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        
        try:
            req = Request(url, data=data, headers=headers, method="POST" if body else "GET")
            resp = urlopen(req, timeout=120)
            resp_body = resp.read()
            return resp.status, json.loads(resp_body)
        except HTTPError as e:
            last_error = f"HTTP {e.code}: {e.read().decode()[:300]}"
            if e.code == 429 or e.code == 503:  # Rate limit or overload — retry with next key
                continue
            return e.code, {"error": last_error}
        except URLError as e:
            last_error = str(e)
            continue
        except Exception as e:
            last_error = str(e)
            continue
    
    return 502, {"error": f"All {max_retries} keys failed. Last: {last_error}"}

class ProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Silent
    
    def _send_json(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    
    def do_GET(self):
        if self.path == "/v1/models":
            models = get_all_models()
            self._send_json(200, {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "rr-proxy"} for m in models]})
        elif self.path == "/health":
            self._send_json(200, {"status": "ok", "providers": {
                "bai": len(STATE["bai"]["keys"]),
                "aisa": len(STATE["aisa"]["keys"])
            }})
        else:
            self._send_json(404, {"error": "Not found"})
    
    def do_POST(self):
        # Read body
        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length)) if content_length > 0 else {}
        
        if self.path == "/v1/chat/completions":
            model = body.get("model", "")
            
            # Route: bai/xxx → Bai, aisa/xxx → Aisa
            if "/" in model:
                provider, actual_model = model.split("/", 1)
            else:
                # Default: try both providers
                provider = "aisa"  # default to Aisa for better quality
                actual_model = model
            
            if provider not in STATE:
                self._send_json(400, {"error": f"Unknown provider: {provider}"})
                return
            
            # Build request body with actual model
            fwd_body = {**body, "model": actual_model}
            
            # Get path (strip /v1/ prefix for upstream)
            upstream_path = "chat/completions"
            
            status, response = forward_request(provider, upstream_path, fwd_body)
            response = fix_response(response)
            self._send_json(status, response)
        
        elif self.path == "/v1/models":
            # Proxy to specific provider
            provider = body.get("provider", "aisa")
            if provider in STATE:
                status, response = forward_request(provider, "models", None)
                self._send_json(status, response)
            else:
                self._send_json(400, {"error": f"Unknown provider: {provider}"})
        
        else:
            self._send_json(404, {"error": "Not found"})

def fix_response(response):
    """Merge reasoning_content into content if content is empty"""
    if not response:
        return response
    if isinstance(response, dict) and "choices" in response:
        for choice in response.get("choices", []):
            msg = choice.get("message", {})
            if not msg.get("content") and msg.get("reasoning_content"):
                msg["content"] = msg["reasoning_content"]
    return response

def main():
    print(f"RR Proxy starting on 127.0.0.1:{PORT}")
    print(f"  Bai: {len(STATE['bai']['keys'])} keys, {len(STATE['bai']['models'])} models")
    print(f"  Aisa: {len(STATE['aisa']['keys'])} keys, {len(STATE['aisa']['models'])} models")
    
    server = HTTPServer(("127.0.0.1", PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()