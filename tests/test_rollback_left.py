"""A rollback that keeps a person's edit still leaves a change record that `undo --force` can reverse."""

import base64
import json

import pytest
from apply_env import POLICY, make_env, op, proposal, put, sha

from midstory.errors import PlanStale, Refused
from midstory.storage.files import FileStorage

RUN = "20261202T121503Z-3f9a0c1e"


def test_edit_on_top_of_a_written_file_then_a_stale_file_leaves_an_undoable_record(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    put(notes, "Daily/b.md", "beta\n")
    real = FileStorage._write_target
    n = []

    def flaky(self, run_id, t, entry):
        n.append(1)
        if len(n) == 2:
            p = notes / "Daily/a.md"
            p.write_text(p.read_text() + "person typed this\n")
            put(notes, "Daily/b.md", "beta, edited\n")  # b goes stale
        real(self, run_id, t, entry)

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    plan = st.check(proposal(op("append", "Daily/a.md", "AGENT LINE"), op("append", "Daily/b.md", "two")), POLICY)
    with pytest.raises(PlanStale):
        st.apply(plan)
    assert "person typed this" in (notes / "Daily/a.md").read_text()  # the person's version stays
    assert (notes / "Daily/b.md").read_text() == "beta, edited\n"
    journal = json.loads((home / "changes" / plan.run_id / "journal.json").read_text())
    assert journal["left_as_found"] == ["Daily/a.md"]
    assert (home / "changes" / plan.run_id / "record.json").exists()
    with pytest.raises(Refused, match="force"):
        st.undo(plan.run_id)
    st.undo(plan.run_id, force=True)
    assert (notes / "Daily/a.md").read_text() == "alpha\n"
    assert (notes / "Daily/b.md").read_text() == "beta, edited\n"


def test_recovery_after_a_crash_names_and_records_both_edited_files(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\nAGENT APPEND\n")
    put(notes, "Meetings/New.md", "AGENT CREATED NOTE\n")
    folder = home / "changes" / RUN
    folder.mkdir(parents=True)
    files = [
        {"path": "Daily/a.md", "prior": base64.b64encode(b"alpha\n").decode(), "after": sha("alpha\nAGENT APPEND\n"),
         "tmp": ".midstory-tmp-00000000", "trash": False, "mode": None},
        {"path": "Meetings/New.md", "prior": "absent", "after": sha("AGENT CREATED NOTE\n"),
         "tmp": ".midstory-tmp-00000001", "trash": False, "mode": None},
    ]
    (folder / "journal.json").write_text(json.dumps({
        "schema": "midstory.journal/1", "run_id": RUN, "state": "applying", "created_dirs": ["Meetings"], "files": files,
    }))
    put(notes, "Daily/a.md", "alpha\nAGENT APPEND\nmy own line\n")
    put(notes, "Meetings/New.md", "AGENT CREATED NOTE\nmy own line\n")
    assert st.recover() == [RUN]
    journal = json.loads((folder / "journal.json").read_text())
    assert sorted(journal["left_as_found"]) == ["Daily/a.md", "Meetings/New.md"]
    assert (folder / "record.json").exists()
    with pytest.raises(Refused):
        st.undo(RUN)
    st.undo(RUN, force=True)
    assert (notes / "Daily/a.md").read_text() == "alpha\n"
    assert not (notes / "Meetings/New.md").exists()
    assert any((home / "trash").rglob("New.md*"))  # the person's lines were saved, not lost


def test_a_failed_undo_never_marks_the_run_it_was_undoing_as_undone(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    put(notes, "Daily/b.md", "beta\n")
    change = st.apply(st.check(proposal(op("append", "Daily/a.md", "one"), op("append", "Daily/b.md", "two")), POLICY))
    real = FileStorage._write_target
    n = []

    def flaky(self, run_id, t, entry):
        n.append(1)
        real(self, run_id, t, entry)
        if len(n) == 2:
            p = notes / "Daily/a.md"
            p.write_text(p.read_text() + "typed meanwhile\n")
            raise OSError("late failure")

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    with pytest.raises(OSError):
        st.undo(change.run_id, force=True)
    monkeypatch.undo()
    assert [c.kind for c in st.history(10) if c.undoes == change.run_id] == []
