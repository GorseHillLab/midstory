"""tick, schedule, calendar, transcripts, notify and lookout. Nothing touches the OS, the network or a real `claude`."""

import io
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from runner_env import DEMO, Env

from midstory import asks, scheduler
from midstory.agents import RecordedAdapter
from midstory.cli import background, main
from midstory.cli.common import Home
from midstory.lookout import pairing
from midstory.lookout import server as lookout_server

NOW_T = datetime(2026, 12, 2, 12, 5, tzinfo=timezone.utc)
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
    assert seen["command"] == [sys.executable, "-I", *(["-B"] if sys.flags.dont_write_bytecode else []), "-m", "midstory"]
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


# ------------------------------------------------------------------ lookout


def test_lookout_builds_its_context_and_prints_a_local_address(env, monkeypatch, capsys):
    calls = {}
    monkeypatch.setattr(lookout_server._Server, "serve_forever", lambda self, *a, **k: calls.update(served=True))
    real = lookout_server.make_server

    def spy(home, ctx, host, port, allowed):
        calls.update(home=home, ctx=ctx, host=host, allowed=allowed)
        return real(home, ctx, host, port, allowed)

    monkeypatch.setattr(lookout_server, "make_server", spy)
    assert main(["lookout", "--port", "0", "--allow-host", "laptop.example.com"]) == 0
    out = capsys.readouterr().out
    assert calls["served"] and calls["host"] == "127.0.0.1" and calls["allowed"] == ("laptop.example.com",)
    assert "http://127.0.0.1:" in out
    ctx = calls["ctx"]
    assert set(ctx.handlers()) >= {"apply_proposal", "set_job_state"}
    assert ctx.jobs()[JOB] == "shadow"
    assert ctx.now().tzinfo is not None and ctx.writer() is not None


def test_lookout_refuses_a_public_address(env, capsys):
    assert main(["lookout", "--host", "0.0.0.0", "--port", "0"]) == 1
    assert capsys.readouterr().err.strip()


# ------------------------------------------------------------------ the Lookout as a desktop app


def test_schedule_install_installs_the_lookout_service_unless_told_not_to(env, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "launchd")
    monkeypatch.setattr(scheduler, "install", lambda backend, **kw: seen.append(kw["lookout"]) or [])
    assert main(["schedule", "install"]) == 0
    assert "lookout open" in capsys.readouterr().out
    assert main(["schedule", "install", "--no-lookout"]) == 0
    assert seen == [True, False]


def test_schedule_install_on_cron_says_how_to_start_the_lookout(env, monkeypatch, capsys):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "cron")
    monkeypatch.setattr(scheduler, "install", lambda backend, **kw: [])
    assert main(["schedule", "install"]) == 0
    out = capsys.readouterr().out
    assert "cron can't keep the Lookout running" in out and "midstory lookout --home" in out
    assert main(["schedule", "install", "--no-lookout"]) == 0
    assert "cron can't" not in capsys.readouterr().out


def test_schedule_uninstall_and_check_include_the_lookout(env, monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "systemd")
    monkeypatch.setattr(scheduler, "uninstall", lambda backend, **kw: seen.append(kw["lookout"]) or [])
    monkeypatch.setattr(scheduler, "check", lambda backend, **kw: seen.append(kw["lookout"]) or [])
    assert main(["schedule", "uninstall"]) == 0 and main(["schedule", "check"]) == 0
    assert seen == [True, True]


def fake_opener(monkeypatch, returncode=0, up=True):
    calls = []
    monkeypatch.setattr(background.subprocess, "run", lambda args, **kw: calls.append(args) or type("R", (), {"returncode": returncode})())
    monkeypatch.setattr(background, "_lookout_is_up", lambda host, port: up)
    return calls


