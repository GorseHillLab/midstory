"""A failed agent run says why, in one plain sentence. A fake `claude` reports each cause; invented data; no network."""

import json
from pathlib import Path

import pytest
from runner_env import NOW, Env, fake_claude, stream

from midstory.agents import FAILURE_SENTENCES, ClaudeAdapter
from midstory.cli import main
from midstory.cli.common import Home
from midstory.proposal import agent_schema
from midstory.runner import run_job

JOB = "meeting-notes.daily"
OUT = {"summary": "s", "ops": [], "notes_for_user": [], "sources": []}
CAUSES = {
    "not_signed_in": "Invalid API key · Please run /login",
    "usage_limit": "Claude AI usage limit reached|1770000000",
}


def error_lines(text):
    return [json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": text})]


def adapter(env, script):
    return ClaudeAdapter(str(script), notes_root=env.notes, home=env.home)


def run(env, ad, minutes=1):
    job = env.modules["meeting-notes"].jobs[0]
    run_dir = env.tmp / "rundir"
    run_dir.mkdir(exist_ok=True)
    return ad.run(job, run_dir, "PROMPT", agent_schema(), "haiku", minutes, 0.5)


@pytest.mark.parametrize("cause", sorted(CAUSES))
def test_the_adapter_names_a_recognised_cause(tmp_path, cause):
    env = Env(tmp_path)
    res = run(env, adapter(env, fake_claude(tmp_path, error_lines(CAUSES[cause]), exit_code=1)))
    assert res.status == "failed" and res.cause == cause


def test_a_missing_claude_is_named_and_a_timeout_is_not_a_cause(tmp_path):
    env = Env(tmp_path)
    res = run(env, ClaudeAdapter(str(tmp_path / "no-such-claude"), notes_root=env.notes, home=env.home))
    assert res.cause == "not_found"
    res = run(env, adapter(env, fake_claude(tmp_path, stream(OUT), sleep=60)), minutes=0.02)
    assert res.status == "timed_out" and res.cause is None


def test_words_in_the_assistants_text_are_never_taken_for_a_cause(tmp_path):
    env = Env(tmp_path)
    said = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Not logged in. usage limit reached"}]}})
    res = run(env, adapter(env, fake_claude(tmp_path, [said] + error_lines("something else broke"), exit_code=1)))
    assert res.status == "failed" and res.cause is None


@pytest.mark.parametrize("cause", sorted(CAUSES))
def test_the_runner_says_the_cause_without_the_agents_words(tmp_path, cause):
    env = Env(tmp_path)
    ad = adapter(env, fake_claude(tmp_path, error_lines(CAUSES[cause]), exit_code=1))
    rec = run_job(env.home, JOB, modules=env.modules, adapter=ad, now=NOW, cache_dir=env.cache)
    assert rec.status == "failed" and rec.reason == FAILURE_SENTENCES[cause]
    assert "/" not in rec.reason and "1770000000" not in rec.reason and "Invalid API key" not in rec.reason


def test_the_runner_says_claude_was_not_found(tmp_path):
    env = Env(tmp_path)
    ad = ClaudeAdapter(str(tmp_path / "no-such-claude"), notes_root=env.notes, home=env.home)
    rec = run_job(env.home, JOB, modules=env.modules, adapter=ad, now=NOW, cache_dir=env.cache)
    assert rec.status == "failed" and "not found" in rec.reason and "PATH" in rec.reason


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def use_failing_claude(monkeypatch, tmp_path, text):
    script = fake_claude(tmp_path, error_lines(text), exit_code=1)
    monkeypatch.setattr(Home, "adapter", lambda self: ClaudeAdapter(str(script), notes_root=self.config.notes_root, home=self.path))


def test_run_says_why_and_names_the_real_log(cli_env, capsys, monkeypatch, tmp_path):
    use_failing_claude(monkeypatch, tmp_path, CAUSES["not_signed_in"])
    assert main(["run", JOB]) == 1
    out = capsys.readouterr().out
    assert "Claude Code is not signed in: run `claude` once and sign in." in out
    assert "/login" not in out
    logs = [line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("The agent's log: ")]
    assert len(logs) == 1 and logs[0].startswith(str(cli_env.home / "runs")) and Path(logs[0]).is_file()


def test_status_shows_the_cause_of_a_failed_run(cli_env, capsys, monkeypatch, tmp_path):
    use_failing_claude(monkeypatch, tmp_path, CAUSES["usage_limit"])
    assert main(["run", JOB]) == 1
    capsys.readouterr()
    assert main(["status"]) == 0
    assert "usage limit" in capsys.readouterr().out
