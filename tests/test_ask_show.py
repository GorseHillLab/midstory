"""`midstory ask show ID`: one ask in full, with the diff of an apply question. Invented data, temporary folders."""

import json
from datetime import datetime, timezone

import pytest
from runner_env import Env

from midstory import asks
from midstory.cli import main

JOB = "meeting-notes.daily"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def apply_ask(env, capsys):
    env.set_state(JOB, "ask")
    assert main(["run", JOB, "--recorded", str(env.recorded(JOB))]) == 0
    capsys.readouterr()
    return next(a for a in env.open_asks() if a["options"])


def test_show_prints_the_question_its_options_and_the_whole_diff(env, capsys):
    ask = apply_ask(env, capsys)
    assert main(["ask", "show", ask["id"][:6]]) == 0
    out = capsys.readouterr().out
    assert ask["title"] in out and "- yes:" in out and "- no:" in out
    plan = json.loads((env.home / "runs" / ask["action"]["run_id"] / "plan.json").read_text())
    assert plan["ops"]
    for op in plan["ops"]:
        assert op["path"] in out
        for line in op["diff"].splitlines():
            assert line in out


def test_the_list_points_at_show_for_an_apply_question(env, capsys):
    ask = apply_ask(env, capsys)
    assert main(["ask"]) == 0
    out = capsys.readouterr().out
    assert f"midstory ask show {ask['id'][:6]}" in out and "midstory ask show ID" in out


def test_show_refuses_when_the_plan_does_not_match_the_question(env, capsys):
    ask = apply_ask(env, capsys)
    plan_file = env.home / "runs" / ask["action"]["run_id"] / "plan.json"
    plan = json.loads(plan_file.read_text())
    plan["plan_sha256"] = "0" * 64
    plan_file.write_text(json.dumps(plan))
    assert main(["ask", "show", ask["id"][:6]]) == 1
    out = capsys.readouterr().out
    assert "could not be shown, so it cannot be approved" in out
    assert "The changes (" not in out  # nothing is shown from a plan that does not match


def test_show_prints_a_long_diff_whole_and_says_why(env, capsys):
    ask = apply_ask(env, capsys)
    plan_file = env.home / "runs" / ask["action"]["run_id"] / "plan.json"
    plan = json.loads(plan_file.read_text())
    plan["ops"][0]["diff"] = "\n".join(f"+line {n}" for n in range(3500))
    plan_file.write_text(json.dumps(plan))
    # the question is bound to the plan hash, which is not over the diff text, so the plan still matches
    assert main(["ask", "show", ask["id"][:6]]) == 0
    out = capsys.readouterr().out
    assert "cannot show it whole" in out and "+line 0" in out and "+line 3499" in out


def test_show_a_plain_question_and_an_unknown_id(env, capsys):
    opts = [asks.Option("yes", "Yes please", True), asks.Option("no", "Not now")]
    q = asks.raise_ask(env.home, module="meeting-notes", title="A plain question?", body="Body text.", options=opts,
                       dedupe_key="a", now=datetime.now(timezone.utc))
    assert main(["ask", "show", q.id[:6]]) == 0
    out = capsys.readouterr().out
    assert "A plain question?" in out and "Body text." in out and "yes: Yes please (recommended)" in out and "changes" not in out
    assert main(["ask", "show", "ffffff"]) != 0
    assert "No open ask has that id" in capsys.readouterr().err
