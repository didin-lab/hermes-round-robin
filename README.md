# Hermes Agent — Multi-Key Round-Robin LLM Proxy

> **Distribute LLM requests across many API keys to bypass per-key rate limits.**
> Built for [Hermes Agent](https://hermes-agent.nousresearch.com). Python stdlib only.

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Zero deps](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](#)

## The problem

Hermes Agent supports custom OpenAI-compatible providers, but only **one API key per provider**. If you have 29 Bai keys + 100 Aisa keys and want to actually use them all (instead of hitting rate limits on a single key), you need a round-robin layer.

## The solution

A small HTTP proxy that sits between Hermes and your LLM APIs:

```
Hermes Agent (config.yaml)
    │
    └── custom:RR-Proxy → http://127.0.0.1:20428/v1
           │
           ├── bai (N keys) → https://api.b.ai/v1
           │     minimax-m3, glm-5.1, kimi-k2.5, gpt-5.5, claude-sonnet-5, ...
           │
           └── aisa (M keys) → https://api.aisa.one/v1
                 deepseek-v4-pro, claude-sonnet-5, grok-4.5, gpt-5.5, ...
```

## Features

| Feature | Detail |
|---|---|
| **Round-robin** | Distributes requests across all keys per provider |
| **Auto-retry** | Up to 3 retries with different keys on 429/503/empty body |
| **Multi-provider** | Bai + Aisa unified under one OpenAI-compatible endpoint |
| **Model routing** | `aisa/deepseek-v4-pro` → Aisa, `bai/minimax-m3` → Bai |
| **Reasoning fix** | Merges DeepSeek-style `reasoning_content` into `content` |
| **Zero dependencies** | Python stdlib only — `pip install` not needed |
| **Watchdog** | Auto-restart cron included in `watchdog.sh` |
| **Smoke tests** | `test_proxy.py` validates health, routing, and error paths |

## Quick Start

### 1. Clone

```bash
git clone https://github.com/didin-lab/hermes-round-robin.git
cd hermes-round-robin
```

### 2. Prepare your API keys

Create two text files, one key per line:

```bash
# bai_keys.txt
sk-6h3xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
sk-6h5xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
...

# aisa_keys.txt
sk-aisa-xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
sk-aisa-xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

### 3. Generate the state file

The bundled `gen_state.py` reads the key files, fetches the live model list from each provider, and writes `/tmp/rr_proxy_state.json`:

```bash
python3 gen_state.py \
  --bai-key-file bai_keys.txt \
  --aisa-key-file aisa_keys.txt \
  --out /tmp/rr_proxy_state.json
```

Output:
```
Loading keys from bai_keys.txt...
  Loaded 29 Bai keys
Loading keys from aisa_keys.txt...
  Loaded 100 Aisa keys
  Fetching Bai models with sk-6h3xxx...
  Fetching Aisa models with sk-aisa-xxx...

Wrote /tmp/rr_proxy_state.json
  Bai: 29 keys, 33 models
  Aisa: 100 keys, 99 models
```

Want to skip the network call? Use `--no-fetch` to use a hardcoded fallback model list.

### 4. Start the proxy

```bash
python3 rr_proxy_server.py
```

The proxy listens on `127.0.0.1:20428` (override with `RR_PROXY_PORT=12345`).

Verify:
```bash
curl http://127.0.0.1:20428/health
# {"providers": {"aisa": 100, "bai": 29}, "status": "ok", "version": "1.1.0"}
```

### 5. Configure Hermes

Add to `~/.hermes/config.yaml`:

```yaml
custom_providers:
  - name: RR-Proxy
    base_url: http://127.0.0.1:20428/v1
    model: aisa/deepseek-v4-pro
    api_key: dummy    # proxy doesn't check the key — leave any non-empty string

model:
  default: aisa/deepseek-v4-pro
  provider: custom:RR-Proxy

fallback_providers:
  - provider: custom:RR-Proxy
    model: aisa/claude-sonnet-5
  - provider: custom:RR-Proxy
    model: bai/minimax-m3
```

See `config.example.yaml` for the full template.

### 6. (Optional) Auto-restart on crash

```bash
chmod +x watchdog.sh
(crontab -l 2>/dev/null; echo '*/2 * * * * /path/to/hermes-round-robin/watchdog.sh') | crontab -
```

The watchdog runs every 2 minutes, checks if port 20428 is bound, and restarts the proxy if not.

## API

### Health check

```bash
curl http://127.0.0.1:20428/health
```

```json
{
  "providers": {"aisa": 100, "bai": 29},
  "status": "ok",
  "version": "1.1.0",
  "models": {"aisa": 99, "bai": 33}
}
```

### List models

```bash
curl http://127.0.0.1:20428/v1/models | jq '.data[].id'
```

Returns aggregated model list across all providers, namespaced as `provider/model`:

```
aisa/deepseek-v4-pro
aisa/claude-sonnet-5
aisa/grok-4.5
bai/minimax-m3
bai/gpt-5.5
...
```

### Chat completion

```bash
curl -X POST http://127.0.0.1:20428/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "aisa/deepseek-v4-pro",
    "messages": [{"role": "user", "content": "Hello"}],
    "max_tokens": 100
  }'