def test_lookout_open_opens_one_fresh_link_in_the_browser(env, monkeypatch, capsys):
    calls = fake_opener(monkeypatch)
    monkeypatch.setattr(background.sys, "platform", "darwin")
    assert main(["lookout", "open", "--port", "8123"]) == 0
    (args,) = calls
    assert args[0] == "open" and len(args) == 2
    assert "/pair/" not in args[1]  # the opener gets a private forwarding file, never the link itself
    link = re.search(r'url=(http://[^"]+)"', Path(args[1]).read_text(encoding="utf-8")).group(1)
    assert link.startswith("http://127.0.0.1:8123/pair/")
    code = link.rsplit("/", 1)[1]
    assert pairing.code_is_open(env.home, code, datetime.now(timezone.utc))
    assert len(list((env.home / "state").rglob("*"))) >= 1
    out = capsys.readouterr().out
    assert "Pair this device" in out and "doesn't seem to be running" not in out
    assert code not in out  # the link is only printed when the browser could not be opened


def test_lookout_open_uses_xdg_open_on_linux_and_makes_exactly_one_code(env, monkeypatch):
    calls = fake_opener(monkeypatch)
    monkeypatch.setattr(background.sys, "platform", "linux")
    made = []
    real = pairing.new_code
    monkeypatch.setattr(pairing, "new_code", lambda *a, **k: made.append(1) or real(*a, **k))
    assert main(["lookout", "open"]) == 0
    assert calls[0][0] == "xdg-open" and len(made) == 1


def test_lookout_open_says_how_to_start_the_lookout_when_it_is_not_running(env, monkeypatch, capsys):
    calls = fake_opener(monkeypatch, up=False)
    made = []
    real = pairing.new_code
    monkeypatch.setattr(pairing, "new_code", lambda *a, **k: made.append(1) or real(*a, **k))
    assert main(["lookout", "open"]) == 1
    out = capsys.readouterr().out
    assert "isn't running" in out and "midstory schedule install" in out and "midstory lookout --home" in out
    assert calls == [] and made == []  # nothing opened, no pairing code made
    assert "/pair/" not in out


def test_lookout_open_prints_the_link_when_no_browser_opens(env, monkeypatch, capsys):
    fake_opener(monkeypatch, returncode=1)
    assert main(["lookout", "open"]) == 1
    assert "/pair/" in capsys.readouterr().out


def test_lookout_open_handles_a_missing_opener(env, monkeypatch, capsys):
    def boom(args, **kw):
        raise FileNotFoundError(args[0])

    monkeypatch.setattr(background.subprocess, "run", boom)
    monkeypatch.setattr(background, "_lookout_is_up", lambda host, port: True)
    assert main(["lookout", "open"]) == 1
    assert "/pair/" in capsys.readouterr().out


# ------------------------------------------------------------------ recovery card and heartbeat


RUN = "20261202T121503Z-3f9a0c1e"


def crashed_write(env):
    """A journal left `applying` by a crash, with one note the person edited on top of the change's text."""
    import base64
    import hashlib

    notes = env.notes / "Daily"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "a.md").write_text("alpha\nAGENT APPEND\nmy own line\n")
    folder = env.home / "changes" / RUN
    folder.mkdir(parents=True)
    after = hashlib.sha256(b"alpha\nAGENT APPEND\n").hexdigest()
    (folder / "journal.json").write_text(json.dumps({
        "schema": "midstory.journal/1", "run_id": RUN, "state": "applying", "created_dirs": [], "files": [
            {"path": "Daily/a.md", "prior": base64.b64encode(b"alpha\n").decode(), "after": after,
             "tmp": ".midstory-tmp-00000000", "trash": False, "mode": None}],
    }))


def cards(env):
    return [a for a in asks.list_open(env.home, datetime.now(timezone.utc)) if a.module == "midstory"]


def test_recovery_that_leaves_notes_as_found_raises_one_card_by_title(env):
    from midstory.cli import common
    crashed_write(env)
    background.tick_once(common.open_home(env.home), NOW_T)
    found = cards(env)
    assert len(found) == 1
    assert "a" in found[0].body and "can still be undone" in found[0].body
    assert "/" not in found[0].body and ".md" not in found[0].body and RUN not in found[0].body


