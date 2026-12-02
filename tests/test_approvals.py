"""Module approval: snapshots, fingerprints, review (ask only on widening), approve_module_change."""

import json
import re

import pytest

from midstory import approvals, asks, manifest
from midstory.errors import Refused
from tests.test_manifest import KERNEL, make_module


def load(root, **kw):
    return manifest.load_module(make_module(root, **kw), KERNEL)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def mods(*ms):
    return {m.id: m for m in ms}


def open_asks(home):
    return asks.list_open(home)


def test_snapshot_round_trip_and_fingerprint(tmp_path):
    m = load(tmp_path / "a")
    snap = manifest.snapshot(m)
    assert json.loads(json.dumps(snap)) == snap
    back = manifest.from_snapshot(snap)
    assert manifest.snapshot(back) == snap
    assert manifest.fingerprint(back) == manifest.fingerprint(m)
    assert manifest.widening(back, m) == []
    assert manifest.fingerprint(load(tmp_path / "b")) == manifest.fingerprint(m)


def test_fingerprint_changes(tmp_path):
    base = manifest.fingerprint(load(tmp_path / "a"))
    assert manifest.fingerprint(load(tmp_path / "b", writes={"Meetings": ["create"], "Daily": ["create", "append"], "Extra": ["create"]})) != base
    assert manifest.fingerprint(load(tmp_path / "c", jobs=[{"inputs": ["transcripts", "calendar"]}])) != base
    assert manifest.fingerprint(load(tmp_path / "d", prompt_text="Other.")) != base


def test_new_module_raises_one_ask(home, tmp_path):
    m = load(tmp_path / "a")
    assert approvals.review(home, mods(m), first_party_root=tmp_path / "pkg") == [m.id]
    [ask] = open_asks(home)
    assert ask.title == "Allow Meeting notes to start?"
    for sentence in manifest.widening(None, m):
        assert sentence in ask.body
    assert {o.id: o.recommended for o in ask.options} == {"allow": False, "not-now": True}
    assert ask.action.do == "approve_module_change"
    assert ask.action.params == {"module": "meeting-notes", "fingerprint": manifest.fingerprint(m)}
    assert ask.action.on == "allow"


def test_first_party_recommends_allow(home, tmp_path):
    pkg = tmp_path / "pkg"
    m = load(pkg)
    approvals.review(home, mods(m), first_party_root=pkg)
    [ask] = open_asks(home)
    assert {o.id: o.recommended for o in ask.options} == {"allow": True, "not-now": False}


def test_review_twice_no_second_ask(home, tmp_path):
    m = load(tmp_path / "a")
    approvals.review(home, mods(m))
    assert approvals.review(home, mods(m)) == [m.id]
    assert len(open_asks(home)) == 1


def test_approve_then_approved(home, tmp_path):
    m = load(tmp_path / "a")
    assert not approvals.is_approved(home, m)
    approvals.review(home, mods(m))
    assert not approvals.is_approved(home, m)
    approvals.approve_module_change(home, mods(m), {"module": m.id, "fingerprint": manifest.fingerprint(m)})
    assert approvals.is_approved(home, m)
    assert approvals.review(home, mods(m)) == []


def test_stale_fingerprint_refuses(home, tmp_path):
    m = load(tmp_path / "a")
    with pytest.raises(Refused, match="changed again"):
        approvals.approve_module_change(home, mods(m), {"module": m.id, "fingerprint": "0" * 64})
    assert not approvals.is_approved(home, m)
    with pytest.raises(Refused):
        approvals.approve_module_change(home, mods(m), {"module": "nope", "fingerprint": "0" * 64})
    with pytest.raises(Refused):
        approvals.approve_module_change(home, mods(m), {"module": m.id})


def approve(home, m):
    approvals.approve_module_change(home, mods(m), {"module": m.id, "fingerprint": manifest.fingerprint(m)})


def test_narrowing_is_stored_silently(home, tmp_path):
    old = load(tmp_path / "a")
    approvals.review(home, mods(old))
    approve(home, old)
    asks_before = len(open_asks(home))
    new = load(tmp_path / "b", prompt_text="A new prompt.", jobs=[{"max_usd": 0.5, "max_minutes": 10}])
    assert approvals.review(home, mods(new)) == []
    assert len(open_asks(home)) == asks_before
    assert approvals.is_approved(home, new) and not approvals.is_approved(home, old)


