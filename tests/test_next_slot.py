"""scheduler.next_slot: the first slot strictly after a moment, through clock changes. Pure functions, no files."""

from datetime import datetime, timezone

import pytest

from midstory import scheduler
from midstory.cli import main

UTC = timezone.utc
BERLIN = "Europe/Berlin"  # spring forward 2026-03-29 02:00 -> 03:00; back 2026-10-25 03:00 -> 02:00


def at(*args):
    return datetime(*args, tzinfo=UTC)


def nxt(text, after, zone="UTC"):
    return scheduler.next_slot(scheduler.parse_spec(text), after, zone)


def test_each_kind_in_a_zone_without_clock_changes():
    now = at(2026, 12, 2, 12, 0)  # a Wednesday
    assert nxt("hourly", now) == at(2026, 12, 2, 13, 0)
    assert nxt("07:15", now) == at(2026, 12, 3, 7, 15)
    assert nxt("13:00", now) == at(2026, 12, 2, 13, 0)
    assert nxt("weekly mon 08:00", now) == at(2026, 12, 7, 8, 0)


def test_strictly_after():
    assert nxt("12:00", at(2026, 12, 2, 12, 0)) == at(2026, 12, 3, 12, 0)
    assert nxt("hourly", at(2026, 12, 2, 12, 0)) == at(2026, 12, 2, 13, 0)
    assert nxt("weekly wed 12:00", at(2026, 12, 2, 12, 0)) == at(2026, 12, 9, 12, 0)


def test_a_naive_time_is_refused():
    with pytest.raises(scheduler.SchedulerError):
        scheduler.next_slot(scheduler.parse_spec("07:15"), datetime(2026, 12, 2, 12, 0), "UTC")


def test_zone_offsets_apply():
    # Berlin is UTC+1 in winter
    assert nxt("07:15", at(2026, 12, 2, 12, 0), BERLIN) == at(2026, 12, 3, 6, 15)


def test_daily_through_spring_forward():
    # 02:30 does not exist on 29 March; it runs at the first moment after the gap, 03:00 CEST = 01:00 UTC
    assert nxt("02:30", at(2026, 3, 28, 12, 0), BERLIN) == at(2026, 3, 29, 1, 0)
    assert nxt("02:30", at(2026, 3, 29, 1, 0), BERLIN) == at(2026, 3, 30, 0, 30)


def test_daily_through_the_repeated_autumn_hour():
    # 02:30 happens twice on 25 October; only the first (00:30 UTC) counts
    assert nxt("02:30", at(2026, 10, 24, 12, 0), BERLIN) == at(2026, 10, 25, 0, 30)
    assert nxt("02:30", at(2026, 10, 25, 0, 30), BERLIN) == at(2026, 10, 26, 1, 30)


def test_weekly_through_both_changes():
    assert nxt("weekly sun 02:30", at(2026, 3, 22, 12, 0), BERLIN) == at(2026, 3, 29, 1, 0)
    assert nxt("weekly sun 02:30", at(2026, 10, 20, 12, 0), BERLIN) == at(2026, 10, 25, 0, 30)
    assert nxt("weekly sun 02:30", at(2026, 10, 25, 0, 30), BERLIN) == at(2026, 11, 1, 1, 30)


def test_hourly_through_both_changes():
    assert nxt("hourly", at(2026, 3, 29, 0, 30), BERLIN) == at(2026, 3, 29, 1, 0)
    assert nxt("hourly", at(2026, 3, 29, 1, 0), BERLIN) == at(2026, 3, 29, 2, 0)
    assert nxt("hourly", at(2026, 10, 25, 0, 30), BERLIN) == at(2026, 10, 25, 1, 0)
    assert nxt("hourly", at(2026, 10, 25, 1, 0), BERLIN) == at(2026, 10, 25, 2, 0)


def test_agrees_with_latest_slot():
    # The slot after t is later than t, and latest_slot at that slot is the slot itself.
    for text in ("hourly", "02:30", "weekly sun 02:30"):
        spec = scheduler.parse_spec(text)
        for start in (at(2026, 3, 28, 12, 0), at(2026, 10, 24, 12, 0), at(2026, 12, 2, 12, 0)):
            slot = scheduler.next_slot(spec, start, BERLIN)
            assert slot > start
            assert scheduler.latest_slot(spec, slot, BERLIN) == slot


def test_schedule_show_prints_a_plain_days_next_times(tmp_path, monkeypatch, capsys):
    from runner_env import Env

    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    env = Env(tmp_path)
    assert main(["schedule", "show"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    jobs = sum(len(m.jobs) for m in env.modules.values())
    assert len(lines) == jobs and all("; next 20" in line and "(UTC)" in line for line in lines)
