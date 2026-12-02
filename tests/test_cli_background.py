"""tick, schedule, calendar, transcripts, notify and hub. Nothing touches the OS, the network or a real `claude`."""

import io
import json
import os
import stat
import sys
from datetime import datetime, timezone

import pytest
from runner_env import DEMO, Env

from midstory import asks, scheduler
from midstory.agents import RecordedAdapter
from midstory.cli import background, main
from midstory.cli.common import Home
from midstory.hub import server as hub_server

JOB = "meeting-notes.daily"
LINK = "https://calendar.example.com/private/abc123secret/basic.ics"
TOPIC = "https://ntfy.example.com/pat-example-topic"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    e = Env(tmp_path)
    monkeypatch.setattr(Home, "adapter", lambda self: RecordedAdapter(e.recorded(JOB)))
    return e


def due_now(env):
    """Make the job due: its last slot is long ago."""
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    scheduler.write_state(env.home, {JOB: old}, {JOB: old})


def run_count(env):
    d = env.home / "runs"
    return len(list(d.iterdir())) if d.is_dir() else 0


def log_text(env):
    p = env.home / "logs" / "tick.log"
    return p.read_text() if p.exists() else ""


# ------------------------------------------------------------------ tick


def test_tick_runs_a_due_job_once(env):
    due_now(env)
    assert main(["tick"]) == 0
    assert run_count(env) == 1
    assert main(["tick"]) == 0  # not due again in the same slot
    assert run_count(env) == 1
    assert log_text(env) == ""


def test_tick_logs_a_failing_step_and_still_runs_the_others(env, monkeypatch):
    due_now(env)
    folder = env.tmp / "transcripts-in"
    folder.mkdir()
    (env.home / "state").mkdir(exist_ok=True)
    assert main(["transcripts", "folder", str(folder)]) == 0

    def boom(*a, **k):
        raise RuntimeError("secret detail that must not be logged")

    monkeypatch.setattr(background.transcripts_feed, "sync_folder", boom)
    monkeypatch.setattr(background.approvals, "review", boom)
    assert main(["tick"]) == 0
    assert run_count(env) == 1  # the job still ran
    lines = log_text(env).splitlines()
    assert len(lines) == 2
    assert any("transcripts failed" in ln for ln in lines) and any("approvals failed" in ln for ln in lines)
    assert "secret detail" not in log_text(env)


def test_tick_with_stop_runs_only_recovery_and_expiry(env, monkeypatch):
    due_now(env)
    (env.home / "STOP").write_text("")
    calls = []
    from midstory.writer import Writer

    monkeypatch.setattr(Writer, "recover", lambda self: calls.append("recover") or [])
    monkeypatch.setattr(asks, "expire", lambda *a, **k: calls.append("expire") or [])
    for name in ("review",):
        monkeypatch.setattr(background.approvals, name, lambda *a, **k: calls.append("approvals"))
    monkeypatch.setattr(scheduler, "tick", lambda *a, **k: calls.append("scheduler"))
    monkeypatch.setattr(background.transcripts_feed, "sync_folder", lambda *a, **k: calls.append("transcripts"))
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda *a, **k: calls.append("calendar") or [])
    monkeypatch.setattr(Writer, "prune", lambda self, now=None: calls.append("prune"))
    assert main(["tick"]) == 0
    assert calls == ["recover", "expire"]
    assert run_count(env) == 0


def test_tick_expires_old_asks(env):
    a = asks.raise_ask(
        env.home, module="meeting-notes", title="An old question?", body="Body.",
        options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="old",
        now=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    assert main(["tick"]) == 0
    assert asks.get(env.home, a.id).answer.expired


def test_tick_refreshes_the_calendar_at_most_every_thirty_minutes(env, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(LINK))
    assert main(["calendar", "add"]) == 0
    calls = []
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda home, now=None: calls.append(now) or [])
    assert main(["tick"]) == 0
    assert main(["tick"]) == 0
    assert len(calls) == 1
    state = json.loads((env.home / "state" / "feeds.json").read_text())
    assert "calendar_refreshed" in state and "pruned" in state


