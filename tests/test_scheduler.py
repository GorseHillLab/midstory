"""Scheduler logic: specs, slots, due, the schedule file, state and tick. No network, no real home."""

import fcntl
import json
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from midstory import scheduler as sch
from midstory.scheduler import SchedulerError, due, latest_slot, load_schedule, parse_spec, tick

UTC = timezone.utc


def zone(name):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        pytest.skip("no tz database on this machine")


def utc(*a):
    return datetime(*a, tzinfo=UTC)


# ---------------------------------------------------------------- specs


def test_parse_every_form():
    assert parse_spec("07:15") == sch.Spec("daily", at=utc(2000, 1, 1, 7, 15).time())
    assert parse_spec("7:05").at.hour == 7
    assert parse_spec("hourly").kind == "hourly"
    w = parse_spec("weekly mon 08:00")
    assert (w.kind, w.weekday, w.at.hour) == ("weekly", 0, 8)
    assert parse_spec("weekly sun 23:59").weekday == 6


@pytest.mark.parametrize(
    "bad", ["", "daily", "24:00", "07:60", "7:5", "weekly", "weekly mon", "weekly monday 08:00", "weekly mon 8", "every hour", "07:15 mon", "ab:cd"]
)
def test_bad_specs_name_the_three_forms(bad):
    with pytest.raises(SchedulerError) as e:
        parse_spec(bad)
    msg = str(e.value)
    assert "HH:MM" in msg and "hourly" in msg and "weekly" in msg


# ---------------------------------------------------------------- slots


def test_daily_slot_before_and_after_the_time():
    z = "UTC"
    spec = parse_spec("07:15")
    assert latest_slot(spec, utc(2026, 6, 10, 7, 15), z) == utc(2026, 6, 10, 7, 15)
    assert latest_slot(spec, utc(2026, 6, 10, 7, 14), z) == utc(2026, 6, 9, 7, 15)
    assert latest_slot(spec, utc(2026, 6, 10, 23, 59), z) == utc(2026, 6, 10, 7, 15)


def test_daily_slot_around_midnight():
    spec = parse_spec("00:00")
    assert latest_slot(spec, utc(2026, 6, 10, 0, 0), "UTC") == utc(2026, 6, 10)
    assert latest_slot(spec, utc(2026, 6, 9, 23, 59), "UTC") == utc(2026, 6, 9)
    spec = parse_spec("23:59")
    assert latest_slot(spec, utc(2026, 6, 10, 0, 0), "UTC") == utc(2026, 6, 9, 23, 59)


def test_slots_use_the_local_zone_and_return_utc():
    z = zone("Europe/Berlin")
    slot = latest_slot(parse_spec("07:15"), utc(2026, 6, 10, 12), z)
    assert slot == utc(2026, 6, 10, 5, 15) and slot.utcoffset() == timedelta(0)


def test_hourly_slot():
    spec = parse_spec("hourly")
    assert latest_slot(spec, utc(2026, 6, 10, 9, 59, 59), "UTC") == utc(2026, 6, 10, 9)
    assert latest_slot(spec, utc(2026, 6, 10, 10), "UTC") == utc(2026, 6, 10, 10)
    assert latest_slot(spec, utc(2026, 6, 10, 0, 30), "UTC") == utc(2026, 6, 10, 0)
    # a half-hour zone: local minute 0 is UTC minute 30
    assert latest_slot(spec, utc(2026, 6, 10, 9, 45), zone("Asia/Kolkata")) == utc(2026, 6, 10, 9, 30)


def test_weekly_slot_around_the_end_of_a_week():
    spec = parse_spec("weekly sun 23:30")  # 2026-06-14 is a Sunday
    assert latest_slot(spec, utc(2026, 6, 14, 23, 30), "UTC") == utc(2026, 6, 14, 23, 30)
    assert latest_slot(spec, utc(2026, 6, 14, 23, 29), "UTC") == utc(2026, 6, 7, 23, 30)
    assert latest_slot(spec, utc(2026, 6, 15, 0, 0), "UTC") == utc(2026, 6, 14, 23, 30)
    spec = parse_spec("weekly mon 08:00")
    assert latest_slot(spec, utc(2026, 6, 14, 23, 59), "UTC") == utc(2026, 6, 8, 8)
    assert latest_slot(spec, utc(2026, 6, 15, 7, 59), "UTC") == utc(2026, 6, 8, 8)
    assert latest_slot(spec, utc(2026, 6, 15, 8, 0), "UTC") == utc(2026, 6, 15, 8)


