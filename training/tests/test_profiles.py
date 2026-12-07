from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from donna_train.profiles import in_night_window, load_profiles, select_profile

TZ = ZoneInfo("Europe/Berlin")


def test_in_night_window_wraps_midnight():
    start, end = time(23, 0), time(7, 0)
    assert in_night_window(datetime(2026, 11, 23, 23, 30, tzinfo=TZ), start, end)
    assert in_night_window(datetime(2026, 11, 24, 3, 0, tzinfo=TZ), start, end)
    assert not in_night_window(datetime(2026, 11, 23, 12, 0, tzinfo=TZ), start, end)
    assert not in_night_window(datetime(2026, 11, 24, 7, 0, tzinfo=TZ), start, end)


def test_select_profile_by_clock():
    profiles = load_profiles()
    day = select_profile(
        profiles, now=datetime(2026, 11, 23, 14, 0, tzinfo=TZ)
    )
    night = select_profile(
        profiles, now=datetime(2026, 11, 23, 23, 15, tzinfo=TZ)
    )
    assert day.name == "day"
    assert day.memory_cap_gb == 6.0
    assert day.teacher_ok is False
    assert night.name == "night"
    assert night.memory_cap_gb == 10.5
    assert night.teacher_ok is True


def test_window_override():
    profiles = load_profiles()
    noon = datetime(2026, 11, 23, 12, 0, tzinfo=TZ)
    assert select_profile(profiles, now=noon, window_override="open").name == "night"
    assert select_profile(profiles, now=noon, window_override="close").name == "day"
