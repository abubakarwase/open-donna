"""MLX LoRA → PEFT → llama.cpp LoRA GGUF conversion helpers."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from safetensors.torch import load_file, save_file

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "llama.cpp"
# Match brew llama-server bottle (v1.0.0 / b1b770d90) for LoRA GGUF compatibility.
LLAMA_CPP_COMMIT = "b1b770d90d94cad9e9ea5b993bdbc383a522fb28"
LLAMA_CPP_REPO = "https://github.com/ggml-org/llama.cpp.git"

# Standard modules only (no GDN in_proj_* / out_proj aliases).
STANDARD_LORA_MODULES = (
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
)


class ConvertError(RuntimeError):
    pass


def ensure_llama_cpp(vendor_dir: Path | None = None) -> Path:
    """Shallow-clone llama.cpp at the pinned commit into training/vendor/.

    Needs convert_lora_to_gguf.py plus the conversion/ and gguf-py packages.
    """
    dest = vendor_dir or VENDOR
    script = dest / "convert_lora_to_gguf.py"
    conversion = dest / "conversion"
    if script.exists() and conversion.exists():
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not (script.exists() and conversion.exists()):
        subprocess.run(["rm", "-rf", str(dest)], check=False)

    # Clone default HEAD shallow, then fetch+checkout the pinned commit.
    try:
        subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                LLAMA_CPP_REPO,
                str(dest),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise ConvertError(
            f"failed to clone llama.cpp: {exc.stderr or exc.stdout}"
        ) from exc

    try:
        subprocess.run(
            ["git", "fetch", "--depth", "1", "origin", LLAMA_CPP_COMMIT],
            cwd=dest,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "checkout", LLAMA_CPP_COMMIT],
            cwd=dest,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        # Keep shallow HEAD if pin is unavailable; converter may still work.
        err = (exc.stderr or exc.stdout or "").strip()
        if not script.exists():
            raise ConvertError(
                f"failed to checkout {LLAMA_CPP_COMMIT}: {err}"
            ) from exc

    if not script.exists() or not conversion.exists():
        raise ConvertError(
            f"convert_lora_to_gguf.py / conversion/ missing after clone at {dest}"
        )
    return dest


def mlx_to_peft(
    mlx_adapter_dir: Path,
    peft_dir: Path,
    *,
    base_model_name: str = "Qwen/Qwen3.5-2B",
) -> Path:
    """Convert MLX adapters.safetensors + adapter_config.json to PEFT layout."""
    mlx_weights = mlx_adapter_dir / "adapters.safetensors"
    mlx_cfg_path = mlx_adapter_dir / "adapter_config.json"
    if not mlx_weights.exists():
        raise ConvertError(f"missing {mlx_weights}")
    if not mlx_cfg_path.exists():
        raise ConvertError(f"missing {mlx_cfg_path}")

    mlx_cfg = json.loads(mlx_cfg_path.read_text())
    tensors = load_file(str(mlx_weights))
    peft_tensors: dict = {}

    for key, tensor in tensors.items():
        # MLX keys look like: model.layers.N.self_attn.q_proj.lora_a
        # or ...lora_b
        new_key = key
        if new_key.endswith(".lora_a"):
            new_key = new_key[: -len(".lora_a")] + ".lora_A.weight"
        elif new_key.endswith(".lora_b"):
            new_key = new_key[: -len(".lora_b")] + ".lora_B.weight"
        elif new_key.endswith(".lora_A"):
            new_key = new_key + ".weight"
        elif new_key.endswith(".lora_B"):
            new_key = new_key + ".weight"

        # Transpose: MLX (in, rank)/(rank, out) → PEFT (rank, in)/(out, rank)
        weight = tensor.transpose(0, 1).contiguous()
        # Map MLX Qwen3.5 paths onto HF weight names, then PEFT-prefix.
        # MLX:  language_model.model.layers.N.…
        # HF:   model.language_model.layers.N.…
        # PEFT: base_model.model.model.language_model.layers.N.…lora_A.weight
        if new_key.startswith("language_model.model."):
            new_key = "model.language_model." + new_key[
                len("language_model.model.") :
            ]
        if not new_key.startswith("base_model.model."):
            if new_key.startswith("model."):
                new_key = "base_model.model." + new_key
            else:
                new_key = "base_model.model.model." + new_key
        peft_tensors[new_key] = weight

    peft_dir.mkdir(parents=True, exist_ok=True)
    save_file(peft_tensors, str(peft_dir / "adapter_model.safetensors"))

    lora_params = mlx_cfg.get("lora_parameters") or {}
    if not isinstance(lora_params, dict):
        lora_params = {}
    rank = int(lora_params.get("rank", mlx_cfg.get("rank", 8)))
    scale = float(
        lora_params.get(
            "scale", mlx_cfg.get("lora_scale", mlx_cfg.get("scale", 20.0))
        )
    )
    alpha = int(round(scale * rank)) if rank else rank

    # Derive PEFT target module leaf names from MLX keys when present
    raw_keys = lora_params.get("keys") or mlx_cfg.get("target_modules")
    if isinstance(raw_keys, list) and raw_keys:
        target_modules = sorted(
            {
                k.rsplit(".", 1)[-1] if isinstance(k, str) else k
                for k in raw_keys
            }
        )
    elif isinstance(mlx_cfg.get("lora_modules"), list):
        target_modules = list(mlx_cfg["lora_modules"])
    else:
        target_modules = list(STANDARD_LORA_MODULES)

    peft_cfg = {
        "peft_type": "LORA",
        "auto_mapping": None,
        "base_model_name_or_path": base_model_name,
        "bias": "none",
        "fan_in_fan_out": False,
        "inference_mode": True,
        "init_lora_weights": True,
        "layers_pattern": None,
        "layers_to_transform": None,
        "lora_alpha": alpha,
        "lora_dropout": 0.0,
        "modules_to_save": None,
        "r": rank,
        "revision": None,
        "target_modules": target_modules,
        "task_type": "CAUSAL_LM",
    }
    (peft_dir / "adapter_config.json").write_text(
        json.dumps(peft_cfg, indent=2) + "\n"
    )
    return peft_dir


def peft_to_gguf(
    peft_dir: Path,
    *,
    base_hf_dir: Path,
    out_gguf: Path,
    outtype: str = "f16",
) -> Path:
    """Run vendored convert_lora_to_gguf.py."""
    vendor = ensure_llama_cpp()
    script = vendor / "convert_lora_to_gguf.py"
    out_gguf.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(script),
        "--base",
        str(base_hf_dir),
        "--outfile",
        str(out_gguf),
        "--outtype",
        outtype,
        str(peft_dir),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=False, cwd=str(vendor)
        )
    except OSError as exc:
        raise ConvertError(f"failed to invoke converter: {exc}") from exc

    if result.returncode != 0 or not out_gguf.exists():
        err = (result.stderr or result.stdout or "").strip()
        raise ConvertError(f"convert_lora_to_gguf.py failed:\n{err}")
    return out_gguf


def mlx_adapter_to_gguf(
    mlx_adapter_dir: Path,
    *,
    base_hf_dir: Path,
    work_dir: Path,
    out_gguf: Path | None = None,
) -> Path:
    peft_dir = work_dir / "peft"
    gguf = out_gguf or (work_dir / "adapter.gguf")
    mlx_to_peft(mlx_adapter_dir, peft_dir)
    return peft_to_gguf(peft_dir, base_hf_dir=base_hf_dir, out_gguf=gguf)
