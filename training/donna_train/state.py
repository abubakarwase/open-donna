"""Persistent job state under training/state/."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = ROOT / "state"
STATE_PATH = STATE_DIR / "state.json"
PID_PATH = STATE_DIR / "job.pid"
WATCHDOG_PID_PATH = STATE_DIR / "watchdog.pid"

JobType = Literal["train", "generate"]
JobStatus = Literal["idle", "running", "paused", "queued"]


@dataclass
class JobRecord:
    id: str
    type: JobType
    status: JobStatus = "queued"
    command: list[str] = field(default_factory=list)
    cwd: str | None = None
    adapter_dir: str | None = None
    progress: str | None = None
    eta: str | None = None
    peak_rss_mb: float = 0.0
    peak_mlx_mb: float = 0.0
    started_at: str | None = None
    paused_at: str | None = None
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunnerState:
    active: JobRecord | None = None
    queue: list[JobRecord] = field(default_factory=list)
    window_override: Literal["open", "close"] | None = None
    last_status: str = "idle"
    pid: int | None = None
    watchdog_pid: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "active": asdict(self.active) if self.active else None,
            "queue": [asdict(j) for j in self.queue],
            "window_override": self.window_override,
            "last_status": self.last_status,
            "pid": self.pid,
            "watchdog_pid": self.watchdog_pid,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunnerState:
        known = set(JobRecord.__dataclass_fields__)

        def _job(raw: dict[str, Any] | None) -> JobRecord | None:
            if not raw:
                return None
            return JobRecord(**{k: v for k, v in raw.items() if k in known})

        return cls(
            active=_job(data.get("active")),
            queue=[j for j in (_job(x) for x in (data.get("queue") or [])) if j],
            window_override=data.get("window_override"),
            last_status=data.get("last_status") or "idle",
            pid=data.get("pid"),
            watchdog_pid=data.get("watchdog_pid"),
        )


def ensure_state_dir(path: Path | None = None) -> Path:
    d = path or STATE_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_state(path: Path | None = None) -> RunnerState:
    state_path = path or STATE_PATH
    ensure_state_dir(state_path.parent)
    if not state_path.exists():
        return RunnerState()
    with state_path.open() as fh:
        return RunnerState.from_dict(json.load(fh))


def save_state(state: RunnerState, path: Path | None = None) -> None:
    state_path = path or STATE_PATH
    ensure_state_dir(state_path.parent)
    tmp = state_path.with_suffix(".tmp")
    with tmp.open("w") as fh:
        json.dump(state.to_dict(), fh, indent=2)
        fh.write("\n")
    os.replace(tmp, state_path)


def write_pid(pid: int | None, path: Path | None = None) -> None:
    pid_path = path or PID_PATH
    ensure_state_dir(pid_path.parent)
    if pid is None:
        if pid_path.exists():
            pid_path.unlink()
        return
    pid_path.write_text(f"{pid}\n")


def read_pid(path: Path | None = None) -> int | None:
    pid_path = path or PID_PATH
    if not pid_path.exists():
        return None
    text = pid_path.read_text().strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def write_watchdog_pid(pid: int | None) -> None:
    write_pid(pid, WATCHDOG_PID_PATH)


def read_watchdog_pid() -> int | None:
    return read_pid(WATCHDOG_PID_PATH)