def test_tick_does_nothing_for_calendar_without_links(env, monkeypatch):
    calls = []
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda *a, **k: calls.append(1) or [])
    assert main(["tick"]) == 0
    assert calls == []


def test_tick_sends_due_alerts_only_when_a_topic_is_set(env, monkeypatch):
    sent = []
    monkeypatch.setattr(background.notify, "send_alerts", lambda home, alerts, **k: sent.append(list(alerts)) or [])
    # a blocking ask makes a "needs you" alert
    asks.raise_ask(
        env.home, module="meeting-notes", title="A blocking question?", body="Body.", blocks=True,
        options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="blk",
    )
    assert main(["tick"]) == 0
    assert sent == []
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOPIC))
    assert main(["notify", "set"]) == 0
    assert main(["tick"]) == 0
    assert len(sent) == 1


def test_tick_never_raises_without_a_home(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "nothing-here"))
    assert main(["tick"]) == 0


# ------------------------------------------------------------------ schedule


def test_schedule_install_calls_the_scheduler_with_the_expected_arguments(env, monkeypatch, tmp_path, capsys):
    seen = {}
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "launchd")
    monkeypatch.setattr(scheduler, "install", lambda backend, **kw: seen.update(backend=backend, **kw) or ["a-unit-file"])
    monkeypatch.setenv("PATH", "/example/bin:/other/bin")
    assert main(["schedule", "install"]) == 0
    assert seen["backend"] == "auto"
    assert seen["home"] == env.home
    assert seen["command"] == [sys.executable, "-m", "midstory"]
    assert seen["path_env"] == "/example/bin:/other/bin"
    assert seen["unit_dir"] == tmp_path / "userhome" / "Library" / "LaunchAgents"
    assert "a-unit-file" in capsys.readouterr().out


def test_schedule_systemd_unit_folder_and_the_other_verbs(env, monkeypatch, tmp_path, capsys):
    seen = []
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "systemd")
    monkeypatch.setattr(scheduler, "uninstall", lambda backend, **kw: seen.append(("uninstall", kw["unit_dir"])) or [])
    monkeypatch.setattr(scheduler, "check", lambda backend, **kw: seen.append(("check", kw["unit_dir"])) or ["The ticker is not loaded."])
    assert main(["schedule", "uninstall"]) == 0
    assert main(["schedule", "check"]) == 1
    assert "not loaded" in capsys.readouterr().out
    want = tmp_path / "userhome" / ".config" / "systemd" / "user"
    assert seen == [("uninstall", want), ("check", want)]


def test_schedule_check_ok(env, monkeypatch, capsys):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "cron")
    monkeypatch.setattr(scheduler, "check", lambda backend, **kw: [])
    assert main(["schedule", "check"]) == 0


def test_schedule_show_lists_each_job_with_its_next_time(env, capsys):
    assert main(["schedule", "show"]) == 0
    out = capsys.readouterr().out
    assert JOB in out and "morning-brief.daily" in out and out.count("next 20") == 4 and "commitments.weekly" in out


def test_schedule_show_marks_a_switched_off_job(env, capsys):
    (env.home / "schedule.toml").write_text(f'schema = "midstory.schedule/1"\n[jobs."{JOB}"]\nenabled = false\n')
    assert main(["schedule", "show"]) == 0
    assert f"{JOB}: switched off" in capsys.readouterr().out


def test_next_slot_for_each_kind():
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)  # a Wednesday
    nxt = background.next_slot
    assert nxt(scheduler.parse_spec("hourly"), now, "UTC") == datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)
    assert nxt(scheduler.parse_spec("07:15"), now, "UTC") == datetime(2026, 12, 3, 7, 15, tzinfo=timezone.utc)
    assert nxt(scheduler.parse_spec("13:00"), now, "UTC") == datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)
    assert nxt(scheduler.parse_spec("weekly mon 08:00"), now, "UTC") == datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ calendar


