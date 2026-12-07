from __future__ import annotations

from types import SimpleNamespace

from donna_train.watchdog import memory_mb, rss_mb, watch_until


class FakeMem:
    def __init__(self, rss: int):
        self.rss = rss


class FakeProc:
    def __init__(self, rss_bytes: int, children_rss: list[int] | None = None):
        self._rss = rss_bytes
        self._children = children_rss or []
        self.pid = 4242

    def memory_info(self):
        return FakeMem(self._rss)

    def children(self, recursive: bool = False):
        return [FakeProc(r) for r in self._children]


def test_rss_mb_sums_children():
    proc = FakeProc(100 * 1024 * 1024, children_rss=[50 * 1024 * 1024])
    assert abs(rss_mb(proc) - 150.0) < 0.1


def test_memory_mb_falls_back_to_rss_for_fake_proc():
    # Fake pid has no phys_footprint → RSS path.
    proc = FakeProc(100 * 1024 * 1024, children_rss=[50 * 1024 * 1024])
    assert abs(memory_mb(proc) - 150.0) < 0.1


def test_watchdog_pauses_on_exceed():
    # 2 GiB RSS vs 1 GB cap
    proc = FakeProc(2 * 1024 * 1024 * 1024)
    hits: list[float] = []

    result = watch_until(
        proc,
        cap_gb=1.0,
        poll_s=0.0,
        max_polls=2,
        on_exceed=lambda rss: hits.append(rss),
    )
    assert result.exceeded is True
    assert len(hits) == 1
    assert result.peak_rss_mb > 1000


def test_watchdog_under_cap():
    proc = FakeProc(100 * 1024 * 1024)
    hits: list[float] = []
    result = watch_until(
        proc,
        cap_gb=6.0,
        poll_s=0.0,
        max_polls=2,
        on_exceed=lambda rss: hits.append(rss),
    )
    assert result.exceeded is False
    assert hits == []


def test_watchdog_continuous_polls_then_pauses():
    """Ongoing watcher: several polls under cap, then exceed triggers pause once."""
    class GrowingProc(FakeProc):
        def __init__(self):
            super().__init__(100 * 1024 * 1024)
            self.n = 0

        def memory_info(self):
            self.n += 1
            # After 3 polls, jump over a 1 GB cap
            if self.n >= 3:
                return FakeMem(2 * 1024 * 1024 * 1024)
            return FakeMem(100 * 1024 * 1024)

    pauses: list[float] = []
    result = watch_until(
        GrowingProc(),
        cap_gb=1.0,
        poll_s=0.0,
        max_polls=5,
        on_exceed=lambda rss: pauses.append(rss),
    )
    assert result.exceeded is True
    assert len(pauses) == 1
    assert result.peak_rss_mb > 1000
