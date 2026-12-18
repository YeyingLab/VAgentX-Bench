# Infrastructure

Tool bus with generation caps, access guard, brief loader, agent shim and the Wan 2.6 backend.

| Package | Role |
|---|---|
| `uvah_bus` | single door for generation calls: caps, ledger, traces, slots, network and disk guards, model forwarding |
| `uvah_hygiene` | pre-tool-use access guard and content scans |
| `uvah_brief` | brief loader |
| `uvah_shim` | model interface used by the film tools |
| `uvah_cond` | run drivers for the baseline and skill conditions |
| `backends/uvah_backend_wan26` | Wan 2.6 video and image backend |

## Install
```bash
cd infrastructure
pip install -e .
export PYTHONPATH="$PWD/backends"
export UVAH_ROOT="/absolute/path/to/experiment_root"
```

## Configuration
| Variable | Meaning |
|---|---|
| `UVAH_ROOT` | **Required.** Absolute experiment root (not a drive or filesystem root). Without it every package exits with code 2. |
| `UVAH_PROTECTED` | Optional. Extra path fragments sessions must never touch, separated by `;` on Windows, `:` elsewhere. |
| `DASHSCOPE_API_KEY` / `DASHSCOPE_CN_API_KEY`, `MINIMAX_API_KEY` | Provider keys, read from the environment. None are included. |

Provider settings: start from `config/providers.generation.example.yaml`. Generation calls cost money; set the caps before any real run.

## Access guard
`python -m uvah_hygiene.guard` reads a tool call as JSON on stdin and exits `0` (allow) or `2` (block). It blocks when `UVAH_ROOT` is missing
or invalid, when the input cannot be read, and when a rule fails. Register it as a pre-tool-use hook of the agent session. It is policy plus
detection: a determined process running as the same user can still evade it, so keep evaluation material on a separate account or machine.

`python -m uvah_hygiene selftest` checks the content scanners.
