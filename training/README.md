# opendonna training

Day/night job runner and adapter conversion helpers for on-device LoRA.

## Setup

```bash
cd training
uv sync
uv run donna-train --help
```

## Weight targets

```bash
./scripts/download_weights.sh qwen2b        # Qwen/Qwen3.5-2B → weights/qwen2b/
./scripts/download_weights.sh qwen4b        # Qwen/Qwen3.5-4B
./scripts/download_weights.sh functiongemma # google/functiongemma-270m-it (gated OK)
./scripts/download_weights.sh teacher       # unsloth Qwen3-14B Q4_K_M GGUF
./scripts/download_weights.sh all
```

Teacher GGUF is listed for later phases; do not load it during day work.

## Profiles

`configs/profiles.toml`:

| Profile | Window | Memory cap | Trainer | Teacher |
|---------|--------|------------|---------|---------|
| day     | default | 6 GB      | yes     | no      |
| night   | 23:00–07:00 | 10.5 GB | yes | yes (pauses trainer) |

Override for launchd: `donna-train window open|close`.

## Job runner

```bash
uv run donna-train start train
uv run donna-train start generate   # night / window open only
uv run donna-train pause
uv run donna-train resume
uv run donna-train status
uv run donna-train queue list
uv run donna-train queue add train
```

Hard rule: never run teacher (`generate`) and trainer together. Starting one pauses the other.

Day jobs spawn a detached RSS watchdog companion (`python -m donna_train.watchdog`) that keeps polling after the CLI exits and pauses the job if the profile cap is exceeded.

### Memory accounting

**Primary cap:** real `train` jobs run through `python -m donna_train.train_wrap --memory-cap-gb <profile>`, which calls `mx.set_memory_limit` / `mx.set_cache_limit` before `mlx_lm.lora` and records `mx.get_peak_memory` into runner state / `DONNA_PEAK_MLX_MB`.

**Backstop:** the detached watchdog prefers macOS `phys_footprint` (closer to Metal unified memory) when available, otherwise RSS. RSS alone understates Metal; do not treat watchdog RSS as the full story. `adapter-check` reports `peak_rss_mb`, `peak_mlx_mb`, and `peak_memory_mb = max(...)`.

## launchd

Templates in `launchd/` fire at 23:00 (`window open`) and 07:00 (`window close`).

```bash
uv run donna-train launchd install
# Then load yourself, e.g.:
# launchctl load ~/Library/LaunchAgents/com.opendonna.donna-train-window-open.plist
```

This command copies plists only; it does not `launchctl load`.

## Adapter check

Tiny MLX LoRA on Qwen3.5-2B → PEFT → llama.cpp LoRA GGUF → `llama-server --lora` on the 2B Q4_K_M base. Stays under the 6 GB day cap; never loads the teacher.

Requires `weights/qwen2b/` and `../bench/models/gguf/Qwen3.5-2B-Q4_K_M.gguf`.

```bash
uv run donna-train adapter-check
# report: runs/adapter-check/report.json
```
