"""Run mlx_lm.lora under the profile MLX memory cap.

Usage:
  python -m donna_train.train_wrap --memory-cap-gb 6 --model ... --train ...
"""
from __future__ import annotations

import argparse
import os
import sys


def _write_peak_to_state(peak_mlx_mb: float) -> None:
    """Best-effort: record MLX peak on the active runner job."""
    try:
        from donna_train import state as state_mod

        st = state_mod.load_state()
        if st.active is None:
            return
        st.active.peak_mlx_mb = max(st.active.peak_mlx_mb, float(peak_mlx_mb))
        # Cap enforcement measure used by status: max(rss, mlx)
        st.active.peak_rss_mb = max(st.active.peak_rss_mb, 0.0)
        st.active.meta["peak_memory_mb"] = max(
            st.active.peak_rss_mb, st.active.peak_mlx_mb
        )
        state_mod.save_state(st)
    except Exception:  # noqa: BLE001
        pass


def apply_mlx_limits(cap_gb: float) -> int:
    """Set MLX allocator limits from a GB cap. Returns cap bytes."""
    import mlx.core as mx

    cap_bytes = max(1, int(cap_gb * (1024**3)))
    mx.set_memory_limit(cap_bytes)
    # Modest cache ceiling so working set stays under the profile cap.
    mx.set_cache_limit(max(1, cap_bytes // 2))
    mx.reset_peak_memory()
    return cap_bytes


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(
        prog="donna-train-wrap",
        description="mlx_lm.lora under an MLX memory cap",
        add_help=False,
    )
    pre.add_argument(
        "--memory-cap-gb",
        type=float,
        default=None,
        help="MLX memory limit in GB (default: DONNA_MEMORY_CAP_GB or 6)",
    )
    pre.add_argument("-h", "--help", action="store_true")
    args, rest = pre.parse_known_args(argv)

    if args.help and not rest:
        pre.print_help()
        print("\nRemaining args are forwarded to mlx_lm.lora.")
        return 0

    cap_gb = args.memory_cap_gb
    if cap_gb is None:
        cap_gb = float(os.environ.get("DONNA_MEMORY_CAP_GB", "6"))

    apply_mlx_limits(cap_gb)

    import mlx.core as mx
    from mlx_lm.lora import main as lora_main

    sys.argv = ["mlx_lm.lora", *rest]
    rc = 0
    try:
        lora_main()
    except SystemExit as exc:
        rc = int(exc.code) if isinstance(exc.code, int) else 1
    finally:
        peak_mb = mx.get_peak_memory() / (1024 * 1024)
        print(f"DONNA_PEAK_MLX_MB={peak_mb:.2f}", flush=True)
        _write_peak_to_state(peak_mb)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
