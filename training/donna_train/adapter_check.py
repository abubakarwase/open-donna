"""Tiny MLX LoRA → GGUF → llama-server --lora smoke test (day cap ~6 GB)."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import psutil

from donna_train.convert import (
    STANDARD_LORA_MODULES,
    ConvertError,
    mlx_adapter_to_gguf,
)
from donna_train.watchdog import rss_mb

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
QWEN2B = ROOT / "weights" / "qwen2b"
BASE_GGUF = REPO_ROOT / "bench" / "models" / "gguf" / "Qwen3.5-2B-Q4_K_M.gguf"
RUN_DIR = ROOT / "runs" / "adapter-check"
MEMORY_CAP_GB = 6.0


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_toy_data(data_dir: Path, n: int = 20) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    train = data_dir / "train.jsonl"
    valid = data_dir / "valid.jsonl"
    rows = []
    for i in range(n):
        rows.append(
            {
                "messages": [
                    {"role": "user", "content": f"Say the number {i}."},
                    {
                        "role": "assistant",
                        "content": f"The number is {i}.",
                    },
                ]
            }
        )
    with train.open("w") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    with valid.open("w") as fh:
        for row in rows[:4]:
            fh.write(json.dumps(row) + "\n")
    return data_dir


def _chat(port: int, prompt: str, timeout: float = 120.0) -> str:
    """Chat completion with Qwen3.5 thinking disabled; returns assistant text."""
    # /no_think + chat_template_kwargs so tokens go to the answer, not thinking.
    user = prompt if "/no_think" in prompt else f"{prompt} /no_think"
    body = json.dumps(
        {
            "messages": [{"role": "user", "content": user}],
            "temperature": 0.0,
            "max_tokens": 128,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    ).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        payload = json.loads(resp.read().decode())
    msg = payload["choices"][0]["message"]
    content = msg.get("content") or ""
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return str(content).strip()


def _parse_peak_mlx_mb(train_log: str) -> float:
    """Best-effort MLX peak from wrapper marker or mlx-lm 'Peak mem' lines."""
    import re

    marker = re.findall(r"DONNA_PEAK_MLX_MB=([0-9.]+)", train_log or "")
    if marker:
        return float(marker[-1])
    # mlx-lm variants: "Peak memory: 1.23 GB" / "Peak mem 1.23GB"
    hits = re.findall(
        r"Peak\s*mem(?:ory)?[:\s]+([0-9.]+)\s*G",
        train_log or "",
        flags=re.IGNORECASE,
    )
    if hits:
        return float(hits[-1]) * 1024.0
    return 0.0


def _wait_ready(port: int, timeout: float = 120.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/health", timeout=2
            ) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.5)
    raise TimeoutError(f"llama-server not ready on port {port}")


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()


def run_adapter_check(*, memory_cap_gb: float = MEMORY_CAP_GB) -> dict:
    report: dict = {
        "started_at": _utcnow(),
        "pass": False,
        "error": None,
        "peak_rss_mb": 0.0,
        "peak_mlx_mb": 0.0,
        "peak_memory_mb": 0.0,
        "timings": {},
        "steps": {},
    }
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    report_path = RUN_DIR / "report.json"
    peak_rss = 0.0
    peak_mlx = 0.0
    t0 = time.time()

    def effective_peak() -> float:
        return max(peak_rss, peak_mlx)

    def track(proc: psutil.Process | None) -> None:
        nonlocal peak_rss
        if proc is None:
            return
        try:
            peak_rss = max(peak_rss, rss_mb(proc))
            report["peak_rss_mb"] = peak_rss
            report["peak_memory_mb"] = effective_peak()
        except (psutil.Error, ProcessLookupError):
            pass

    def fail(msg: str) -> dict:
        report["pass"] = False
        report["error"] = msg
        report["finished_at"] = _utcnow()
        report["peak_rss_mb"] = peak_rss
        report["peak_mlx_mb"] = peak_mlx
        report["peak_memory_mb"] = effective_peak()
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        return report

    if not QWEN2B.exists() or not any(QWEN2B.iterdir()):
        return fail(f"missing qwen2b weights at {QWEN2B}; run download_weights.sh qwen2b")
    if not BASE_GGUF.exists():
        return fail(f"missing base GGUF at {BASE_GGUF}")

    data_dir = _write_toy_data(RUN_DIR / "data")
    adapter_dir = RUN_DIR / "mlx-adapter"
    adapter_dir.mkdir(parents=True, exist_ok=True)

    # Constrain to standard modules only (no GDN in_proj_*/out_proj).
    modules_flag = list(STANDARD_LORA_MODULES)
    lora_keys = [
        "self_attn.q_proj",
        "self_attn.k_proj",
        "self_attn.v_proj",
        "self_attn.o_proj",
        "mlp.gate_proj",
        "mlp.up_proj",
        "mlp.down_proj",
    ]
    cfg_yaml = RUN_DIR / "lora-config.yaml"
    cfg_yaml.write_text(
        "lora_parameters:\n"
        "  rank: 8\n"
        "  dropout: 0.0\n"
        "  scale: 20.0\n"
        "  keys:\n"
        + "".join(f"    - {k}\n" for k in lora_keys)
    )

    # Shared wrapper: mx.set_memory_limit + peak recording (no inline script).
    train_cmd = [
        sys.executable,
        "-m",
        "donna_train.train_wrap",
        "--memory-cap-gb",
        str(memory_cap_gb),
        "--model",
        str(QWEN2B),
        "--data",
        str(data_dir),
        "--train",
        "--batch-size",
        "1",
        "--num-layers",
        "4",
        "--iters",
        "10",
        "--adapter-path",
        str(adapter_dir),
        "--max-seq-length",
        "128",
        "--learning-rate",
        "1e-5",
        "--save-every",
        "10",
        "--steps-per-eval",
        "10",
        "--steps-per-report",
        "5",
        "--config",
        str(cfg_yaml),
        "--grad-checkpoint",
    ]

    env = os.environ.copy()
    env["DONNA_MEMORY_CAP_GB"] = str(memory_cap_gb)
    env["MLX_MAX_MEMORY_GB"] = str(memory_cap_gb)

    t_train = time.time()
    train_proc = subprocess.Popen(
        train_cmd,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    out = ""
    try:
        p = psutil.Process(train_proc.pid)
        while train_proc.poll() is None:
            track(p)
            if effective_peak() > memory_cap_gb * 1024:
                _stop(train_proc)
                return fail(
                    f"train memory {effective_peak():.0f} MiB "
                    f"(rss={peak_rss:.0f}, mlx={peak_mlx:.0f}) exceeded day cap "
                    f"{memory_cap_gb} GB; paused/stopped"
                )
            time.sleep(0.5)
        out, _ = train_proc.communicate(timeout=5)
    except Exception as exc:  # noqa: BLE001
        _stop(train_proc)
        return fail(f"train failed: {exc}")

    peak_mlx = max(peak_mlx, _parse_peak_mlx_mb(out or ""))
    report["peak_mlx_mb"] = peak_mlx
    report["peak_memory_mb"] = effective_peak()
    report["timings"]["train_s"] = round(time.time() - t_train, 2)
    report["steps"]["train_exit"] = train_proc.returncode
    if train_proc.returncode != 0:
        return fail(
            f"mlx_lm.lora exited {train_proc.returncode}:\n{(out or '')[-2000:]}"
        )
    if effective_peak() > memory_cap_gb * 1024:
        return fail(
            f"train memory {effective_peak():.0f} MiB "
            f"(rss={peak_rss:.0f}, mlx={peak_mlx:.0f}) exceeded day cap "
            f"{memory_cap_gb} GB"
        )
    if not (adapter_dir / "adapters.safetensors").exists():
        # Some mlx-lm versions write adapters.safetensors only at end; check alts
        alts = list(adapter_dir.glob("*.safetensors"))
        if not alts:
            return fail(f"no adapters.safetensors in {adapter_dir}")

    # Write module hint into adapter_config if missing
    cfg_path = adapter_dir / "adapter_config.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text())
        cfg.setdefault("target_modules", modules_flag)
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n")

    # Convert
    t_conv = time.time()
    gguf_path = RUN_DIR / "adapter.gguf"
    try:
        mlx_adapter_to_gguf(
            adapter_dir,
            base_hf_dir=QWEN2B,
            work_dir=RUN_DIR / "convert",
            out_gguf=gguf_path,
        )
    except ConvertError as exc:
        report["timings"]["convert_s"] = round(time.time() - t_conv, 2)
        return fail(f"convert failed: {exc}")
    except Exception as exc:  # noqa: BLE001
        report["timings"]["convert_s"] = round(time.time() - t_conv, 2)
        return fail(f"convert unexpected error: {exc}")
    report["timings"]["convert_s"] = round(time.time() - t_conv, 2)
    report["steps"]["gguf"] = str(gguf_path)

    # Serve with --lora
    port = _free_port()
    server_cmd = [
        "llama-server",
        "-m",
        str(BASE_GGUF),
        "--lora",
        str(gguf_path),
        "--port",
        str(port),
        "--host",
        "127.0.0.1",
        "--ctx-size",
        "512",
        "--n-gpu-layers",
        "99",
    ]
    t_srv = time.time()
    srv = subprocess.Popen(
        server_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        sp = psutil.Process(srv.pid)
        _wait_ready(port, timeout=180)
        track(sp)
        if effective_peak() > memory_cap_gb * 1024:
            _stop(srv)
            return fail(
                f"server memory {effective_peak():.0f} MiB exceeded day cap "
                f"{memory_cap_gb} GB"
            )

        text = _chat(port, "Say the number 7.")
        report["steps"]["lora_response"] = text
        report["steps"]["http"] = 200
        if not text:
            return fail(
                "LoRA chat returned empty content (HTTP 200); "
                "thinking may still be on or generation failed"
            )

        # Prefer output differing from no-LoRA; non-empty LoRA text is required.
        base_port = _free_port()
        base_cmd = [
            "llama-server",
            "-m",
            str(BASE_GGUF),
            "--port",
            str(base_port),
            "--host",
            "127.0.0.1",
            "--ctx-size",
            "512",
            "--n-gpu-layers",
            "99",
        ]
        base_srv = subprocess.Popen(
            base_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            _wait_ready(base_port, timeout=180)
            base_text = _chat(base_port, "Say the number 7.")
            report["steps"]["base_response"] = base_text
            report["steps"]["output_differs"] = bool(base_text) and text != base_text
        except Exception as exc:  # noqa: BLE001
            report["steps"]["base_compare_error"] = str(exc)
            report["steps"]["output_differs"] = None
        finally:
            _stop(base_srv)

        report["pass"] = True
        report["timings"]["serve_s"] = round(time.time() - t_srv, 2)
        report["timings"]["total_s"] = round(time.time() - t0, 2)
        report["finished_at"] = _utcnow()
        report["peak_rss_mb"] = peak_rss
        report["peak_mlx_mb"] = peak_mlx
        report["peak_memory_mb"] = effective_peak()
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        return report
    except Exception as exc:  # noqa: BLE001
        # Capture server log tail
        try:
            _stop(srv)
            log, _ = srv.communicate(timeout=2)
        except Exception:  # noqa: BLE001
            log = ""
        return fail(
            f"llama-server --lora failed: {exc}\n{(log or '')[-2000:]}"
        )
    finally:
        _stop(srv)