def test_calendar_add_reads_stdin_stores_mode_600_and_never_prints_the_link(env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(LINK + "\n"))
    assert main(["calendar", "add"]) == 0
    captured = capsys.readouterr()
    assert "abc123secret" not in captured.out + captured.err
    assert "1 calendar link" in captured.out
    f = env.home / "secrets" / "calendar.urls"
    assert f.read_text().strip() == LINK
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600


def test_calendar_add_refuses_a_bad_link_without_echoing_it(env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("not-a-link-secret-xyz"))
    assert main(["calendar", "add"]) == 1
    captured = capsys.readouterr()
    assert "secret-xyz" not in captured.out + captured.err and "https://" in captured.err


def test_calendar_refresh_prints_result_lines(env, monkeypatch, capsys):
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda home, now=None: [])
    assert main(["calendar", "refresh"]) == 0
    assert "up to date" in capsys.readouterr().out
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda home, now=None: ["calendar link 1 could not be fetched: no answer."])
    assert main(["calendar", "refresh"]) == 1
    assert "calendar link 1 could not be fetched" in capsys.readouterr().out


# ------------------------------------------------------------------ transcripts and notify


def test_transcripts_folder_and_sync(env, capsys):
    shutil_src = DEMO / "feeds" / "transcripts"
    assert main(["transcripts", "folder", str(shutil_src)]) == 0
    sources = json.loads((env.home / "state" / "sources.json").read_text())
    assert sources["schema"] == "midstory.sources/1" and sources["transcripts_folder"] == str(shutil_src.resolve())
    capsys.readouterr()
    assert main(["transcripts", "sync"]) == 0
    assert "Transcripts:" in capsys.readouterr().out


def test_transcripts_sync_new_files_are_counted(env, capsys):
    src = env.tmp / "incoming"
    src.mkdir()
    (src / "standup.txt").write_text("Pat Example: Short standup.\n")
    assert main(["transcripts", "folder", str(src)]) == 0
    capsys.readouterr()
    assert main(["transcripts", "sync"]) == 0
    assert "1 new" in capsys.readouterr().out
    assert (env.home / "feeds" / "transcripts" / "standup.txt").is_file()


def test_transcripts_sync_without_a_folder_and_a_bad_folder(env, capsys):
    assert main(["transcripts", "sync"]) == 1
    assert "No transcripts folder is set" in capsys.readouterr().err
    assert main(["transcripts", "folder", str(env.tmp / "missing")]) == 1
    assert "not a folder" in capsys.readouterr().err


def test_notify_set_reads_stdin_and_never_prints_it(env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOPIC))
    assert main(["notify", "set"]) == 0
    captured = capsys.readouterr()
    assert "pat-example-topic" not in captured.out + captured.err
    f = env.home / "secrets" / "ntfy.url"
    assert f.read_text().strip() == TOPIC and stat.S_IMODE(os.stat(f).st_mode) == 0o600


# ------------------------------------------------------------------ hub


def test_hub_builds_its_context_and_prints_a_local_address(env, monkeypatch, capsys):
    calls = {}
    monkeypatch.setattr(hub_server._Server, "serve_forever", lambda self, *a, **k: calls.update(served=True))
    real = hub_server.make_server

    def spy(home, ctx, host, port, allowed):
        calls.update(home=home, ctx=ctx, host=host, allowed=allowed)
        return real(home, ctx, host, port, allowed)

    monkeypatch.setattr(hub_server, "make_server", spy)
    assert main(["hub", "--port", "0", "--allow-host", "laptop.example.com"]) == 0
    out = capsys.readouterr().out
    assert calls["served"] and calls["host"] == "127.0.0.1" and calls["allowed"] == ("laptop.example.com",)
    assert "http://127.0.0.1:" in out
    ctx = calls["ctx"]
    assert set(ctx.handlers()) >= {"apply_proposal", "set_job_state"}
    assert ctx.jobs()[JOB] == "shadow"
    assert ctx.now().tzinfo is not None and ctx.writer() is not None


def test_hub_refuses_a_public_address(env, capsys):
    assert main(["hub", "--host", "0.0.0.0", "--port", "0"]) == 1
    assert capsys.readouterr().err.strip()
