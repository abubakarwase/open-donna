"""Job runner: start / pause / resume / status / queue with mutual exclusion."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from donna_train import state as state_mod
from donna_train.profiles import Profile, load_profiles, select_profile
from donna_train.watchdog import rss_mb, spawn_watchdog

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
LAUNCHD_DIR = ROOT / "launchd"
TEACHER_GGUF = (
    ROOT
    / "weights"
    / "teacher"
    / "Qwen3-14B-Q4_K_M.gguf"
)


class JobError(RuntimeError):
    pass


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _active_type(st: state_mod.RunnerState) -> str | None:
    if st.active and st.active.status == "running":
        return st.active.type
    return None


def enforce_mutual_exclusion(
    st: state_mod.RunnerState,
    incoming: state_mod.JobType,
    *,
    pause_other: bool = True,
) -> state_mod.RunnerState:
    """Never run teacher (generate) and trainer together.

    If the other type is running and pause_other is True, mark it paused.
    Otherwise raise JobError.
    """
    other = _active_type(st)
    if other is None:
        return st
    if other == incoming:
        raise JobError(f"a {incoming} job is already running")
    if not pause_other:
        raise JobError(
            f"refusing to start {incoming} while {other} is running"
        )
    assert st.active is not None
    st.active.status = "paused"
    st.active.paused_at = _utcnow()
    st.last_status = "paused"
    return st


def current_profile(st: state_mod.RunnerState | None = None) -> Profile:
    profiles = load_profiles()
    st = st or state_mod.load_state()
    return select_profile(profiles, window_override=st.window_override)


def _apply_background_priority(pid: int) -> None:
    """Prefer taskpolicy -b; fall back to nice."""
    try:
        subprocess.run(
            ["taskpolicy", "-b", "-p", str(pid)],
            check=False,
            capture_output=True,
        )
    except FileNotFoundError:
        try:
            os.setpriority(os.PRIO_PROCESS, pid, 10)
        except OSError:
            pass


def _build_train_cmd(
    *,
    model: Path,
    data: Path,
    adapter_dir: Path,
    memory_cap_gb: float,
    iters: int = 100,
    num_layers: int = 4,
) -> list[str]:
    """Train via donna_train.train_wrap so MLX enforces the profile cap."""
    return [
        sys.executable,
        "-m",
        "donna_train.train_wrap",
        "--memory-cap-gb",
        str(memory_cap_gb),
        "--model",
        str(model),
        "--data",
        str(data),
        "--train",
        "--batch-size",
        "1",
        "--num-layers",
        str(num_layers),
        "--iters",
        str(iters),
        "--adapter-path",
        str(adapter_dir),
        "--max-seq-length",
        "256",
        "--learning-rate",
        "1e-5",
        "--save-every",
        "50",
        "--steps-per-eval",
        "50",
        "--steps-per-report",
        "10",
    ]


def _build_generate_cmd(*, gguf: Path, port: int = 8090) -> list[str]:
    # Generation payload is a stub/no-op hook; server start is the job.
    return [
        "llama-server",
        "-m",
        str(gguf),
        "--port",
        str(port),
        "--ctx-size",
        "4096",
        "--parallel",
        "2",
        "--n-gpu-layers",
        "99",
    ]


def queue_add(
    job_type: state_mod.JobType,
    *,
    command: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> state_mod.JobRecord:
    st = state_mod.load_state()
    job = state_mod.JobRecord(
        id=str(uuid.uuid4())[:8],
        type=job_type,
        status="queued",
        command=command or [],
        meta=meta or {},
    )
    st.queue.append(job)
    state_mod.save_state(st)
    return job


def queue_list() -> list[state_mod.JobRecord]:
    return list(state_mod.load_state().queue)


def start_job(
    job_type: state_mod.JobType,
    *,
    command: list[str] | None = None,
    dry_run: bool = False,
    spawn: bool = True,
) -> state_mod.RunnerState:
    st = state_mod.load_state()
    profile = current_profile(st)

    if job_type == "train" and not profile.trainer_ok:
        raise JobError("trainer not allowed under current profile")
    if job_type == "generate" and not profile.teacher_ok:
        raise JobError(
            "teacher/generate forbidden under day profile "
            "(open night window or wait for 23:00-07:00)"
        )

    st = enforce_mutual_exclusion(st, job_type, pause_other=True)
    # If we paused the other, stop its process
    if st.active and st.active.status == "paused" and st.pid:
        _signal_pid(st.pid, signal.SIGTERM)
        state_mod.write_pid(None)
        st.pid = None

    if command is None:
        if job_type == "train":
            model = ROOT / "weights" / "qwen2b"
            data = ROOT / "runs" / "default-data"
            adapter = ROOT / "runs" / "adapters" / "default"
            adapter.mkdir(parents=True, exist_ok=True)
            command = _build_train_cmd(
                model=model,
                data=data,
                adapter_dir=adapter,
                memory_cap_gb=profile.memory_cap_gb,
            )
        else:
            if not TEACHER_GGUF.exists():
                raise JobError(
                    f"teacher GGUF missing: {TEACHER_GGUF} "
                    "(run download_weights.sh teacher)"
                )
            command = _build_generate_cmd(gguf=TEACHER_GGUF)

    job = state_mod.JobRecord(
        id=str(uuid.uuid4())[:8],
        type=job_type,
        status="running",
        command=command,
        started_at=_utcnow(),
        meta={"profile": profile.name, "memory_cap_gb": profile.memory_cap_gb},
    )

    if dry_run or not spawn:
        st.active = job
        st.last_status = "running"
        state_mod.save_state(st)
        return st

    env = os.environ.copy()
    # train_wrap reads this if --memory-cap-gb is omitted; keep both in sync.
    env["DONNA_MEMORY_CAP_GB"] = str(profile.memory_cap_gb)
    env["MLX_MAX_MEMORY_GB"] = str(profile.memory_cap_gb)

    popen_cmd = list(command)
    # Night: hold caffeinate for process lifetime
    if profile.name == "night":
        popen_cmd = ["caffeinate", "-i", "--", *popen_cmd]

    proc = subprocess.Popen(
        popen_cmd,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if profile.background_priority:
        _apply_background_priority(proc.pid)

    st.active = job
    st.pid = proc.pid
    st.last_status = "running"
    state_mod.write_pid(proc.pid)

    # Detached companion: keeps polling after the CLI exits; pauses on RSS cap.
    try:
        wd = spawn_watchdog(proc.pid, profile.memory_cap_gb, poll_s=2.0)
        st.watchdog_pid = wd.pid
        state_mod.write_watchdog_pid(wd.pid)
    except OSError:
        st.watchdog_pid = None

    try:
        p = psutil.Process(proc.pid)
        job.peak_rss_mb = max(job.peak_rss_mb, rss_mb(p))
        st.active = job
    except (psutil.Error, ProcessLookupError):
        pass

    state_mod.save_state(st)
    return st


def _signal_pid(pid: int, sig: signal.Signals) -> None:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass


def _stop_watchdog(st: state_mod.RunnerState) -> None:
    wd = st.watchdog_pid or state_mod.read_watchdog_pid()
    if wd:
        _signal_pid(wd, signal.SIGTERM)
    st.watchdog_pid = None
    state_mod.write_watchdog_pid(None)


def pause_job(reason: str = "user") -> state_mod.RunnerState:
    st = state_mod.load_state()
    if not st.active or st.active.status != "running":
        raise JobError("no running job to pause")
    if st.pid:
        _signal_pid(st.pid, signal.SIGTERM)
    _stop_watchdog(st)
    st.active.status = "paused"
    st.active.paused_at = _utcnow()
    st.active.meta["pause_reason"] = reason
    st.last_status = "paused"
    st.pid = None
    state_mod.write_pid(None)
    state_mod.save_state(st)
    return st


def resume_job() -> state_mod.RunnerState:
    st = state_mod.load_state()
    if not st.active or st.active.status != "paused":
        raise JobError("no paused job to resume")
    job = st.active
    # Clear active so start_job can re-spawn; preserve type/command
    cmd = list(job.command)
    # For train, prefer resume from adapter checkpoint if present
    if job.type == "train" and job.adapter_dir:
        adapter = Path(job.adapter_dir)
        if (adapter / "adapters.safetensors").exists():
            if "--resume-adapter-file" not in cmd:
                cmd.extend(
                    ["--resume-adapter-file", str(adapter / "adapters.safetensors")]
                )
    st.active = None
    st.last_status = "idle"
    state_mod.save_state(st)
    return start_job(job.type, command=cmd or None, spawn=True)


def status_dict() -> dict[str, Any]:
    st = state_mod.load_state()
    profile = current_profile(st)
    peak = 0.0
    alive = False
    if st.pid:
        try:
            p = psutil.Process(st.pid)
            alive = p.is_running()
            peak = rss_mb(p)
            if st.active:
                st.active.peak_rss_mb = max(st.active.peak_rss_mb, peak)
                state_mod.save_state(st)
        except (psutil.Error, ProcessLookupError):
            alive = False

    active = st.active
    return {
        "status": st.last_status if active else "idle",
        "profile": profile.name,
        "memory_cap_gb": profile.memory_cap_gb,
        "window_override": st.window_override,
        "pid": st.pid if alive else None,
        "alive": alive,
        "queue_len": len(st.queue),
        "active": asdict(active) if active else None,
        "peak_rss_mb": (active.peak_rss_mb if active else 0.0) or peak,
        "progress": active.progress if active else None,
        "eta": active.eta if active else None,
    }


def set_window(mode: str) -> state_mod.RunnerState:
    if mode not in ("open", "close"):
        raise JobError("window mode must be open|close")
    st = state_mod.load_state()
    st.window_override = mode  # type: ignore[assignment]
    state_mod.save_state(st)
    return st


def launchd_install() -> str:
    """Copy plists into ~/Library/LaunchAgents and print load instructions."""
    dest = Path.home() / "Library" / "LaunchAgents"
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for plist in sorted(LAUNCHD_DIR.glob("*.plist")):
        target = dest / plist.name
        target.write_text(plist.read_text())
        copied.append(str(target))
    lines = [
        "Copied launchd plists (not loaded):",
        *[f"  {p}" for p in copied],
        "",
        "To load (do this yourself):",
        *[f"  launchctl load {p}" for p in copied],
        "",
        "To unload:",
        *[f"  launchctl unload {p}" for p in copied],
    ]
    return "\n".join(lines)