def _runs(spec, z, start, end, step=timedelta(minutes=1)):
    """Tick every minute from start to end; count runs after a first-seen record at start."""
    jobs = {"m.j": spec}
    state = {"m.j": latest_slot(spec, start, z)}
    runs = []
    t = start
    while t <= end:
        for j in due(jobs, state, t, z):
            state[j] = latest_slot(jobs[j], t, z)
            runs.append(t)
        t += step
    return runs


@pytest.mark.parametrize(
    "name, day_start",
    [("America/New_York", utc(2026, 3, 8, 0)), ("Europe/Berlin", utc(2026, 3, 28, 12))],
)
def test_spring_forward_runs_once(name, day_start):
    z = zone(name)
    runs = _runs(parse_spec("02:30"), z, day_start, day_start + timedelta(hours=40))
    assert len(runs) == 2  # one for the skipped day, one for the next
    # the skipped time runs at the first moment after the gap
    gap_day = runs[0].astimezone(z)
    assert (gap_day.hour, gap_day.minute) == (3, 0)


def test_spring_forward_slot_is_the_end_of_the_gap_new_york():
    z = zone("America/New_York")
    spec = parse_spec("02:30")
    assert latest_slot(spec, utc(2026, 3, 8, 7, 0), z) == utc(2026, 3, 8, 7, 0)  # 03:00 EDT
    assert latest_slot(spec, utc(2026, 3, 8, 6, 59), z) == utc(2026, 3, 7, 7, 30)  # yesterday 02:30 EST


@pytest.mark.parametrize(
    "name, spec, start",
    [
        ("America/New_York", "01:30", utc(2026, 11, 1, 0)),
        ("Europe/Berlin", "02:30", utc(2026, 10, 24, 12)),
    ],
)
def test_fall_back_runs_once_on_first_occurrence(name, spec, start):
    z = zone(name)
    runs = _runs(parse_spec(spec), z, start, start + timedelta(hours=40))
    assert len(runs) == 2
    # the doubled day: the run is the first pass through the wall clock time
    assert all(r.astimezone(z).fold == 0 for r in runs)


def test_fall_back_new_york_slot_is_first_occurrence():
    z = zone("America/New_York")
    spec = parse_spec("01:30")
    assert latest_slot(spec, utc(2026, 11, 1, 7, 0), z) == utc(2026, 11, 1, 5, 30)  # 01:30 EDT, not 01:30 EST (06:30Z)


# ---------------------------------------------------------------- due


def test_missed_slots_coalesce_into_one_run():
    jobs = {"m.j": parse_spec("07:00")}
    state = {"m.j": utc(2026, 6, 5, 7)}
    assert due(jobs, state, utc(2026, 6, 10, 12), "UTC") == ["m.j"]
    state["m.j"] = latest_slot(jobs["m.j"], utc(2026, 6, 10, 12), "UTC")
    assert due(jobs, state, utc(2026, 6, 10, 12), "UTC") == []


def test_first_seen_job_is_not_due_and_is_recorded_by_first_seen():
    jobs = {"m.j": parse_spec("07:00")}
    now = utc(2026, 6, 10, 12)
    assert due(jobs, {}, now, "UTC") == []
    assert sch.first_seen(jobs, {}, now, "UTC") == {"m.j": utc(2026, 6, 10, 7)}
    assert sch.first_seen(jobs, {"m.j": utc(2026, 6, 1)}, now, "UTC") == {}


def test_due_is_sorted_by_slot_then_id():
    jobs = {"b.late": parse_spec("09:00"), "z.early": parse_spec("06:00"), "a.late": parse_spec("09:00")}
    old = utc(2026, 6, 1)
    state = {j: old for j in jobs}
    assert due(jobs, state, utc(2026, 6, 10, 12), "UTC") == ["z.early", "a.late", "b.late"]


# ---------------------------------------------------------------- schedule file

DEFAULTS = {"meeting-notes.daily": "07:15", "feeds.hourly": "hourly"}


def write(home, text):
    (home / "schedule.toml").write_text(text, encoding="utf-8")


