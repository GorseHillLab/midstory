"""Ask actions: apply, discard, set job state, and the two that are not built yet."""

from datetime import timedelta

import pytest
from runner_env import NOW, Env

from midstory import asks, jobstate
from midstory.actions import handlers
from midstory.agents import RecordedAdapter
from midstory.errors import Refused
from midstory.runner import run_job

MN = "meeting-notes.daily"


def propose(env, state="ask", name=MN):
    env.set_state(name, state)
    return run_job(env.home, name, modules=env.modules, adapter=RecordedAdapter(env.recorded(name)), now=NOW, cache_dir=env.cache)


def apply_ask(env):
    return next(a for a in env.open_asks() if a["action"] and a["action"]["do"] == "apply_proposal")


def answer(env, ask, option, h=None, when=NOW):
    return asks.answer(env.home, ask["id"], option=option, nonce=ask["nonce"], via="test", handlers=h or handlers(env.home, env.modules), now=when)


def test_plan_stale_applies_nothing_and_raises_a_new_ask(tmp_path):
    env = Env(tmp_path)
    rec = propose(env)
    old = apply_ask(env)
    # The notes change after the person was shown the plan.
    pat = env.notes / "People/Pat Example.md"
    pat.write_text(pat.read_text() + "- edited by hand\n")
    before = env.snapshot()
    answer(env, old, "yes")
    assert env.snapshot() == before and not (env.notes / "Meetings/2026-12-01 Budget review.md").exists()
    assert not (env.home / "changes").exists() or not any((env.home / "changes").iterdir())
    new = apply_ask(env)
    assert new["id"] != old["id"] and new["action"]["plan_sha256"] != old["action"]["plan_sha256"]
    assert new["action"]["run_id"] == rec.run_id and new["dedupe_key"].startswith(f"apply:{rec.run_id}:")
    stored = env.record(rec.run_id)
    assert stored["plan_sha256"] == new["action"]["plan_sha256"] and stored["ask_id"] == new["id"] and stored["applied"] is False
    # Answering the new ask applies the new plan.
    answer(env, new, "yes")
    assert (env.notes / "Meetings/2026-12-01 Budget review.md").exists()
    assert "edited by hand" in pat.read_text() and "2026-12-01 budget review" in pat.read_text()
    assert env.record(rec.run_id)["applied"] is True


def test_a_note_changed_during_the_write_discards_the_run_instead_of_asking_again(tmp_path, monkeypatch):
    from midstory.storage.changes import ChangesMixin

    env = Env(tmp_path)
    rec = propose(env)
    ask = apply_ask(env)
    pat = env.notes / "People/Pat Example.md"
    real = ChangesMixin._write_target
    state = {"done": False}

    def edit_then_write(self, run_id, t, entry):
        if not state["done"]:
            state["done"] = True
            pat.write_text(pat.read_text() + "- edited mid-write\n")
        return real(self, run_id, t, entry)

    monkeypatch.setattr(ChangesMixin, "_write_target", edit_then_write)
    answer(env, ask, "yes")
    monkeypatch.undo()
    assert not (env.notes / "Meetings/2026-12-01 Budget review.md").exists()
    # No second apply question that could never succeed; the run is discarded and a plain card says what to do.
    assert not [a for a in env.open_asks() if a["action"] and a["action"]["do"] == "apply_proposal"]
    assert env.record(rec.run_id)["discarded"] is True
    cards = [a for a in env.open_asks() if not a["action"]]
    assert any("run" in c["body"].lower() and "again" in c["body"].lower() for c in cards)


def test_left_as_found_names_are_cleaned_and_capped_so_the_card_can_be_raised(tmp_path):
    import json

    from midstory import actions

    env = Env(tmp_path)
    folder = env.home / "changes" / "20261201-000000-aaaaaa"
    folder.mkdir(parents=True)
    names = [f"Daily/Title {i} {'long title ' * 8}.md" for i in range(12)] + ["index.md.md"]
    (folder / "journal.json").write_text(json.dumps({"left_as_found": names}))
    phrase = actions._left_as_found(env.home, "20261201-000000-aaaaaa")
    assert phrase.count(",") == 2 and "and 10 more" in phrase and len(phrase) < 250


