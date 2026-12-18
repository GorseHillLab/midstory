"""The gates: STOP, a switched-off module, an unknown job, the privacy check, and a module update that changes a prompt."""

import json
from dataclasses import replace

from runner_env import NOW, Env

from midstory import jobstate
from midstory.agents import AgentResult, RecordedAdapter
from midstory.runner import run_job

MN = "meeting-notes.daily"


class Counting:
    name = "counting"

    def __init__(self):
        self.calls = 0

    def run(self, *a):
        self.calls += 1
        return AgentResult(None, 0.0, [], "", "failed")


def go(env, full_id=MN, adapter=None, **kw):
    return run_job(env.home, full_id, modules=env.modules, adapter=adapter or RecordedAdapter(env.recorded(MN)), now=NOW, cache_dir=env.cache, **kw)


def test_stop_file_starts_nothing(tmp_path):
    env = Env(tmp_path)
    (env.home / "STOP").write_text("")
    ad = Counting()
    rec = go(env, adapter=ad)
    assert rec.status == "stopped" and ad.calls == 0
    assert not (env.home / "runs").exists() and not env.cache.exists()


def test_switched_off_module_starts_nothing(tmp_path):
    env = Env(tmp_path, extra="[modules.meeting-notes]\nenabled = false\n")
    ad = Counting()
    rec = go(env, adapter=ad)
    assert rec.status == "stopped" and "switched off" in rec.reason and ad.calls == 0
    assert not (env.home / "runs").exists()


def test_unknown_job_is_a_plain_failure(tmp_path):
    env = Env(tmp_path)
    rec = go(env, "meeting-notes.nope")
    assert rec.status == "failed" and "no job called" in rec.reason


def test_privacy_block_raises_exactly_one_ask_across_two_runs(tmp_path):
    env = Env(tmp_path, privacy="[privacy]\ncalendar = ['claude']\nnotes = ['claude']\nown_answers = ['claude']\n")  # transcripts missing
    ad = Counting()
    first, second = go(env, adapter=ad), go(env, adapter=ad)
    assert first.status == second.status == "blocked_privacy" and ad.calls == 0
    assert "meeting transcripts" in first.reason
    assert not env.cache.exists() or not any(env.cache.iterdir())
    (ask,) = env.open_asks()
    assert first.ask_id == second.ask_id == ask["id"]
    assert ask["dedupe_key"].startswith(f"privacy:{MN}:")
    assert [(o["label"], o.get("recommended", False)) for o in ask["options"]] == [("Allow it", False), ("Keep it blocked", True)]
    assert ask["action"]["do"] == "set_setting" and ask["action"]["on"] == "allow"
    assert "transcripts" in ask["action"]["kinds"] and ask["action"]["destination"] == "claude"
    assert ask["action"]["file"] == {"transcripts": None}  # what config.toml listed when the question was raised
    rec =json.loads((env.home / "runs" / first.run_id / "record.json").read_text())
    assert rec["status"] == "blocked_privacy"


def test_privacy_block_in_a_dry_run_asks_nothing(tmp_path):
    env = Env(tmp_path, privacy="")
    rec = go(env, adapter=Counting(), dry_run=True)
    assert rec.status == "blocked_privacy" and env.open_asks() == [] and not (env.home / "runs").exists()


def changed_prompt_modules(env):
    mod = env.modules["meeting-notes"]
    job = replace(mod.jobs[0], prompt_sha256="0" * 64)
    return {**env.modules, "meeting-notes": replace(mod, jobs=(job,))}


def test_changed_prompt_moves_live_to_ask(tmp_path):
    env = Env(tmp_path)
    env.set_state(MN, "live")
    env.modules = changed_prompt_modules(env)
    before = env.snapshot()
    rec = go(env)
    assert rec.state == "ask" and not rec.applied and rec.ask_id and env.snapshot() == before
    assert jobstate.get_state(env.home, MN) == "ask"
    # The stored hash stays the old one, so it is not "confirmed" again by running.
    assert jobstate.prompt_hash(env.home, MN) != "0" * 64


def test_live_with_no_confirmed_prompt_is_moved_to_ask(tmp_path):
    env = Env(tmp_path)
    env.set_state(MN, "live", confirmed=False)
    assert go(env).state == "ask"


def test_a_home_override_does_not_move_live_to_ask(tmp_path):
    env = Env(tmp_path)
    env.set_state(MN, "live")
    env.modules = changed_prompt_modules(env)
    (env.home / "prompts" / "meeting-notes").mkdir(parents=True)
    (env.home / "prompts" / "meeting-notes" / "daily.md").write_text("Mine.\n")
    rec = go(env)
    assert rec.state == "live" and rec.applied


def test_dry_run_does_not_move_the_state(tmp_path):
    env = Env(tmp_path)
    env.set_state(MN, "live")
    env.modules = changed_prompt_modules(env)
    assert go(env, dry_run=True).state == "ask"
    assert jobstate.get_state(env.home, MN) == "live"


def test_unapproved_module_does_not_run_and_raises_one_approval_ask(tmp_path):
    env = Env(tmp_path)
    (env.home / "state" / "modules.json").unlink()  # as if the person had never allowed the modules
    ad = Counting()
    first, second = go(env, adapter=ad), go(env, adapter=ad)
    assert first.status == second.status == "stopped" and ad.calls == 0
    (ask,) = env.open_asks()
    assert ask["action"]["do"] == "approve_module_change" and ask["action"]["module"] == "meeting-notes"


def test_answering_the_privacy_ask_lets_the_job_run(tmp_path):
    from midstory import actions, asks

    env = Env(tmp_path, privacy="[privacy]\ncalendar = ['claude']\nnotes = ['claude']\nown_answers = ['claude']\n")
    assert go(env).status == "blocked_privacy"
    (ask,) = asks.list_open(env.home, NOW)    # on the tests' own clock: the ask was raised on it, and the wall clock finds it expired after a week
    asks.answer(env.home, ask.id, option="allow", nonce=ask.nonce, via="test", handlers=actions.handlers(env.home, env.modules), now=NOW)
    assert go(env).status == "ok"


def test_answering_the_approval_ask_lets_the_module_run(tmp_path):
    from midstory import actions, asks

    env = Env(tmp_path)
    (env.home / "state" / "modules.json").unlink()
    assert go(env).status == "stopped"
    (ask,) = asks.list_open(env.home, NOW)    # on the tests' own clock: the ask was raised on it, and the wall clock finds it expired after a week
    asks.answer(env.home, ask.id, option="allow", nonce=ask.nonce, via="test", handlers=actions.handlers(env.home, env.modules), now=NOW)
    assert go(env).status == "ok"
