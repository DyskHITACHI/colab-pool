# colab-pool

**English** · [Polski](README.pl.md)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E.svg)](LICENSE)
[![CI](https://github.com/DyskHITACHI/colab-pool/actions/workflows/ci.yml/badge.svg)](https://github.com/DyskHITACHI/colab-pool/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/DyskHITACHI/colab-pool/badge)](https://scorecard.dev/viewer/?uri=github.com/DyskHITACHI/colab-pool)

Keep track of which Colab profile owns each session. The CLI routes follow-up commands to the right account and records when a profile is unavailable.

**I’m actively developing this project.** [Send me a question, bug report or idea](https://github.com/DyskHITACHI/colab-pool/issues/new?template=help.md) in English or Polish. Include the version, steps and expected result. Remove keys, addresses and personal details. [Report vulnerabilities privately](https://github.com/DyskHITACHI/colab-pool/security/advisories/new).

## What you can do

Start with `colab-pool list`. After launching a job, use `colab-pool sessions-map` to see which profile owns it. This can help a small research team trace a failed job before scheduling another run. Use only authorized accounts and respect service limits.

| Problem | What to check |
| --- | --- |
| Profile missing | Check COLAB_ACCOUNTS_DIR and sign in through the underlying CLI. |
| Job waiting | Run `colab-pool cooldowns` and check the reason before retrying. |
| Wrong CLI executable | Set COLAB_BIN to the full path of the original Colab executable. |

## Why `colab-pool`?

Long headless GPU workloads (training, rendering, video encoding, CAD/FEA scripts) often fail on transient backend unavailability, exhausted quotas, or expired OAuth tokens. `colab-pool` wraps `google-colab-cli` with:

- **Isolated profile storage** (`0700` dir, `0600` atomic JSON writes) under `~/.colab-accounts/<profile>/`
- **Smart tier priority** (default profile → `pro*` → custom → `free*`, natural numeric sort)
- **Failure classification & cooldowns** (`auth`: 6 h, `quota/limit`: 60 min, generic `error`: 5 min) with ANSI stripping and local CLI error detection (never fails over on typos or missing local scripts)
- **Sticky session ownership routing** (`sessions.json`) so `exec`, `upload`, `download`, `log`, and `stop -s <name>` always hit the owning account
- **Headless Blender Cycles CUDA pipeline** (`blender-colab`) that allocates a GPU VM with failover, uploads `.blend`, renders frames, downloads PNGs, and guarantees VM teardown in `finally`

## Architecture

```mermaid
flowchart TD
    CMD["colab-pool run new/run ..."] --> PARSE["Parse subcommand & session"]
    PARSE -->|"session-scoped (exec/upload/stop)"| OWNER["Route via sessions.json owner"]
    PARSE -->|"run / new"| CAND["Build candidates<br/>(default -> pro* -> custom -> free*,<br/>ready before cooled)"]
    CAND --> EXEC["Run colab CLI in isolated XDG/HOME"]
    EXEC -->|"exit 0"| OK["Clear cooldown, record session owner,<br/>promote winning default"]
    EXEC -->|"local usage error / SIGINT"| STOP["Abort without failover"]
    EXEC -->|"auth / quota / backend error"| COOL["Classify & persist atomic cooldown"]
    COOL -->|"next candidate"| EXEC
```

## Quick Start

```bash
pip install -e .

# Inspect configured profiles and cooldowns
colab-pool list

# Run a script on a T4 GPU with automatic failover
colab-pool run run --gpu T4 train.py

# Render a Blender scene on a cloud GPU and automatically stop the VM
blender-colab scene.blend --gpu T4 --frame 1 --samples 64 --out-dir ./renders
```

### Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `COLAB_ACCOUNTS_DIR` | `~/.colab-accounts` | Isolated profile & state directory |
| `COLAB_BIN` | `colab` (from `PATH`) | Path to `google-colab-cli` executable |
| `COLAB_NO_FAILOVER` | `0` | Set `1` to disable automatic switching |
| `COLAB_COOLDOWN_QUOTA` | `3600` | Quota/limit cooldown (seconds) |
| `COLAB_COOLDOWN_AUTH` | `21600` | Auth/token-expired cooldown (seconds) |
| `COLAB_COOLDOWN_ERR` | `300` | Generic error cooldown (seconds) |
| `BLENDER_COLAB_VERSION` | `4.4.0` | Blender version downloaded on remote VM |

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## Security Notice

This tool never prints, logs, or uploads OAuth tokens. Keep `~/.colab-accounts` permissions at `0700` and never commit keyring files. Use responsibly and follow Google Colab's Terms of Service.

## License

[MIT License](LICENSE)
