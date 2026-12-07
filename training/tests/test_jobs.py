from __future__ import annotations

from pathlib import Path

import pytest

from donna_train import jobs, state


@pytest.fixture()
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setattr(state, "STATE_DIR", state_dir)
    monkeypatch.setattr(state, "STATE_PATH", state_dir / "state.json")
    monkeypatch.setattr(state, "PID_PATH", state_dir / "job.pid")
    monkeypatch.setattr(state, "WATCHDOG_PID_PATH", state_dir / "watchdog.pid")
    return state_dir


def test_mutual_exclusion_pauses_other(isolated_state):
    st = state.RunnerState(
        active=state.JobRecord(
            id="t1", type="train", status="running", command=["true"]
        ),
        pid=None,
        last_status="running",
    )
    out = jobs.enforce_mutual_exclusion(st, "generate", pause_other=True)
    assert out.active is not None
    assert out.active.status == "paused"
    assert out.active.type == "train"


def test_mutual_exclusion_refuse(isolated_state):
    st = state.RunnerState(
        active=state.JobRecord(
            id="g1", type="generate", status="running", command=["true"]
        ),
        last_status="running",
    )
    with pytest.raises(jobs.JobError, match="refusing"):
        jobs.enforce_mutual_exclusion(st, "train", pause_other=False)


def test_pause_resume_state_transitions(isolated_state, monkeypatch):
    st = state.RunnerState(
        active=state.JobRecord(
            id="t1",
            type="train",
            status="running",
            command=["sleep", "60"],
        ),
        pid=None,
        last_status="running",
    )
    state.save_state(st)

    paused = jobs.pause_job(reason="test")
    assert paused.active is not None
    assert paused.active.status == "paused"
    assert paused.last_status == "paused"

    # resume without spawning
    def fake_start(job_type, command=None, dry_run=False, spawn=True):
        st2 = state.load_state()
        st2.active = state.JobRecord(
            id="t2",
            type=job_type,
            status="running",
            command=command or [],
        )
        st2.last_status = "running"
        state.save_state(st2)
        return st2

    monkeypatch.setattr(jobs, "start_job", fake_start)
    resumed = jobs.resume_job()
    assert resumed.active is not None
    assert resumed.active.status == "running"
    assert resumed.active.type == "train"


def test_queue_add_list(isolated_state):
    a = jobs.queue_add("train")
    b = jobs.queue_add("generate")
    items = jobs.queue_list()
    assert [j.id for j in items] == [a.id, b.id]
    assert items[0].type == "train"
    assert items[1].type == "generate"


def test_status_idle(isolated_state):
    info = jobs.status_dict()
    assert info["status"] == "idle"
    assert info["active"] is None


def test_train_cmd_goes_through_wrap_with_profile_cap():
    cmd = jobs._build_train_cmd(
        model=Path("/tmp/model"),
        data=Path("/tmp/data"),
        adapter_dir=Path("/tmp/adapters"),
        memory_cap_gb=6.0,
    )
    assert cmd[1:3] == ["-m", "donna_train.train_wrap"]
    assert "--memory-cap-gb" in cmd
    assert cmd[cmd.index("--memory-cap-gb") + 1] == "6.0"
    assert "mlx_lm" not in cmd


def test_day_profile_refuses_generate(isolated_state, monkeypatch):
    # Force day profile regardless of wall clock / window override.
    from donna_train.profiles import Profile

    day = Profile(
        name="day",
        memory_cap_gb=6.0,
        background_priority=True,
        trainer_ok=True,
        teacher_ok=False,
    )
    monkeypatch.setattr(jobs, "current_profile", lambda st=None: day)
    with pytest.raises(jobs.JobError, match="teacher/generate forbidden"):
        jobs.start_job("generate", dry_run=True, spawn=False)


def test_start_spawns_continuous_watchdog(isolated_state, monkeypatch):
    class FakePopen:
        def __init__(self, pid):
            self.pid = pid

    monkeypatch.setattr(
        jobs.subprocess,
        "Popen",
        lambda *a, **k: FakePopen(9001),
    )
    monkeypatch.setattr(jobs, "_apply_background_priority", lambda pid: None)

    spawned: list[tuple[int, float]] = []

    def fake_spawn(pid, cap_gb, poll_s=2.0):
        spawned.append((pid, cap_gb))
        return FakePopen(9002)

    monkeypatch.setattr(jobs, "spawn_watchdog", fake_spawn)
    monkeypatch.setattr(
        jobs,
        "current_profile",
        lambda st=None: __import__(
            "donna_train.profiles", fromlist=["Profile"]
        ).Profile(
            name="day",
            memory_cap_gb=6.0,
            background_priority=True,
            trainer_ok=True,
            teacher_ok=False,
        ),
    )

    st = jobs.start_job(
        "train",
        command=["sleep", "30"],
        spawn=True,
    )
    assert st.pid == 9001
    assert st.watchdog_pid == 9002
    assert spawned == [(9001, 6.0)]
    assert state.read_watchdog_pid() == 9002
