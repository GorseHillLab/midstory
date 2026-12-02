"""The Writer front door. Invented data only, temporary folders only."""

from datetime import timedelta

import pytest
from apply_env import NOON, POLICY, make_env, op, proposal, put, snapshot

from midstory.errors import PlanStale, Refused
from midstory.writer import Writer

RUN = "20261202T121503Z-3f9a0c1e"


def writer(tmp_path, **kw):
    notes, home, _st = make_env(tmp_path, **kw)
    return notes, home, Writer(home, lock_timeout=0.3, clock=lambda: NOON)


def test_happy_path_apply_approved_then_undo(tmp_path):
    notes, home, w = writer(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    before = snapshot(notes)
    p = proposal(op("append", "Daily/a.md", "one"), op("create", "Meetings/A.md", "a\n"))
    plan = w.check(p, POLICY)
    assert plan.ok
    change = w.apply_approved(p, POLICY, plan.plan_sha256)
    assert (notes / "Daily/a.md").read_text() == "alpha\none\n" and (notes / "Meetings/A.md").exists()
    assert [c.run_id for c in w.history()] == [RUN]
    w.storage._clock = lambda: NOON + timedelta(minutes=5)
    undo = w.undo(change.run_id)
    assert snapshot(notes) == before
    assert [c.run_id for c in w.history(5)] == [undo.run_id, RUN]
    assert w.recover() == [] and w.prune() == 0


def test_stale_hash_refuses_and_changes_nothing(tmp_path):
    notes, home, w = writer(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    p = proposal(op("append", "Daily/a.md", "one"))
    approved = w.check(p, POLICY).plan_sha256
    put(notes, "Daily/a.md", "alpha edited\n")
    before = snapshot(notes)
    with pytest.raises(PlanStale):
        w.apply_approved(p, POLICY, approved)
    assert snapshot(notes) == before and not (home / "changes").exists()


def test_policy_changed_since_approval_is_stale(tmp_path):
    from midstory.policy import WritePolicy

    notes, home, w = writer(tmp_path)
    p = proposal(op("create", "Meetings/A.md", "a\n"))
    approved = w.check(p, POLICY).plan_sha256
    narrower = WritePolicy.from_writes("meeting-notes", {"Daily": ["create"]})
    with pytest.raises(PlanStale):
        w.apply_approved(p, narrower, approved)
    assert not (notes / "Meetings").exists()


def test_run_ids_from_outside_are_validated(tmp_path):
    notes, home, w = writer(tmp_path)
    for bad in ("../x", "..", "a/b", ""):
        with pytest.raises(Refused):
            w.undo(bad)
    p = proposal(op("create", "Meetings/A.md", "a\n"), run_id="../x")
    with pytest.raises(Refused):
        w.apply_approved(p, POLICY, w.check(p, POLICY).plan_sha256)


def test_writer_needs_a_config(tmp_path):
    home = tmp_path / "h"
    home.mkdir()
    from midstory.errors import ConfigError

    with pytest.raises(ConfigError):
        Writer(home)
