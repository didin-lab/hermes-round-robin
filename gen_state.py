#!/usr/bin/env python3
"""
Generate rr_proxy_state.json from key files (stdlib only — no pip install needed).
Usage:
    python3 gen_state.py \\
        --bai-key-file bai_keys.txt \\
        --aisa-key-file aisa_keys.txt \\
        --out /tmp/rr_proxy_state.json

Or import as module:
    from gen_state import build_state
    state = build_state(bai_keys, aisa_keys)
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

# Known model catalogs (kept in sync with provider APIs as of last verification)
FALLBACK_BAI_MODELS = [
    "minimax-m3", "minimax-m2.7", "glm-5.1", "kimi-k2.5", "glm-5.2",
    "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.5-instant",
    "gpt-5.4", "gpt-5.2", "gpt-5.4-pro", "gpt-5.4-mini", "gpt-5-mini",
    "gpt-5.4-nano", "gpt-5-nano", "claude-fable-5", "claude-opus-4.8",
    "claude-opus-4.7", "claude-opus-4.6", "claude-opus-4.5", "claude-sonnet-5",
    "claude-sonnet-4.6", "claude-sonnet-4.5", "claude-haiku-4.5",
    "gemini-3.1-pro", "gemini-3-flash", "kimi-k2.6", "qwen3.6-27b",
    "deepseek-v4-pro", "deepseek-v4-flash", "gemini-3.5-flash",
]

FALLBACK_AISA_MODELS = [
    "claude-fable-5", "claude-haiku-4-5-20251001", "claude-opus-4-1-20250805",
    "claude-opus-4-5-20251101", "claude-opus-4-6", "claude-opus-4-7",
    "claude-opus-4-8", "claude-sonnet-4-5-20250929", "claude-sonnet-4-6",
    "claude-sonnet-5", "deepseek-r1", "deepseek-v3", "deepseek-v3.1",
    "deepseek-v3.2", "deepseek-v4-flash", "deepseek-v4-pro",
    "gemini-3-pro-preview", "gemini-3.5-flash", "glm-5", "glm-5.1", "glm-5.2",
    "gpt-4.1-mini", "gpt-4o", "gpt-4o-mini", "gpt-5", "gpt-5-mini", "gpt-5-nano",
    "gpt-5-pro", "gpt-5.1", "gpt-5.2", "gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano",
    "gpt-5.4-pro", "gpt-5.5", "gpt-5.5-pro", "grok-4.5", "kimi-k2.5", "kimi-k2.6",
    "minimax-m3", "qwen3-coder-plus", "qwen3-max", "qwen3.7-max",
]


def read_keys(path: str, prefix: str = "sk-") -> list[str]:
    """Read API keys from a file. Strips whitespace, filters empty/comment lines.
    Optionally validates prefix (set to empty to skip).
    """
    p = Path(path)
    if not p.exists():
        sys.exit(f"ERROR: key file not found: {path}")
    keys = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if prefix and not line.startswith(prefix):
            print(f"  WARNING: skipping line (no '{prefix}' prefix): {line[:20]}...",
                  file=sys.stderr)
            continue
        keys.append(line)
    if not keys:
        sys.exit(f"ERROR: no valid keys found in {path}")
    return keys


def fetch_models(base_url: str, api_key: str, fallback: list[str]) -> list[str]:
    """Fetch live model list from provider. Falls back to hardcoded list on error."""
    try:
        req = urllib.request.Request(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode())
            models = [m["id"] for m in data.get("data", [])]
            if models:
                return models
    except Exception as e:
        print(f"  WARNING: model fetch failed ({type(e).__name__}: {e}), using fallback",
              file=sys.stderr)
    return fallback


def build_state(bai_keys: list[str], aisa_keys: list[str],
                fetch: bool = True) -> dict:
    """Build the state.json dict."""
    state = {
        "bai": {
            "keys": bai_keys,
            "base_url": "https://api.b.ai/v1",
            "models": [],
        },
        "aisa": {
            "keys": aisa_keys,
            "base_url": "https://api.aisa.one/v1",
            "models": [],
        },
    }

    if fetch:
        print(f"  Fetching Bai models with {bai_keys[0][:12]}...")
        state["bai"]["models"] = fetch_models(state["bai"]["base_url"],
                                              bai_keys[0], FALLBACK_BAI_MODELS)
        print(f"  Fetching Aisa models with {aisa_keys[0][:12]}...")
        state["aisa"]["models"] = fetch_models(state["aisa"]["base_url"],
                                               aisa_keys[0], FALLBACK_AISA_MODELS)
    else:
        state["bai"]["models"] = FALLBACK_BAI_MODELS
        state["aisa"]["models"] = FALLBACK_AISA_MODELS

    return state


def main():
    ap = argparse.ArgumentParser(
        description="Generate rr_proxy_state.json from key files.")
    ap.add_argument("--bai-key-file", help="Path to Bai API key list (one per line)")
    ap.add_argument("--aisa-key-file", help="Path to Aisa API key list (one per line)")
    ap.add_argument("--out", default="/tmp/rr_proxy_state.json",
                    help="Output state file path")
    ap.add_argument("--no-fetch", action="store_true",
                    help="Skip live model fetch, use hardcoded fallback list")
    ap.add_argument("--print-only", action="store_true",
                    help="Print state to stdout instead of writing file")
    args = ap.parse_args()

    if not args.bai_key_file or not args.aisa_key_file:
        ap.error("Both --bai-key-file and --aisa-key-file are required")

    print(f"Loading keys from {args.bai_key_file}...")
    bai_keys = read_keys(args.bai_key_file, prefix="sk-")
    print(f"  Loaded {len(bai_keys)} Bai keys")

    print(f"Loading keys from {args.aisa_key_file}...")
    aisa_keys = read_keys(args.aisa_key_file, prefix="sk-")
    print(f"  Loaded {len(aisa_keys)} Aisa keys")

    state = build_state(bai_keys, aisa_keys, fetch=not args.no_fetch)

    if args.print_only:
        print(json.dumps(state, indent=2))
        return

    Path(args.out).write_text(json.dumps(state, indent=2))
    print(f"\nWrote {args.out}")
    print(f"  Bai: {len(bai_keys)} keys, {len(state['bai']['models'])} models")
    print(f"  Aisa: {len(aisa_keys)} keys, {len(state['aisa']['models'])} models")


if __name__ == "__main__":
    main()