def test_load_schedule_defaults_without_a_file(tmp_path):
    jobs = load_schedule(tmp_path, DEFAULTS)
    assert set(jobs) == set(DEFAULTS)


def test_load_schedule_override_and_disable(tmp_path):
    write(
        tmp_path,
        'schema = "midstory.schedule/1"\n[jobs."meeting-notes.daily"]\nschedule = "07:30"\n[jobs."feeds.hourly"]\nenabled = false\n',
    )
    jobs = load_schedule(tmp_path, DEFAULTS)
    assert jobs == {"meeting-notes.daily": parse_spec("07:30")}


@pytest.mark.parametrize(
    "body, words",
    [
        ('[jobs."nope.job"]\nenabled = false\n', "nope.job"),
        ('[jobs."feeds.hourly"]\nspeed = 3\n', "speed"),
        ('[jobs."feeds.hourly"]\nschedule = "noon"\n', "not a schedule"),
        ('[jobs."feeds.hourly"]\nenabled = "no"\n', "true or false"),
        ("colour = 1\n", "colour"),
    ],
)
def test_load_schedule_refuses(tmp_path, body, words):
    write(tmp_path, 'schema = "midstory.schedule/1"\n' + body)
    with pytest.raises(SchedulerError, match=words):
        load_schedule(tmp_path, DEFAULTS)


def test_load_schedule_refuses_unknown_schema_and_bad_toml(tmp_path):
    write(tmp_path, 'schema = "midstory.schedule/2"\n')
    with pytest.raises(SchedulerError, match="schema"):
        load_schedule(tmp_path, DEFAULTS)
    write(tmp_path, "[[[")
    with pytest.raises(SchedulerError, match="TOML"):
        load_schedule(tmp_path, DEFAULTS)


def test_bad_default_schedule_refuses(tmp_path):
    with pytest.raises(SchedulerError):
        load_schedule(tmp_path, {"a.b": "whenever"})


# ---------------------------------------------------------------- state


def test_state_round_trip_and_format(tmp_path):
    s1, t1 = utc(2026, 6, 10, 7), utc(2026, 6, 10, 7, 1)
    sch.write_state(tmp_path, {"a.b": s1}, {"a.b": t1})
    raw = json.loads((tmp_path / "state" / "scheduler.json").read_text())
    assert raw["schema"] == "midstory.scheduler-state/1"
    assert raw["jobs"]["a.b"]["slot"].endswith("+00:00") and raw["jobs"]["a.b"]["started"].endswith("+00:00")
    assert sch.read_state(tmp_path) == {"a.b": s1}


def test_state_missing_is_empty_and_unknown_schema_refused(tmp_path):
    assert sch.read_state(tmp_path) == {}
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "scheduler.json").write_text('{"schema": "midstory.scheduler-state/9", "jobs": {}}')
    with pytest.raises(SchedulerError, match="schema"):
        sch.read_state(tmp_path)
    (tmp_path / "state" / "scheduler.json").write_text("{not json")
    with pytest.raises(SchedulerError, match="damaged"):
        sch.read_state(tmp_path)


def test_state_write_is_atomic(tmp_path, monkeypatch):
    sch.write_state(tmp_path, {"a.b": utc(2026, 6, 10, 7)}, {})
    before = (tmp_path / "state" / "scheduler.json").read_text()
    synced, replaced = [], []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (replaced.append((os.path.dirname(a), os.path.dirname(b))), real_replace(a, b))[1])
    sch.write_state(tmp_path, {"a.b": utc(2026, 6, 11, 7)}, {})
    assert synced and replaced and replaced[0][0] == replaced[0][1]  # fsync'd, temp file in the same folder
    assert list((tmp_path / "state").iterdir()) == [tmp_path / "state" / "scheduler.json"]
    # a failed replace leaves the old file whole and no temp file behind
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        sch.write_state(tmp_path, {"a.b": utc(2026, 6, 12, 7)}, {})
    assert (tmp_path / "state" / "scheduler.json").read_text() != before  # (from the 06-11 write)
    assert json.loads((tmp_path / "state" / "scheduler.json").read_text())["jobs"]["a.b"]["slot"].startswith("2026-06-11")
    assert [p.name for p in (tmp_path / "state").iterdir()] == ["scheduler.json"]


# ---------------------------------------------------------------- tick

D2 = {"m.a": "07:00", "m.b": "08:00"}