def test_plan_that_can_no_longer_be_made_leaves_the_ask_open_with_a_reason(tmp_path):
    env = Env(tmp_path)
    propose(env)
    ask = apply_ask(env)
    (env.notes / "Meetings" / "2026-12-01 Budget review.md").write_text("someone made this first\n")
    with pytest.raises(Refused, match="can't be made any more"):
        answer(env, ask, "yes")
    still = apply_ask(env)
    assert still["id"] == ask["id"] and "can't be made" in still["last_error"]


def test_no_does_nothing(tmp_path):
    env = Env(tmp_path)
    propose(env)
    ask = apply_ask(env)
    before = env.snapshot()
    answer(env, ask, "no")
    assert env.snapshot() == before and env.open_asks() == [a for a in env.open_asks() if not a["action"]]


def test_discard_marks_the_record_and_blocks_a_later_apply(tmp_path):
    env = Env(tmp_path)
    rec = propose(env)
    ask = apply_ask(env)
    h = handlers(env.home, env.modules)
    h["discard_proposal"](asks.get(env.home, ask["id"]), asks.Action("yes", "discard_proposal", {"run_id": rec.run_id}))
    assert env.record(rec.run_id)["discarded"] is True
    with pytest.raises(Refused, match="discarded"):
        answer(env, ask, "yes")
    assert not (env.notes / "Meetings/2026-12-01 Budget review.md").exists()


def test_expiry_discards_the_proposal(tmp_path):
    env = Env(tmp_path)
    rec = propose(env)
    closed = asks.expire(env.home, handlers=handlers(env.home, env.modules), now=NOW + timedelta(days=8))
    assert closed and env.record(rec.run_id)["discarded"] is True
    assert not (env.notes / "Meetings/2026-12-01 Budget review.md").exists()


def test_a_second_apply_of_the_same_run_is_refused(tmp_path):
    env = Env(tmp_path)
    propose(env)
    ask = apply_ask(env)
    answer(env, ask, "yes")
    h = handlers(env.home, env.modules)
    with pytest.raises(Refused, match="already applied"):
        h["apply_proposal"](None, asks.Action("yes", "apply_proposal", {"run_id": ask["action"]["run_id"], "plan_sha256": ask["action"]["plan_sha256"]}))


def test_a_bad_run_id_is_refused_before_touching_any_path(tmp_path):
    env = Env(tmp_path)
    h = handlers(env.home, env.modules)
    for bad in ("../../etc", "", None, "20261202T121503Z-zzzzzzzz"):
        with pytest.raises(Refused):
            h["apply_proposal"](None, asks.Action("yes", "apply_proposal", {"run_id": bad, "plan_sha256": "0" * 64}))


def job_ask(env, job, state):
    return asks.raise_ask(
        env.home, module="meeting-notes", title="Move this job on?", body="It has run quietly so far.",
        options=[asks.Option("yes", "Yes", True), asks.Option("no", "No")],
        action=asks.Action("yes", "set_job_state", {"job": job, "state": state}), dedupe_key=f"j:{job}:{state}", now=NOW,
    )


def test_set_job_state_validates_and_writes(tmp_path):
    env = Env(tmp_path)
    ask = job_ask(env, MN, "live")
    asks.answer(env.home, ask.id, option="yes", nonce=ask.nonce, via="test", handlers=handlers(env.home, env.modules), now=NOW)
    assert jobstate.get_state(env.home, MN) == "live"
    assert jobstate.prompt_hash(env.home, MN) == env.modules["meeting-notes"].jobs[0].prompt_sha256
    for bad_job, bad_state in (("meeting-notes.nope", "live"), (MN, "sudo"), (None, "live")):
        with pytest.raises(Refused):
            handlers(env.home, env.modules)["set_job_state"](None, asks.Action("yes", "set_job_state", {"job": bad_job, "state": bad_state}))
    assert jobstate.get_state(env.home, MN) == "live"


@pytest.mark.parametrize("do", ["set_setting", "approve_module_change"])
def test_a_malformed_action_leaves_the_ask_open_with_a_plain_reason(tmp_path, do):
    env = Env(tmp_path)
    ask = asks.raise_ask(
        env.home, module="meeting-notes", title="Allow this?", body="b",
        options=[asks.Option("yes", "Allow it"), asks.Option("no", "Keep it blocked", True)],
        action=asks.Action("yes", do, {"setting": "privacy"}), dedupe_key="s1", now=NOW,
    )
    with pytest.raises(Refused):
        asks.answer(env.home, ask.id, option="yes", nonce=ask.nonce, via="test", handlers=handlers(env.home, env.modules), now=NOW)
    (still,) = env.open_asks()
    assert still["id"] == ask.id and still["last_error"]


