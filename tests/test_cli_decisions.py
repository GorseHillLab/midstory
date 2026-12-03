"""The ask commands: list, answer, dismiss, and asking to move a job's state. Invented data, temporary folders."""

import json
from datetime import datetime, timezone

import pytest
from runner_env import Env

from midstory import asks, jobstate
from midstory.cli import main

JOB = "meeting-notes.daily"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def raise_two(env, id_a=None):
    opts = [asks.Option("yes", "Yes please"), asks.Option("no", "Not now", True)]
    return [
        asks.raise_ask(env.home, module="meeting-notes", title=f"Question number {n}?", body="A plain question.", options=opts,
                       dedupe_key=f"q{n}", now=datetime.now(timezone.utc))
        for n in (1, 2)
    ]


def test_list_nothing(env, capsys):
    assert main(["ask"]) == 0
    assert "Nothing is waiting on you." in capsys.readouterr().out


def test_list_numbers_asks_blockers_first_with_short_ids_and_recommended(env, capsys):
    opts = [asks.Option("yes", "Yes please", True), asks.Option("no", "Not now")]
    plain = asks.raise_ask(env.home, module="meeting-notes", title="A plain question?", body="Body.", options=opts, dedupe_key="a")
    block = asks.raise_ask(env.home, module="meeting-notes", title="A blocking question?", body="Body.", options=opts, blocks=True, dedupe_key="b")
    card = asks.add_card(env.home, module="meeting-notes", title="Something to know", body="Body.")
    assert main(["ask"]) == 0
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln[:1].isdigit()]
    assert lines[0].startswith(f"1. [{block.id[:6]}]") and "blocker" in lines[0]
    assert lines[1].startswith(f"2. [{plain.id[:6]}]")
    assert lines[2].startswith(f"3. [{card.id[:6]}]") and "card" in lines[2]
    assert "yes: Yes please (recommended)" in out and "no: Not now" in out and "(recommended)" in out


def test_answer_by_short_id_applies_the_proposal(env, capsys):
    env.set_state(JOB, "ask")
    assert main(["run", JOB, "--recorded", str(env.recorded(JOB))]) == 0
    capsys.readouterr()
    before = env.snapshot()
    ask = next(a for a in env.open_asks() if a["options"])
    assert main(["ask", "answer", ask["id"][:6], "yes"]) == 0
    out = capsys.readouterr().out
    assert "Answered" in out
    assert f"The change was made. To undo it: midstory undo {ask['action']['run_id']}" in out  # the id step 10 needs
    assert env.snapshot() != before
    assert asks.get(env.home, ask["id"]).answer.via == "cli"
    assert env.record(ask["action"]["run_id"])["applied"] is True


def test_answer_with_text_only_option_no_changes_nothing(env, capsys):
    a, _ = raise_two(env)
    assert main(["ask", "answer", a.id, "no", "--text", "Later, thanks"]) == 0
    assert "midstory undo" not in capsys.readouterr().out  # nothing was changed, so there is nothing to undo
    assert asks.get(env.home, a.id).answer.text == "Later, thanks"


def test_ambiguous_short_id_is_refused(env, capsys):
    # ids start with one of 32 characters, so among 40 open asks two must share a first character
    opts = [asks.Option("yes", "Yes"), asks.Option("no", "No", True)]
    made = [asks.raise_ask(env.home, module="meeting-notes", title="Another question?", body="B.", options=opts, dedupe_key=f"x{n}") for n in range(40)]
    by = {}
    for a in made:
        by.setdefault(a.id[0], []).append(a)
    shared = next(k for k, v in by.items() if len(v) > 1)
    assert main(["ask", "answer", shared, "yes"]) == 1
    assert "More than one" in capsys.readouterr().err
    assert all(asks.get(env.home, a.id).answer is None for a in made)


def test_unknown_id_is_refused(env, capsys):
    raise_two(env)
    assert main(["ask", "answer", "zzzzzz", "yes"]) == 1
    assert "No open ask" in capsys.readouterr().err


def test_a_wrong_option_is_a_plain_error(env, capsys):
    a, _ = raise_two(env)
    assert main(["ask", "answer", a.id, "maybe"]) == 1
    assert "not one of this ask's options" in capsys.readouterr().err


def test_dismiss_a_card_and_refuse_a_decision(env, capsys):
    card = asks.add_card(env.home, module="meeting-notes", title="Something to know", body="Body.")
    a, _ = raise_two(env)
    assert main(["ask", "dismiss", card.id[:6]]) == 0
    assert asks.get(env.home, card.id).answer.dismissed
    capsys.readouterr()
    assert main(["ask", "dismiss", a.id]) == 1
    assert "answered, not dismissed" in capsys.readouterr().err


def test_ask_live_raises_one_ask_and_answering_moves_the_job(env, capsys):
    assert main(["ask", "live", JOB]) == 0
    assert "waiting in the Lookout or with: midstory ask" in capsys.readouterr().out
    assert main(["ask", "live", JOB]) == 0  # the same question isn't raised twice
    pending = env.open_asks()
    assert len(pending) == 1 and pending[0]["action"]["do"] == "set_job_state"
    assert jobstate.get_state(env.home, JOB) == "shadow"
    assert main(["ask", "answer", pending[0]["id"][:6], "yes"]) == 0
    assert jobstate.get_state(env.home, JOB) == "live"


def test_ask_shadow_and_an_unknown_job(env, capsys):
    env.set_state(JOB, "live")
    assert main(["ask", "shadow", JOB]) == 0
    assert json.dumps(env.open_asks()).count('"state": "shadow"') == 1
    assert main(["ask", "live", "nope.nothing"]) == 1
    assert "no job called" in capsys.readouterr().err
    assert jobstate.get_state(env.home, JOB) == "live"  # nothing moved until the ask is answered


@pytest.mark.parametrize("where", ["before", "after"])
def test_home_given_before_or_after_the_nested_command_is_kept(env, capsys, monkeypatch, tmp_path, where):
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "no-such-home"))
    (ask, _) = raise_two(env)
    argv = ["ask", "--home", str(env.home), "dismiss", ask.id] if where == "before" else ["ask", "dismiss", ask.id, "--home", str(env.home)]
    code = main(argv)
    out = capsys.readouterr()
    assert "no-such-home" not in out.out + out.err
    assert asks.get(env.home, ask.id) is not None and code in (0, 1)


def test_ask_confirm_raises_one_ask_and_answering_makes_the_job_ask(env, capsys):
    assert main(["ask", "confirm", JOB]) == 0
    assert main(["ask", "confirm", JOB]) == 0  # the same question isn't raised twice
    capsys.readouterr()
    (ask,) = [a for a in env.open_asks() if a["action"] and a["action"]["do"] == "set_job_state"]
    assert ask["title"] == "Have Meeting notes daily ask before each change?"
    assert ask["action"]["state"] == "ask"
    assert main(["ask", "answer", ask["id"][:6], "yes"]) == 0
    assert jobstate.get_state(env.home, JOB) == "ask"