def test_a_second_tick_adds_no_second_card(env):
    from midstory.cli import common
    crashed_write(env)
    background.tick_once(common.open_home(env.home), NOW_T)
    background.tick_once(common.open_home(env.home), NOW_T)
    assert len(cards(env)) == 1


def test_recovery_that_left_nothing_raises_no_card(env, monkeypatch):
    from midstory.cli import common
    from midstory.writer import Writer

    monkeypatch.setattr(Writer, "recover", lambda self: [RUN])  # a run id with no left-as-found journal
    background.tick_once(common.open_home(env.home), NOW_T)
    assert cards(env) == []


def test_recovery_card_is_raised_for_many_long_note_names(env, monkeypatch):
    from midstory.cli import common
    from midstory.writer import Writer

    folder = env.home / "changes" / RUN
    folder.mkdir(parents=True)
    names = [f"Daily/Note number {i} {'long title ' * 8}.md" for i in range(12)] + ["index.md.md"]
    (folder / "journal.json").write_text(json.dumps({"state": "rolled_back", "left_as_found": names}))
    monkeypatch.setattr(Writer, "recover", lambda self: [RUN])
    background.tick_once(common.open_home(env.home), NOW_T)
    found = cards(env)
    assert len(found) == 1 and "and 10 more" in found[0].body and len(found[0].body) < 600
    # A title that reads as a file name (shown first) still gets its card, worded plainly.
    other = "20261202T121503Z-3f9a0c1f"
    folder2 = env.home / "changes" / other
    folder2.mkdir(parents=True)
    (folder2 / "journal.json").write_text(json.dumps({"state": "rolled_back", "left_as_found": ["index.md.md"]}))
    monkeypatch.setattr(Writer, "recover", lambda self: [other])
    background.tick_once(common.open_home(env.home), NOW_T)
    assert any("some notes" in c.body for c in cards(env))


def test_an_idle_tick_writes_the_heartbeat(env):
    from midstory.cli import common
    assert not (env.home / "state" / "tick.heartbeat").exists()
    background.tick_once(common.open_home(env.home), NOW_T)  # nothing is due
    beat = env.home / "state" / "tick.heartbeat"
    assert beat.read_text().strip() == NOW_T.isoformat()
    assert stat.S_IMODE(beat.stat().st_mode) == 0o600


def test_a_tick_with_stop_still_writes_the_heartbeat(env):
    from midstory.cli import common
    (env.home / "STOP").write_text("")
    background.tick_once(common.open_home(env.home), NOW_T)
    assert (env.home / "state" / "tick.heartbeat").exists()


def _tick_with_a_blocking_ask(env, monkeypatch, config_extra):
    sent = []
    monkeypatch.setattr(background.notify, "send_alerts", lambda home, alerts, **k: sent.append((list(alerts), k)) or [])
    if config_extra:
        p = env.home / "config.toml"
        p.write_text(p.read_text() + config_extra)
    asks.raise_ask(
        env.home, module="meeting-notes", title="A blocking question?", body="Body.", blocks=True,
        options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="blk",
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOPIC))
    assert main(["notify", "set"]) == 0
    assert main(["tick"]) == 0
    return sent


def test_tick_in_private_mode_asks_for_a_private_push_with_no_link(env, monkeypatch):
    sent = _tick_with_a_blocking_ask(env, monkeypatch, "\n[notify]\nprivate = true\n[lookout]\nport = 8123\n")
    ((alerts, kwargs),) = sent
    assert alerts[0].count == 1 and kwargs == {"private": True}


def test_tick_without_the_key_keeps_the_old_behaviour(env, monkeypatch):
    ((alerts, kwargs),) = _tick_with_a_blocking_ask(env, monkeypatch, "")
    assert kwargs == {"private": False}


def test_notify_alone_says_which_mode_is_on_and_how_to_change_it(env, monkeypatch, capsys):
    assert main(["notify"]) == 0
    out = capsys.readouterr().out
    assert "Private notifications are off" in out and "private = true" in out and "config.toml" in out
    p = env.home / "config.toml"
    p.write_text(p.read_text() + "\n[notify]\nprivate = true\n")
    assert main(["notify"]) == 0
    out = capsys.readouterr().out
    assert "Private notifications are on" in out and "private = false" in out
    assert "no link to your Lookout" in out