def test_move_to_live_is_refused_if_the_prompt_changed_after_the_ask(tmp_path):
    env = Env(tmp_path)
    job = env.modules["meeting-notes"].jobs[0]
    ask = asks.raise_ask(
        env.home, module="meeting-notes", title="Move this job on?", body="It has run quietly so far.",
        options=[asks.Option("yes", "Yes", True), asks.Option("no", "No")],
        action=asks.Action("yes", "set_job_state", {"job": MN, "state": "live", "prompt_sha256": job.prompt_sha256}),
        dedupe_key="j:hash", now=NOW,
    )
    # The prompt changes after the question was raised (a prompt change alone is not a widening).
    changed = job.__class__(**{**job.__dict__, "prompt_sha256": "0" * 64})
    mods = {"meeting-notes": env.modules["meeting-notes"].__class__(**{**env.modules["meeting-notes"].__dict__, "jobs": (changed,)})}
    with pytest.raises(Refused, match="prompt changed"):
        asks.answer(env.home, ask.id, option="yes", nonce=ask.nonce, via="test", handlers=handlers(env.home, mods), now=NOW)
    assert jobstate.get_state(env.home, MN) != "live"
    # With the prompt unchanged the same ask works.
    asks.answer(env.home, ask.id, option="yes", nonce=ask.nonce, via="test", handlers=handlers(env.home, env.modules), now=NOW)
    assert jobstate.get_state(env.home, MN) == "live"


def test_a_failed_write_that_leaves_a_note_as_the_person_edited_it_names_the_note_on_the_card(tmp_path, monkeypatch):
    from midstory.errors import PlanStale
    from midstory.storage.changes import ChangesMixin

    env = Env(tmp_path)
    rec = propose(env)
    ask = apply_ask(env)
    real = ChangesMixin._write_target
    state = {"n": 0}

    def write_edit_fail(self, run_id, t, entry):
        real(self, run_id, t, entry)
        state["n"] += 1
        if state["n"] == 1:
            target = env.notes / t.path
            target.write_text(target.read_text() + "typed by the person\n")  # saved on top of what the agent wrote
            raise PlanStale("changed while it was being written; nothing was changed.")

    monkeypatch.setattr(ChangesMixin, "_write_target", write_edit_fail)
    answer(env, ask, "yes")
    monkeypatch.undo()
    cards = [a for a in env.open_asks() if not a["action"] and a["dedupe_key"].startswith("stale-write:")]
    assert len(cards) == 1
    text = (cards[0]["title"] + " " + cards[0]["body"]).lower()
    assert "nothing was changed" not in text and "nothing was filed" not in text
    assert "undo" in text
    assert ("pat example" in text) or ("budget review" in text)
    assert env.record(rec.run_id)["discarded"] is True


def test_a_lookout_answer_is_checked_against_the_module_as_it_is_when_approved(tmp_path, monkeypatch):
    """The Lookout builds its handlers for each answer; narrowing the module after the ask was raised stops the write."""
    import shutil

    from midstory.cli import background, common
    from midstory.cli.common import Home
    from runner_env import ROOT

    env = Env(tmp_path)
    mod_dir = env.home / "modules" / "meeting-notes"
    shutil.copytree(ROOT / "modules" / "meeting-notes", mod_dir)
    monkeypatch.setattr(common, "module_folders", lambda home: [mod_dir])
    home = common.open_home(env.home)
    ctx = background._lookout_context(home)  # the Lookout starts here, with the module as it is now
    env.modules = home.modules
    env.set_state(MN, "ask")
    run_job(env.home, MN, modules=home.modules, adapter=RecordedAdapter(env.recorded(MN)), now=NOW, cache_dir=env.cache)
    ask = apply_ask(env)
    toml = mod_dir / "module.toml"
    toml.write_text(toml.read_text().replace('"People" = ["append"]\n', ""))  # the person narrows the module
    before = env.snapshot()
    with pytest.raises(Refused):
        answer(env, ask, "yes", h=ctx.handlers())
    assert env.snapshot() == before
