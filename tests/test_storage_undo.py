"""FileStorage.undo, history and prune. Invented data only, temporary folders only."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from apply_env import NOON, POLICY, make_env, op, proposal, put, snapshot

from midstory.errors import Refused
from midstory.ids import is_run_id

RUN = "20261202T121503Z-3f9a0c1e"


def big_change(st, notes, run_id=RUN):
    put(notes, "Daily/a.md", b"\xef\xbb\xbfalpha\r\n")
    put(notes, "Daily/b.md", "beta\n")
    before = snapshot(notes)
    p = proposal(
        op("append", "Daily/a.md", "one"),
        op("append", "Daily/b.md", "two"),
        op("create", "Meetings/2026/Budget.md", "# Budget\n"),
        run_id=run_id,
    )
    return before, st.apply(st.check(p, POLICY))


def test_undo_restores_prior_bytes_moves_created_to_trash_and_removes_empty_folders(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    undo = st.undo(change.run_id)
    assert snapshot(notes) == before
    assert undo.kind == "undo" and undo.undoes == RUN and undo.run_id != RUN and is_run_id(undo.run_id)
    assert (home / "trash" / undo.run_id / "Meetings/2026/Budget.md").read_text() == "# Budget\n"
    assert not (notes / "Meetings").exists()


def test_undo_keeps_folder_that_is_not_empty(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    put(notes, "Meetings/2026/Other.md", "mine\n")
    st.undo(change.run_id)
    assert (notes / "Meetings/2026/Other.md").exists() and not (notes / "Meetings/2026/Budget.md").exists()


def test_undo_refuses_an_edited_file_and_changes_nothing(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    put(notes, "Daily/b.md", "beta\ntwo\nmy own edit\n")
    after = snapshot(notes)
    with pytest.raises(Refused, match="Daily/b.md"):
        st.undo(RUN)
    assert snapshot(notes) == after


def test_force_undo_saves_the_edit_and_undo_of_it_brings_it_back(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    edited = b"beta\ntwo\nmy own edit\n"
    put(notes, "Daily/b.md", edited)
    with_edit = snapshot(notes)
    undo = st.undo(RUN, force=True)
    assert (notes / "Daily/b.md").read_bytes() == b"beta\n"
    redo = st.undo(undo.run_id)
    assert snapshot(notes) == with_edit
    assert (notes / "Daily/b.md").read_bytes() == edited
    assert redo.undoes == undo.run_id


def test_undo_of_undo_is_the_original_change_again(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    applied = snapshot(notes)
    undo = st.undo(RUN)
    redo = st.undo(undo.run_id)
    assert snapshot(notes) == applied  # folders and trashed file are back too
    assert not any(n.startswith(".midstory-tmp") for n in snapshot(notes))
    # and the redo can be undone as well, and the first undo can then be undone again
    st.undo(redo.run_id)
    assert snapshot(notes) == before


def test_already_undone_run_refuses_but_undone_undo_does_not(tmp_path):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    undo = st.undo(RUN)
    with pytest.raises(Refused, match="already undone"):
        st.undo(RUN)
    st.undo(undo.run_id)  # the undo is undone; the original is applied again
    st.undo(RUN)  # so it can be undone again


def test_unknown_and_invalid_run_ids(tmp_path):
    notes, home, st = make_env(tmp_path)
    with pytest.raises(Refused, match="no change record"):
        st.undo("20261202T121503Z-00000000")
    for bad in ("../x", "", "20261202T121503Z-3f9a0c1e/../..", "nonsense"):
        with pytest.raises(Refused):
            st.undo(bad)


def test_pruned_run_refuses(tmp_path):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    later = NOON + timedelta(days=31)
    assert st.prune(later) == 1
    with pytest.raises(Refused, match="too old to undo; prior copies are kept 30 days"):
        st.undo(RUN)


def test_undo_needs_the_claim(tmp_path):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    (notes / ".midstory-writer").unlink()
    with pytest.raises(Refused, match="midstory init"):
        st.undo(RUN)


def test_undo_works_under_stop_and_in_quiet_hours(tmp_path):
    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    (home / "STOP").write_text("x")
    st.undo(RUN)
    assert snapshot(notes) == before
    # quiet hours: a second environment whose clock sits inside the window at undo time
    sub = tmp_path / "q"
    sub.mkdir()
    n2, h2, s2 = make_env(sub, config_extra='[writer]\nquiet_hours = "11:00-13:00"\n', clock=NOON)
    put(n2, "Daily/a.md", "x\n")
    # apply is refused inside quiet hours, so apply through an outside clock, then undo inside
    s2._clock = lambda: datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)
    c = s2.apply(s2.check(proposal(op("append", "Daily/a.md", "y")), POLICY))
    s2._clock = lambda: NOON
    s2.undo(c.run_id)
    assert (n2 / "Daily/a.md").read_text() == "x\n"


def test_failed_undo_rolls_back_everything(tmp_path, monkeypatch):
    from midstory.storage.files import FileStorage

    notes, home, st = make_env(tmp_path)
    before, change = big_change(st, notes)
    applied = snapshot(notes)
    real = FileStorage._write_target
    n = []

    def flaky(self, run_id, t, entry):
        n.append(1)
        if len(n) == 2:
            raise OSError("disk full")
        real(self, run_id, t, entry)

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    with pytest.raises(OSError):
        st.undo(RUN)
    assert snapshot(notes) == applied
    monkeypatch.undo()
    st.undo(RUN)  # the failed undo left no record, so the run is still undoable
    assert snapshot(notes) == before


def test_trash_and_prior_survive_until_pruned(tmp_path):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    undo = st.undo(RUN)
    assert (home / "changes" / RUN / "prior" / "0").exists()
    assert st.prune(NOON + timedelta(days=5)) == 0
    assert (home / "trash" / undo.run_id).exists()


# ---------------------------------------------------------------- history and prune


def test_history_newest_first_then_run_id(tmp_path):
    notes, home, st = make_env(tmp_path)
    times = [
        ("20261202T090000Z-aaaaaaaa", datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)),
        ("20261202T090000Z-bbbbbbbb", datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)),
        ("20261202T080000Z-cccccccc", datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)),
        ("20261202T100000Z-dddddddd", datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)),
    ]
    for i, (rid, at) in enumerate(times):
        st._clock = lambda at=at: at
        st.apply(st.check(proposal(op("create", f"Meetings/n{i}.md", "x\n"), run_id=rid), POLICY))
    ids = [c.run_id for c in st.history(10)]
    assert ids == ["20261202T100000Z-dddddddd", "20261202T090000Z-bbbbbbbb", "20261202T090000Z-aaaaaaaa", "20261202T080000Z-cccccccc"]
    assert len(st.history(2)) == 2 and st.history(0) == []
    c = st.history(1)[0]
    assert c.kind == "apply" and c.module == "meeting-notes" and c.at.utcoffset() is not None and not c.pruned


def test_history_includes_undos_and_skips_rolled_back(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    st._clock = lambda: NOON + timedelta(minutes=5)
    undo = st.undo(RUN)
    assert [c.run_id for c in st.history(5)] == [undo.run_id, RUN]
    folder = home / "changes" / "20261202T130000Z-11111111"
    folder.mkdir()
    (folder / "journal.json").write_text(json.dumps({"schema": "midstory.journal/1", "state": "rolled_back", "run_id": folder.name, "files": []}))
    assert len(st.history(5)) == 2


def test_history_refuses_unknown_record_version(tmp_path):
    notes, home, st = make_env(tmp_path)
    big_change(st, notes)
    rec = home / "changes" / RUN / "record.json"
    rec.write_text(rec.read_text().replace("midstory.change/1", "midstory.change/9"))
    with pytest.raises(Refused):
        st.history(5)


def test_prune_with_fixed_clock(tmp_path):
    notes, home, st = make_env(tmp_path, config_extra="[writer]\nkeep_days = 10\n")
    big_change(st, notes)
    st._clock = lambda: NOON + timedelta(days=9)
    undo = st.undo(RUN)  # the undo is 9 days newer
    assert st.prune(NOON + timedelta(days=9)) == 0
    # at day 11 the original is past 10 days; the undo (day 9) is not
    assert st.prune(NOON + timedelta(days=11)) == 1
    rec = json.loads((home / "changes" / RUN / "record.json").read_text())
    assert rec["pruned"] is True and not (home / "changes" / RUN / "prior").exists()
    assert (home / "changes" / undo.run_id / "prior").exists()
    assert st.history(5)[1].pruned is True
    assert st.prune(NOON + timedelta(days=11)) == 0  # nothing left to prune
    # at day 20 the undo (made on day 9) is past 10 days too, and its trash goes with its prior copies
    assert st.prune(NOON + timedelta(days=20)) == 1
    assert not (home / "trash" / undo.run_id).exists()
    assert (home / "changes" / undo.run_id / "record.json").exists()