def test_widening_update_raises_new_ask(home, tmp_path):
    old = load(tmp_path / "a")
    approvals.review(home, mods(old))
    approve(home, old)
    new = load(tmp_path / "b", jobs=[{"inputs": ["transcripts", "calendar"]}])
    assert approvals.review(home, mods(new)) == [new.id]
    [ask] = [a for a in open_asks(home) if a.action.params["fingerprint"] == manifest.fingerprint(new)]
    assert ask.title == "Allow the update to Meeting notes?"
    assert "calendar" in ask.body
    assert not approvals.is_approved(home, new)


def test_dropping_a_narrower_subfolder_leaves_the_update_waiting(home, tmp_path):
    wide = {"Projects": ["create", "append", "replace"], "Projects/Private": ["append"]}
    old = load(tmp_path / "a", writes=wide)
    approvals.review(home, mods(old))
    approve(home, old)
    new = load(tmp_path / "b", writes={"Projects": ["create", "append", "replace"]})
    assert approvals.review(home, mods(new)) == [new.id]
    assert not approvals.is_approved(home, new)


def test_long_body_is_cut_at_a_sentence(home, tmp_path):
    writes = {f"Folder{i}": ["create", "append", "replace"] for i in range(30)}
    m = load(tmp_path / "a", writes=writes)
    approvals.review(home, mods(m))
    [ask] = open_asks(home)
    assert len(ask.body) <= asks.BODY_MAX
    assert ask.body.endswith(" And more.")
    assert ask.body[: -len(" And more.")].endswith(".")


def test_ask_text_has_no_slash_or_run_id(home, tmp_path):
    m = load(tmp_path / "a", writes={"Work/Meetings": ["create"]}, jobs=[{"inputs": ["notes:Work/Daily", "transcripts"]}])
    approvals.review(home, mods(m))
    [ask] = open_asks(home)
    text = " ".join([ask.title, ask.body] + [o.label for o in ask.options])
    assert "/" not in text and ">" not in text
    assert not re.search(r"\d{8}T\d{6}Z", text)
    assert "Work - Meetings" in text


def test_damaged_state_file(home, tmp_path):
    (home / "state").mkdir()
    (home / "state" / "modules.json").write_text("nope")
    with pytest.raises(Exception, match="modules.json"):
        approvals.is_approved(home, load(tmp_path / "a"))


def test_not_now_is_not_asked_again_until_the_module_changes(home, tmp_path):
    m = load(tmp_path / "a")
    approvals.review(home, mods(m), first_party_root=tmp_path / "pkg")
    [ask] = open_asks(home)
    asks.answer(home, ask.id, option="not-now", nonce=ask.nonce, via="test", handlers={})
    assert approvals.review(home, mods(m), first_party_root=tmp_path / "pkg") == [m.id]
    assert open_asks(home) == []
    assert not approvals.is_approved(home, m)
    wider = load(tmp_path / "b", writes={"Meetings": ["create"], "Daily": ["create", "append"], "People": ["append"],
                                          "Projects": ["append"]})
    approvals.review(home, mods(wider), first_party_root=tmp_path / "pkg")
    assert len(open_asks(home)) == 1


def test_a_newer_question_replaces_an_unanswered_older_one(home, tmp_path):
    from midstory.actions import handlers

    first = load(tmp_path / "a")
    approvals.review(home, mods(first))
    [old_ask] = open_asks(home)
    changed = load(tmp_path / "b", jobs=[{"inputs": ["transcripts", "calendar"]}])  # changed again before anyone answered
    approvals.review(home, mods(changed))
    [new_ask] = open_asks(home)  # only the newer question is left to answer
    assert new_ask.id != old_ask.id and new_ask.action.params["fingerprint"] == manifest.fingerprint(changed)
    closed = asks.get(home, old_ask.id)
    assert closed.answer.dismissed and closed.answer.via == "kernel" and closed.answer.option is None
    asks.answer(home, new_ask.id, option="allow", nonce=new_ask.nonce, via="test", handlers=handlers(home, mods(changed)))
    assert approvals.is_approved(home, changed)
    other = load(tmp_path / "c", mid="morning-brief")
    approvals.review(home, mods(other))  # a question about another module is never touched by a newer one for this module
    approvals.review(home, mods(load(tmp_path / "d", jobs=[{"inputs": ["transcripts", "notes:People"]}])))
    assert [a.action.params["module"] for a in open_asks(home)].count(other.id) == 1
