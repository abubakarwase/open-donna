"""Memory watchdog: pause when process tree exceeds profile memory cap.

Can run as a companion process that outlives the CLI:
  python -m donna_train.watchdog --pid PID --cap-gb N

On macOS prefers phys_footprint (includes Metal unified memory) over RSS.
MLX set_memory_limit in train_wrap is the primary cap; this is the backstop.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import psutil

ROOT = Path(__file__).resolve().parents[1]


class ProcessLike(Protocol):
    def memory_info(self) -> object: ...

    @property
    def pid(self) -> int: ...

    def children(self, recursive: bool = False) -> list: ...


@dataclass
class WatchResult:
    peak_rss_mb: float
    exceeded: bool
    last_rss_mb: float


class _RusageInfoV2(ctypes.Structure):
    _fields_ = [
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
    ]


_RUSAGE_INFO_V2 = 2
_proc_pid_rusage = None
try:
    _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    _fn = _libc.proc_pid_rusage
    _fn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    _fn.restype = ctypes.c_int
    _proc_pid_rusage = _fn
except (AttributeError, OSError, TypeError):
    _proc_pid_rusage = None


def phys_footprint_mb(pid: int) -> float | None:
    """macOS phys_footprint in MiB, or None if unavailable."""
    if _proc_pid_rusage is None:
        return None
    info = _RusageInfoV2()
    rc = _proc_pid_rusage(int(pid), _RUSAGE_INFO_V2, ctypes.byref(info))
    if rc != 0:
        return None
    return float(info.ri_phys_footprint) / (1024 * 1024)


def rss_mb(proc: ProcessLike) -> float:
    """Total RSS of proc + children in MiB."""
    total = 0
    try:
        total += int(proc.memory_info().rss)  # type: ignore[attr-defined]
    except (psutil.Error, AttributeError):
        return 0.0
    try:
        for child in proc.children(recursive=True):
            try:
                total += int(child.memory_info().rss)
            except (psutil.Error, AttributeError):
                continue
    except psutil.Error:
        pass
    return total / (1024 * 1024)


def memory_mb(proc: ProcessLike) -> float:
    """Best available process-tree memory in MiB.

    Prefers macOS phys_footprint (closer to Metal unified memory) when the
    syscall works for the pid; otherwise falls back to RSS.
    """
    pids: list[int] = []
    try:
        pids.append(int(proc.pid))
    except (TypeError, ValueError, AttributeError):
        return rss_mb(proc)
    try:
        for child in proc.children(recursive=True):
            try:
                pids.append(int(child.pid))
            except (TypeError, ValueError, AttributeError):
                continue
    except (psutil.Error, AttributeError):
        pass

    footprints: list[float] = []
    for pid in pids:
        fp = phys_footprint_mb(pid)
        if fp is None:
            # Incomplete tree → RSS backstop (MLX limit is the primary cap).
            return rss_mb(proc)
        footprints.append(fp)
    return sum(footprints)


def watch_until(
    proc: ProcessLike,
    *,
    cap_gb: float,
    poll_s: float = 1.0,
    should_stop: Callable[[], bool] | None = None,
    on_exceed: Callable[[float], None] | None = None,
    max_polls: int | None = None,
) -> WatchResult:
    """Poll memory; call on_exceed once when over cap. Returns peak MiB."""
    cap_mb = cap_gb * 1024.0
    peak = 0.0
    last = 0.0
    exceeded = False
    polls = 0
    while True:
        if should_stop and should_stop():
            break
        if max_polls is not None and polls >= max_polls:
            break
        last = memory_mb(proc)
        peak = max(peak, last)
        if last > cap_mb and not exceeded:
            exceeded = True
            if on_exceed:
                on_exceed(last)
        polls += 1
        if max_polls is not None and polls >= max_polls:
            break
        try:
            if isinstance(proc, psutil.Process) and not proc.is_running():
                break
        except (psutil.Error, AttributeError):
            pass
        time.sleep(poll_s)
    return WatchResult(peak_rss_mb=peak, exceeded=exceeded, last_rss_mb=last)


def _pause_target(pid: int, reason: str = "rss_cap") -> None:
    """SIGTERM the job and mark runner state paused (best-effort)."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        from donna_train import jobs

        jobs.pause_job(reason=reason)
    except Exception:  # noqa: BLE001
        pass


def spawn_watchdog(
    target_pid: int,
    cap_gb: float,
    *,
    poll_s: float = 2.0,
) -> subprocess.Popen:
    """Start a detached companion that watches target_pid until exit/exceed."""
    cmd = [
        sys.executable,
        "-m",
        "donna_train.watchdog",
        "--pid",
        str(target_pid),
        "--cap-gb",
        str(cap_gb),
        "--poll-s",
        str(poll_s),
    ]
    return subprocess.Popen(
        cmd,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(ROOT),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="donna-train-watchdog")
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--cap-gb", type=float, required=True)
    parser.add_argument("--poll-s", type=float, default=2.0)
    args = parser.parse_args(argv)

    try:
        proc = psutil.Process(args.pid)
    except psutil.Error:
        return 0

    def on_exceed(_rss: float) -> None:
        _pause_target(args.pid, reason="rss_cap")

    watch_until(
        proc,
        cap_gb=args.cap_gb,
        poll_s=args.poll_s,
        on_exceed=on_exceed,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