# ------------------------------------------------------------------ a tick after an update


def test_a_stamp_naming_an_older_version_lets_a_tick_run_every_step(env, monkeypatch):
    ran = []
    monkeypatch.setattr(background, "_tick_jobs", lambda home, now: ran.append("jobs"))
    monkeypatch.setattr(background, "_tick_prune", lambda home, now: ran.append("prune"))
    scheduler.stamp_path(env.home).parent.mkdir(parents=True, exist_ok=True)
    scheduler.stamp_path(env.home).write_text("0.0.1\n/old/python\n")
    assert main(["tick"]) == 0
    assert ran == ["jobs", "prune"]


def test_a_stamp_rewritten_during_a_tick_skips_the_later_steps_but_writes_the_heartbeat(env, monkeypatch):
    ran = []
    scheduler.write_runtime_stamp(env.home)

    def jobs(home, now):
        ran.append("jobs")
        scheduler.stamp_path(env.home).write_text("9.9.9\n/some/newer/python\n")

    monkeypatch.setattr(background, "_tick_jobs", jobs)
    monkeypatch.setattr(background, "_tick_prune", lambda home, now: ran.append("prune"))
    assert main(["tick", "--service"]) == 0
    assert ran == ["jobs"]
    assert "Midstory was updated" in (env.home / "logs" / "tick.log").read_text()
    assert background.heartbeat_path(env.home).exists()  # still says the timer is alive


def test_a_tick_changes_nothing_when_there_is_no_stamp(env, monkeypatch):
    ran = []
    monkeypatch.setattr(background, "_tick_jobs", lambda home, now: ran.append("jobs"))
    assert not scheduler.stamp_path(env.home).exists()
    assert main(["tick"]) == 0 and ran == ["jobs"]


def test_a_hand_run_tick_ignores_a_changed_stamp(env, monkeypatch):
    ran = []
    scheduler.write_runtime_stamp(env.home)

    def jobs(home, now):
        ran.append("jobs")
        scheduler.stamp_path(env.home).write_text("9.9.9\n/some/newer/python\n")

    monkeypatch.setattr(background, "_tick_jobs", jobs)
    monkeypatch.setattr(background, "_tick_prune", lambda home, now: ran.append("prune"))
    assert main(["tick"]) == 0
    assert ran == ["jobs", "prune"]


def test_a_private_push_carries_no_host_name_anywhere(env, monkeypatch):
    import urllib.request

    seen = []

    class Opener:
        def open(self, request, timeout=None):
            seen.append((request.full_url, dict(request.header_items()), request.data))

            class Resp:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            return Resp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: Opener())
    extra = '\n[notify]\nprivate = true\n[lookout]\nallowed_hosts = ["laptop.example.com"]\n'
    p = env.home / "config.toml"
    p.write_text(p.read_text() + extra)
    asks.raise_ask(
        env.home, module="meeting-notes", title="A blocking question?", body="Body.", blocks=True,
        options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="blk",
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOPIC))
    assert main(["notify", "set"]) == 0
    assert main(["tick"]) == 0
    assert seen, "a push should have been sent"
    for url, headers, data in seen:
        everything = repr(headers) + data.decode() + url.split("/", 3)[-1]
        assert "laptop.example.com" not in everything
        assert not any(k.lower() == "click" for k in headers)


def _pair(env, kind, platform):
    code = pairing.new_code(env.home)
    assert pairing.use_code(env.home, code, "Pat's device", kind=kind, platform=platform)


def _clicks_sent(env, monkeypatch, config_extra):
    """The Click headers of the pushes a tick sends for one blocking ask (no network)."""
    import urllib.request

    seen = []

    class Opener:
        def open(self, request, timeout=None):
            seen.append(dict(request.header_items()))

            class Resp:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            return Resp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: Opener())
    p = env.home / "config.toml"
    p.write_text(p.read_text() + config_extra)
    ask = asks.raise_ask(
        env.home, module="meeting-notes", title="A blocking question?", body="Body.", blocks=True,
        options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="blk",
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOPIC))
    assert main(["notify", "set"]) == 0
    assert main(["tick"]) == 0
    assert seen
    return [h.get("Click") for h in seen], ask.id


