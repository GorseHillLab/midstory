"""The run, undo, status and privacy commands. Invented data, temporary folders, a recorded agent."""

import pytest
from runner_env import Env

from midstory.cli import main

JOB = "meeting-notes.daily"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def rec(env):
    return str(env.recorded(JOB))


def test_run_recorded_in_shadow_keeps_the_proposal_and_changes_nothing(env, capsys):
    before = env.snapshot()
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    out = capsys.readouterr().out
    assert "ran as planned" in out and "shadow" in out and "nothing was changed" in out
    assert env.snapshot() == before


def test_run_in_ask_state_raises_an_ask_and_says_so(env, capsys):
    env.set_state(JOB, "ask")
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    out = capsys.readouterr().out
    assert "A question is waiting" in out and "midstory ask" in out
    assert [a["action"]["do"] for a in env.open_asks() if a["options"]] == ["apply_proposal"]


def test_run_live_applies_and_names_the_undo(env, capsys):
    env.set_state(JOB, "live")
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    out = capsys.readouterr().out
    assert "The changes were made" in out and "midstory undo" in out


def test_dry_run_prints_a_diff_and_changes_nothing(env, capsys):
    before = env.snapshot()
    assert main(["run", JOB, "--recorded", rec(env), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "+++ b/" in out
    assert env.snapshot() == before
    assert not (env.home / "runs").exists() or not list((env.home / "runs").iterdir())


def test_run_unknown_job_exits_1(env, capsys):
    assert main(["run", "nope.nothing", "--recorded", rec(env)]) == 1
    assert "no job called" in capsys.readouterr().out


def test_run_stopped_by_the_stop_file_exits_1(env, capsys):
    (env.home / "STOP").write_text("")
    assert main(["run", JOB, "--recorded", rec(env)]) == 1
    assert "STOP" in capsys.readouterr().out


def test_undo_without_an_id_undoes_the_newest_then_refuses(env, capsys):
    env.set_state(JOB, "live")
    before = env.snapshot()
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    assert env.snapshot() != before
    capsys.readouterr()
    assert main(["undo"]) == 0
    out = capsys.readouterr().out
    assert "Undone" in out and ".md" in out
    assert env.snapshot() == before
    assert main(["undo"]) == 1
    assert "no change to undo" in capsys.readouterr().err


def test_undo_with_an_id_and_a_refused_second_undo(env, capsys):
    env.set_state(JOB, "live")
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    run_id = next(p.name for p in (env.home / "changes").iterdir())
    capsys.readouterr()
    assert main(["undo", run_id]) == 0
    capsys.readouterr()
    assert main(["undo", run_id]) == 1
    assert "already undone" in capsys.readouterr().err


def test_undo_refuses_when_notes_changed_and_force_goes_ahead(env, capsys):
    env.set_state(JOB, "live")
    assert main(["run", JOB, "--recorded", rec(env)]) == 0
    run_id = next(p.name for p in (env.home / "changes").iterdir())
    target = next(p for p in sorted(env.notes.rglob("*.md")) if "Budget review" in p.name)
    target.write_text(target.read_text() + "\nA later edit by the person.\n")
    capsys.readouterr()
    assert main(["undo", run_id]) == 1
    assert capsys.readouterr().err.strip()
    assert main(["undo", run_id, "--force"]) == 0


def test_undo_bad_id_is_a_plain_refusal(env, capsys):
    assert main(["undo", "not-an-id"]) == 1
    assert "not a valid run id" in capsys.readouterr().err


def test_status_calm(env, capsys):
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Critical" not in out and "failed" not in out
    assert "Nothing is waiting on you." in out or "not yet" in out


def test_status_failing(env, capsys, monkeypatch):
    class Broken:
        name = "broken"

        def run(self, *a):
            from midstory.agents import AgentResult

            return AgentResult(None, 0.0, [], "", "failed")

    from midstory.cli.common import Home

    monkeypatch.setattr(Home, "adapter", lambda self: Broken())
    for _ in range(2):
        assert main(["run", JOB]) == 1
    capsys.readouterr()
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert JOB in out and "ran as planned" not in out.split("\n")[0]
    assert "failed" in out.lower()


def test_privacy_report(env, capsys):
    assert main(["privacy"]) == 0
    out = capsys.readouterr().out
    assert "Midstory privacy report" in out and "may go to" in out


def test_privacy_report_shows_blocked(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    Env(tmp_path, privacy="[privacy]\ncalendar = ['claude']\n")
    assert main(["privacy"]) == 0
    assert "blocked" in capsys.readouterr().out


def test_no_jobs_command_exists(env, capsys):
    with pytest.raises(SystemExit):
        main(["jobs"])


def test_run_text_has_no_control_characters_left():
    from midstory.cli.jobs import _plain

    assert _plain("a\tb\nc\x1b[2J\x9b\x7f\r") == "a\tb\nc?[2J???"


def test_run_prints_a_reason_through_the_plain_helper(env, capsys, monkeypatch):
    from midstory.cli import jobs

    real = jobs.run_job

    def with_escape(*a, **k):
        r = real(*a, **k)
        object.__setattr__(r, "reason", "Stopped \x1b[31mred")
        return r

    monkeypatch.setattr(jobs, "run_job", with_escape)
    main(["run", JOB, "--recorded", rec(env)])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "Stopped ?[31mred" in out