```

The proxy auto-routes based on the `provider/model` prefix. With no prefix, it defaults to Aisa (which has the broader catalog).

## Files

| File | Purpose |
|---|---|
| `rr_proxy_server.py` | The proxy server (stdlib only) |
| `gen_state.py` | Generate `rr_proxy_state.json` from key files |
| `watchdog.sh` | Auto-restart on crash (cron-friendly) |
| `test_proxy.py` | Smoke tests — health, models, routing |
| `rr_proxy_state.example.json` | Sample state file (replace `«redacted:…»` with real keys) |
| `config.example.yaml` | Hermes config template |
| `LICENSE` | MIT |
| `requirements.txt` | Empty — there are no dependencies |

## Configuration

All config is via environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `RR_PROXY_PORT` | `20428` | Port to listen on |
| `RR_PROXY_HOST` | `127.0.0.1` | Bind address (localhost-only by default for security) |
| `RR_PROXY_STATE` | `/tmp/rr_proxy_state.json` | Path to state file |
| `RR_PROXY_MAX_RETRIES` | `3` | Per-request key retries |
| `RR_PROXY_TIMEOUT` | `120` | Upstream request timeout (seconds) |

## Troubleshooting

### Proxy exits immediately

```bash
# Check if port is already in use
lsof -i :20428

# Run in foreground to see the error
python3 rr_proxy_server.py
```

Common causes: another process is on the port, or the state file has invalid JSON.

### "All N keys failed" errors

This means the proxy tried all keys and every one failed. Most common causes:
- **Empty response body** from upstream → Aisa/Bai sometimes returns empty; the proxy already retries on this, but if all 3 retries hit it, the request fails.
- **All keys exhausted** → Your account is out of credits on the provider. Check the provider's dashboard.
- **Wrong key format** → Make sure the keys in `rr_proxy_state.json` are valid. Test one manually:
  ```bash
  curl -H "Authorization: Bearer sk-..." https://api.b.ai/v1/models
  ```

### Hermes says "Unknown provider"

Make sure `custom_providers` is at the **top level** of your `config.yaml`, not nested under `model:` or `agent:`. See `config.example.yaml`.

### "Provider routing broken" in test_proxy.py

The smoke tests in `test_proxy.py` verify routing works. If they fail, your state file is probably missing one of the providers.

## Security

- The proxy binds to `127.0.0.1` by default — it does **not** listen on public interfaces.
- The state file contains API keys. Set permissions: `chmod 600 /tmp/rr_proxy_state.json`.
- The proxy does not log request/response bodies, so prompt content is not persisted.

## License

MIT — do whatever you want.

---

Built for [Hermes Agent](https://hermes-agent.nousresearch.com) by [@didin-lab](https://github.com/didin-lab).