HOSTS = '\n[lookout]\nallowed_hosts = ["laptop.example.com"]\n'


def test_an_iphone_app_paired_gets_the_ask_link_in_a_normal_push(env, monkeypatch):
    _pair(env, "app", "iphone")
    clicks, ask_id = _clicks_sent(env, monkeypatch, HOSTS)
    assert clicks == [f"midstory://asks/{ask_id}"]


def test_an_iphone_app_paired_gets_the_bare_link_in_private_mode(env, monkeypatch):
    _pair(env, "app", "iphone")
    clicks, ask_id = _clicks_sent(env, monkeypatch, HOSTS + "[notify]\nprivate = true\n")
    assert clicks == ["midstory://"] and ask_id not in repr(clicks)


@pytest.mark.parametrize("extra", ["", "[notify]\nprivate = true\n"])
@pytest.mark.parametrize(("kind", "platform"), [("app", "mac"), ("browser", "iphone"), ("app", "other")])
def test_other_devices_do_not_turn_the_app_link_on(env, monkeypatch, kind, platform, extra):
    _pair(env, kind, platform)
    clicks, _ = _clicks_sent(env, monkeypatch, HOSTS + extra)
    assert clicks == [None]


def test_no_device_paired_sends_no_link_and_no_host_name(env, monkeypatch):
    clicks, _ = _clicks_sent(env, monkeypatch, HOSTS)
    assert clicks == [None]


# ------------------------------------------------------------------ a tick fixes a stale stamp itself


def _fake_app(tmp_path, build, sha):
    import plistlib

    contents = tmp_path / "Midstory.app" / "Contents"
    (contents / "Resources" / "runtime" / "bin").mkdir(parents=True, exist_ok=True)
    (contents / "Resources" / "midstory-build.json").write_text('{"package_sha256": "%s"}' % sha)
    with open(contents / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleVersion": build}, fh)
    return str(contents / "Resources" / "runtime" / "bin" / "python3")


def test_a_service_tick_moves_the_stamp_to_the_app_it_runs_on_and_a_hand_run_tick_does_not(env, monkeypatch, tmp_path):
    import sys

    monkeypatch.setattr(background, "_tick_jobs", lambda home, now: None)
    monkeypatch.setattr(background, "_tick_prune", lambda home, now: None)
    py = _fake_app(tmp_path, "7", "a" * 64)
    monkeypatch.setattr(sys, "executable", py)
    scheduler.write_runtime_stamp(env.home)
    old = scheduler.read_stamp(env.home)
    _fake_app(tmp_path, "8", "b" * 64)
    assert main(["tick"]) == 0 and scheduler.read_stamp(env.home) == old
    assert main(["tick", "--service"]) == 0
    assert scheduler.read_stamp(env.home) == scheduler.runtime_stamp(py) != old
    assert "version stamp" in (env.home / "logs" / "tick.log").read_text()


def test_a_service_tick_from_an_older_build_leaves_the_stamp_and_logs_it(env, monkeypatch, tmp_path):
    import sys

    monkeypatch.setattr(background, "_tick_jobs", lambda home, now: None)
    monkeypatch.setattr(background, "_tick_prune", lambda home, now: None)
    py = _fake_app(tmp_path, "9", "a" * 64)
    monkeypatch.setattr(sys, "executable", py)
    scheduler.write_runtime_stamp(env.home)
    kept = scheduler.read_stamp(env.home)
    _fake_app(tmp_path, "8", "b" * 64)
    assert main(["tick", "--service"]) == 0 and main(["tick", "--service"]) == 0
    assert scheduler.read_stamp(env.home) == kept
    assert (env.home / "logs" / "tick.log").read_text().count("older than the recorded build") == 1