def test_first_tick_starts_nothing_then_next_day_runs_each_once(tmp_path):
    ran = []
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 12)) == []
    assert sch.read_state(tmp_path) == {"m.a": utc(2026, 6, 10, 7), "m.b": utc(2026, 6, 10, 8)}
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 13)) == []
    # asleep for days: one run each, in slot order
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 14, 12)) == ["m.a", "m.b"]
    assert ran == ["m.a", "m.b"]
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 14, 12, 1)) == []


def test_tick_uses_the_zone_from_config(tmp_path):
    z = zone("Europe/Berlin")
    (tmp_path / "config.toml").write_text(
        f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n[time]\nzone = "Europe/Berlin"\n'
    )
    ran = []
    tick(tmp_path, defaults={"m.a": "07:00"}, run_job=ran.append, now=utc(2026, 6, 10, 12))
    # 07:00 Berlin (summer) is 05:00 UTC
    assert tick(tmp_path, defaults={"m.a": "07:00"}, run_job=ran.append, now=utc(2026, 6, 11, 4, 59)) == []
    assert tick(tmp_path, defaults={"m.a": "07:00"}, run_job=ran.append, now=utc(2026, 6, 11, 5, 0)) == ["m.a"]
    assert z  # tz database present


def test_stop_file_starts_nothing_and_changes_no_state(tmp_path):
    sch.write_state(tmp_path, {"m.a": utc(2026, 6, 1)}, {})
    before = (tmp_path / "state" / "scheduler.json").read_text()
    (tmp_path / "STOP").write_text("")
    ran = []
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 12)) == []
    assert ran == [] and (tmp_path / "state" / "scheduler.json").read_text() == before
    assert not (tmp_path / "scheduler.lock").exists()


def test_tick_returns_at_once_when_the_lock_is_held(tmp_path):
    sch.write_state(tmp_path, {"m.a": utc(2026, 6, 1)}, {})
    with open(tmp_path / "scheduler.lock", "a+") as other:  # a different open file description
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        ran = []
        assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 12)) == []
        assert ran == []
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 12)) == ["m.a"]


def test_a_failing_job_is_logged_and_the_next_still_runs(tmp_path):
    sch.write_state(tmp_path, {"m.a": utc(2026, 6, 1), "m.b": utc(2026, 6, 1)}, {})
    ran = []

    def run_job(job):
        ran.append(job)
        if job == "m.a":
            raise RuntimeError("boom\nwith two lines")

    assert tick(tmp_path, defaults=D2, run_job=run_job, now=utc(2026, 6, 10, 12)) == ["m.a", "m.b"]
    assert ran == ["m.a", "m.b"]
    lines = (tmp_path / "logs" / "scheduler.log").read_text().splitlines()
    assert len(lines) == 1 and "m.a" in lines[0] and "boom" in lines[0]
    # the failed job is not retried by the next tick
    assert tick(tmp_path, defaults=D2, run_job=run_job, now=utc(2026, 6, 10, 12, 1)) == []


def test_slot_is_recorded_before_run_job_is_called(tmp_path):
    sch.write_state(tmp_path, {"m.a": utc(2026, 6, 1)}, {})
    seen = []
    tick(tmp_path, defaults={"m.a": "07:00"}, run_job=lambda j: seen.append(sch.read_state(tmp_path)[j]), now=utc(2026, 6, 10, 12))
    assert seen == [utc(2026, 6, 10, 7)]


def test_a_bad_schedule_file_is_logged_not_raised(tmp_path):
    write(tmp_path, "[[[")
    ran = []
    assert tick(tmp_path, defaults=D2, run_job=ran.append, now=utc(2026, 6, 10, 12)) == []
    assert "schedule.toml" in (tmp_path / "logs" / "scheduler.log").read_text()


def test_tick_with_a_broken_config_starts_nothing_and_logs(tmp_path):
    from datetime import datetime, timezone

    from midstory.scheduler import tick

    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text('schema = "midstory.config/1"\n[notes]\nroot = 7\n', encoding="utf-8")
    started = []
    out = tick(home, defaults={"meeting-notes.daily": "07:15"}, run_job=started.append,
               now=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc))
    assert out == [] and started == []
    log = (home / "logs" / "scheduler.log").read_text(encoding="utf-8")
    assert "config" in log and len(log.strip().splitlines()) == 1
