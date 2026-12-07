"""Day/night profile selection and memory caps."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Literal

ProfileName = Literal["day", "night"]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILES = ROOT / "configs" / "profiles.toml"


@dataclass(frozen=True)
class Profile:
    name: ProfileName
    memory_cap_gb: float
    background_priority: bool
    trainer_ok: bool
    teacher_ok: bool
    window_start: time | None = None
    window_end: time | None = None
    pause_trainer_while_teacher: bool = False


def _parse_hhmm(value: str) -> time:
    hour, minute = value.strip().split(":")
    return time(int(hour), int(minute))


def load_profiles(path: Path | None = None) -> dict[ProfileName, Profile]:
    cfg_path = path or DEFAULT_PROFILES
    with cfg_path.open("rb") as fh:
        raw = tomllib.load(fh)

    day = raw["day"]
    night = raw["night"]
    return {
        "day": Profile(
            name="day",
            memory_cap_gb=float(day["memory_cap_gb"]),
            background_priority=bool(day.get("background_priority", True)),
            trainer_ok=bool(day.get("trainer_ok", True)),
            teacher_ok=bool(day.get("teacher_ok", False)),
        ),
        "night": Profile(
            name="night",
            memory_cap_gb=float(night["memory_cap_gb"]),
            background_priority=bool(night.get("background_priority", False)),
            trainer_ok=bool(night.get("trainer_ok", True)),
            teacher_ok=bool(night.get("teacher_ok", True)),
            window_start=_parse_hhmm(night["window_start"]),
            window_end=_parse_hhmm(night["window_end"]),
            pause_trainer_while_teacher=bool(
                night.get("pause_trainer_while_teacher", True)
            ),
        ),
    }


def in_night_window(
    now: datetime,
    start: time,
    end: time,
) -> bool:
    """True if local `now` is inside [start, end) allowing midnight wrap."""
    t = now.time().replace(second=0, microsecond=0)
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def select_profile(
    profiles: dict[ProfileName, Profile],
    *,
    now: datetime | None = None,
    window_override: Literal["open", "close"] | None = None,
) -> Profile:
    """Pick day/night by clock, or force night when window is open."""
    if window_override == "open":
        return profiles["night"]
    if window_override == "close":
        return profiles["day"]

    night = profiles["night"]
    assert night.window_start is not None and night.window_end is not None
    current = now or datetime.now().astimezone()
    if in_night_window(current, night.window_start, night.window_end):
        return night
    return profiles["day"]
