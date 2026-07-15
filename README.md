# Hermes Agent — Multi-Key Round-Robin LLM Proxy

> **129 API keys, 2 providers, 0 dependencies.** Built for [Hermes Agent](https://hermes-agent.nousresearch.com).

## Why?

Hermes Agent supports custom OpenAI-compatible providers, but only **one API key per provider**. When you have 29 Bai keys + 100 Aisa keys, you need round-robin to avoid rate limits and maximize throughput.

This proxy sits between Hermes and your LLM APIs, distributing requests across all keys.

## Architecture

```
Hermes Agent (config.yaml)
    │
    └── custom:RR-Proxy → http://127.0.0.1:20428/v1
           │
           ├── bai (29 keys) → api.b.ai/v1
           │   └── minimax-m3, glm-5.1, kimi-k2.5, gpt-5.5, ...
           │
           └── aisa (100 keys) → api.aisa.one/v1
               └── deepseek-v4-pro, claude-sonnet-5, claude-fable-5, ...
```

## Features

| Feature | Detail |
|---|---|
| **Round-robin** | Distributes requests across all keys |
| **Auto-retry** | 3 retries with different keys on failure |
| **Multi-provider** | Bai + Aisa unified under one endpoint |
| **Model routing** | `aisa/deepseek-v4-pro` → Aisa, `bai/minimax-m3` → Bai |
| **Zero deps** | Python stdlib only — no pip install needed |
| **Watchdog** | Cron auto-restart if proxy crashes |
| **Reasoning fix** | Merges `reasoning_content` into `content` for DeepSeek R1-style models |

## Quick Start

### 1. Clone

```bash
git clone https://github.com/didin-lab/hermes-round-robin.git
cd hermes-round-robin
```

### 2. Add Your API Keys

Edit `rr_proxy_state.json`:

```json
{
  "bai": {
    "keys": ["sk-...", "sk-..."],
    "base_url": "https://api.b.ai/v1",
    "models": ["minimax-m3", "glm-5.1", ...]
  },
  "aisa": {
    "keys": ["sk-aisa-...", "sk-aisa-..."],
    "base_url": "https://api.aisa.one/v1",
    "models": ["deepseek-v4-pro", "claude-sonnet-5", ...]
  }
}
```

To auto-generate from key files:

```bash
# Read keys from files
python3 -c "
import json
from pathlib import Path
import requests

state = {'bai': {'keys': [], 'base_url': 'https://api.b.ai/v1', 'models': []},
         'aisa': {'keys': [], 'base_url': 'https://api.aisa.one/v1', 'models': []}}

# Load keys
with open('bai_keys.txt') as f:
    state['bai']['keys'] = [l.strip() for l in f if l.strip().startswith('sk-')]
with open('aisa_keys.txt') as f:
    state['aisa']['keys'] = [l.strip() for l in f if l.strip().startswith('sk-aisa-')]

# Fetch models
for p in state:
    r = requests.get(f"{state[p]['base_url']}/v1/models",
        headers={'Authorization': f"Bearer {state[p]['keys'][0]}"})
    state[p]['models'] = [m['id'] for m in r.json()['data']]

Path('/tmp/rr_proxy_state.json').write_text(json.dumps(state))
print(f"Bai: {len(state['bai']['keys'])} keys, {len(state['bai']['models'])} models")
print(f"Aisa: {len(state['aisa']['keys'])} keys, {len(state['aisa']['models'])} models")
"
```

### 3. Start Proxy

```bash
python3 rr_proxy_server.py &
```

Verify:
```bash
curl http://127.0.0.1:20428/health
# {"status": "ok", "providers": {"bai": 29, "aisa": 100}}
```

### 4. Configure Hermes

Add to `~/.hermes/config.yaml`:

```yaml
custom_providers:
  - name: RR-Proxy
    base_url: http://127.0.0.1:20428/v1
    model: aisa/deepseek-v4-pro
    api_key: dummy

model:
  default: aisa/deepseek-v4-pro
  provider: custom:RR-Proxy

fallback_providers:
  - provider: custom:RR-Proxy
    model: aisa/claude-sonnet-5
  - provider: custom:RR-Proxy
    model: bai/minimax-m3
```

### 5. Auto-Restart (Optional)

```bash
# Add watchdog cron — runs every 2 minutes
(crontab -l 2>/dev/null; echo '*/2 * * * * ~/hermes-round-robin/watchdog.sh') | crontab -
```

## API

### List Models

```bash
curl http://127.0.0.1:20428/v1/models | jq '.data[].id'
# aisa/deepseek-v4-pro
# aisa/claude-sonnet-5
# bai/minimax-m3
# ...
```

### Chat Completion

```bash
curl -X POST http://127.0.0.1:20428/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "aisa/deepseek-v4-pro",
    "messages": [{"role": "user", "content": "Hello"}],
    "max_tokens": 100
  }'
```

**Model naming:** `{provider}/{model_name}` — e.g. `aisa/claude-sonnet-5`, `bai/minimax-m3`

## Files

| File | Purpose |
|---|---|
| `rr_proxy_server.py` | Main proxy server |
| `rr_proxy_state.json` | API keys + model list |
| `watchdog.sh` | Auto-restart cron script |
| `config.example.yaml` | Hermes config template |

## Providers

| Provider | Base URL | Free Models | Premium Models |
|---|---|---|---|
| **Bai** | `api.b.ai/v1` | `minimax-m3`, `minimax-m2.7` | `glm-5.1`, `deepseek-v4-pro`, `kimi-k2.5`, `gpt-5.5` |
| **Aisa** | `api.aisa.one/v1` | All 99 models | — |

## Troubleshooting

**Proxy exits immediately:**
```bash
# Check port
lsof -i :20428
# Run in foreground to see errors
python3 rr_proxy_server.py
```

**403 / rate limit:**
The proxy auto-retries with different keys. If all keys fail, check your API key validity.

**Model not found:**
```bash
# Refresh model list
curl http://127.0.0.1:20428/v1/models | jq '.data[].id'
```

## License

MIT — do whatever you want.

---

Built with ❤️ for Hermes Agent by [@didin-lab](https://github.com/didin-lab)
