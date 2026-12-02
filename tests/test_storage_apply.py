"""FileStorage.apply, crash recovery, stops, claim and lock. Invented data only, temporary folders only."""

import fcntl
import json
import os
from datetime import datetime, timezone

import pytest
from apply_env import NOON, POLICY, make_env, op, proposal, put, sha, snapshot

from midstory.errors import PlanStale, Refused
from midstory.storage.files import FileStorage

RUN = "20261202T121503Z-3f9a0c1e"


def tmp_files(notes):
    return [p for p in notes.rglob(".midstory-tmp-*")]


def test_every_op_kind_writes_exactly_what_check_showed(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/2026-12-02.md", "# Day\n\n## Meetings\n- old\n\n## Other\nx\n")
    put(notes, "People/Pat Example.md", "# Pat\n")
    put(notes, "Daily/log.md", "line one")
    p = proposal(
        op("create", "Meetings/Budget review.md", "# Budget review\n"),
        op("append", "Daily/2026-12-02.md", "- [[Budget review]]", under="## Meetings"),
        op("append", "Daily/log.md", "line two"),
        op("append", "Daily/2026-12-03.md", "- first", under="## Meetings", create_if_missing=True),
        op("replace", "People/Pat Example.md", "# Pat Example\nnew\n"),
        bases={"People/Pat Example.md": sha("# Pat\n")},
    )
    plan = st.check(p, POLICY)
    assert plan.ok, plan.refusals
    change = st.apply(plan)
    for disk, (_base, data) in plan._files.items():
        assert (notes / disk).read_bytes() == data
    assert (notes / "Daily/2026-12-02.md").read_text().count("- [[Budget review]]") == 1
    assert (notes / "Daily/log.md").read_text() == "line one\nline two\n"
    assert change.kind == "apply" and change.undoes is None and change.run_id == RUN
    assert {f.path for f in change.files} == set(plan._files)
    assert not tmp_files(notes)


def test_bom_and_crlf_kept(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", b"\xef\xbb\xbf# A\r\nline\r\n")
    plan = st.check(proposal(op("append", "Daily/a.md", "more\nlines")), POLICY)
    st.apply(plan)
    assert (notes / "Daily/a.md").read_bytes() == b"\xef\xbb\xbf# A\r\nline\r\nmore\r\nlines\r\n"


def test_parent_folders_created_and_modes_kept(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/m.md", "x\n")
    os.chmod(notes / "Daily/m.md", 0o600)
    st.apply(st.check(proposal(op("create", "Meetings/2026/Q4/Budget.md", "hi\n"), op("append", "Daily/m.md", "y")), POLICY))
    assert (notes / "Meetings/2026/Q4/Budget.md").read_text() == "hi\n"
    assert (os.stat(notes / "Daily/m.md").st_mode & 0o777) == 0o600
    rec = json.loads((home / "changes" / RUN / "record.json").read_text())
    assert rec["created_dirs"] == ["Meetings", "Meetings/2026", "Meetings/2026/Q4"]


def test_record_holds_no_note_text_and_prior_has_it(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "secret-ish invented line\n")
    st.apply(st.check(proposal(op("append", "Daily/a.md", "added text")), POLICY))
    folder = home / "changes" / RUN
    raw = (folder / "record.json").read_text()
    assert "invented line" not in raw and "added text" not in raw
    rec = json.loads(raw)
    assert rec["schema"] == "midstory.change/1" and rec["kind"] == "apply" and rec["module"] == "meeting-notes"
    assert rec["at"].endswith("+00:00") and rec["summary"] == "File notes"
    f = rec["files"][0]
    assert f["path"] == "Daily/a.md" and f["ops"] == ["append"]
    assert f["hash_before"] == sha("secret-ish invented line\n") and f["hash_after"] == sha((notes / "Daily/a.md").read_bytes())
    assert (folder / "prior" / "0").read_bytes() == b"secret-ish invented line\n"
    assert not (folder / "journal.json").exists()


def test_all_or_none_when_second_write_fails(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", b"\xef\xbb\xbfalpha\r\n")
    put(notes, "Daily/b.md", "beta\n")
    before = snapshot(notes)
    real = FileStorage._write_target
    calls = []

    def flaky(self, run_id, t, entry):
        calls.append(t.path)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(self, run_id, t, entry)

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    plan = st.check(
        proposal(
            op("append", "Daily/a.md", "one"),
            op("append", "Daily/b.md", "two"),
            op("create", "Meetings/New/Note.md", "x\n"),
        ),
        POLICY,
    )
    assert plan.ok
    with pytest.raises(OSError):
        st.apply(plan)
    assert len(calls) == 2
    assert snapshot(notes) == before  # byte for byte, created files and folders gone
    assert not tmp_files(notes)
    assert json.loads((home / "changes" / RUN / "journal.json").read_text())["state"] == "rolled_back"
    assert not (home / "changes" / RUN / "record.json").exists()


def test_failure_after_first_file_written_restores_it(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    put(notes, "Daily/b.md", "beta\n")
    before = snapshot(notes)
    real = FileStorage._write_target
    n = []

    def flaky(self, run_id, t, entry):
        n.append(1)
        real(self, run_id, t, entry)
        if len(n) == 2:
            raise OSError("late failure")

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    plan = st.check(proposal(op("append", "Daily/a.md", "one"), op("append", "Daily/b.md", "two"), op("create", "Meetings/N/x.md", "y")), POLICY)
    with pytest.raises(OSError):
        st.apply(plan)
    assert snapshot(notes) == before


def _lock_is_held(home):
    """True when another open file description can't take the writer lock right now."""
    fd = os.open(str(home / "writer.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)  # closing also drops a lock it did take
    return False


@pytest.mark.parametrize("crash_at", [2, 3], ids=["halfway", "before-the-last-file"])
@pytest.mark.parametrize("how", ["recover", "apply"])
def test_crash_recovery_by_recover_and_by_next_apply(tmp_path, monkeypatch, how, crash_at):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    put(notes, "Daily/b.md", "beta\n")
    before = snapshot(notes)
    real = FileStorage._write_target
    n = []

    def crash(self, run_id, t, entry):
        n.append(1)
        if len(n) == crash_at:
            raise KeyboardInterrupt  # the process "dies" here: the journal and earlier files are on disk, the rest is not
        real(self, run_id, t, entry)

    with monkeypatch.context() as m:
        m.setattr(FileStorage, "_write_target", crash)
        m.setattr(FileStorage, "_rollback", lambda self, journal, folder, live=False: None)  # no rollback: a real crash
        plan = st.check(proposal(op("append", "Daily/a.md", "one"), op("append", "Daily/b.md", "two"), op("create", "Meetings/N/x.md", "y")), POLICY)
        with pytest.raises(KeyboardInterrupt):
            st.apply(plan)
    assert snapshot(notes) != before
    assert json.loads((home / "changes" / RUN / "journal.json").read_text())["state"] == "applying"
    held = []
    real_recover = FileStorage._recover_locked

    def watching(self):
        held.append(_lock_is_held(home))
        return real_recover(self)

    monkeypatch.setattr(FileStorage, "_recover_locked", watching)
    if how == "recover":
        assert st.recover() == [RUN]
    else:
        other = proposal(op("create", "Meetings/Other.md", "o\n"), run_id="20261202T121504Z-aaaaaaaa")
        st.apply(st.check(other, POLICY))
        expect = dict(before, **{"Meetings": None, "Meetings/Other.md": b"o\n"})
        assert snapshot(notes) == expect  # the half-written change is undone before the next one goes in
    assert held and all(held)  # recovery always ran under the writer lock
    if how == "recover":
        assert snapshot(notes) == before
        assert st.recover() == []
    assert json.loads((home / "changes" / RUN / "journal.json").read_text())["state"] == "rolled_back"


def test_recovery_keeps_bytes_it_did_not_write(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "prior\n")
    folder = home / "changes" / RUN
    folder.mkdir(parents=True)
    import base64

    journal = {
        "schema": "midstory.journal/1", "run_id": RUN, "state": "applying", "created_dirs": [],
        "files": [{"path": "Daily/a.md", "prior": base64.b64encode(b"prior\n").decode(), "after": sha("planned\n"),
                   "tmp": ".midstory-tmp-00000000", "trash": False, "mode": None}],
    }
    (folder / "journal.json").write_text(json.dumps(journal))
    put(notes, "Daily/a.md", "somebody else's edit\n")
    assert st.recover() == [RUN]
    assert (notes / "Daily/a.md").read_text() == "somebody else's edit\n"  # the person's version stays
    kept = list((home / "trash" / RUN / "Daily").iterdir())
    assert len(kept) == 1 and kept[0].read_text() == "prior\n"
    assert json.loads((folder / "journal.json").read_text())["left_as_found"] == ["Daily/a.md"]


def test_rollback_never_overwrites_an_edit_made_during_the_write(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    put(notes, "Daily/b.md", "beta\n")
    real = FileStorage._write_target
    n = []

    def flaky(self, run_id, t, entry):
        n.append(1)
        real(self, run_id, t, entry)
        if len(n) == 2:
            put(notes, "Daily/a.md", "alpha, edited by the person\n")  # they save while the change is being written
            raise OSError("late failure")

    monkeypatch.setattr(FileStorage, "_write_target", flaky)
    plan = st.check(proposal(op("append", "Daily/a.md", "one"), op("append", "Daily/b.md", "two"), op("create", "Meetings/N/x.md", "y")), POLICY)
    with pytest.raises(OSError):
        st.apply(plan)
    assert (notes / "Daily/a.md").read_text() == "alpha, edited by the person\n"
    assert (notes / "Daily/b.md").read_text() == "beta\n" and not (notes / "Meetings").exists()
    (kept,) = (home / "trash" / RUN / "Daily").iterdir()
    assert kept.read_text() == "alpha\n"
    journal = json.loads((home / "changes" / RUN / "journal.json").read_text())
    assert journal["state"] == "rolled_back" and journal["left_as_found"] == ["Daily/a.md"]


def test_finished_record_with_leftover_journal_is_not_rolled_back(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    st.apply(st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY))
    folder = home / "changes" / RUN
    (folder / "journal.json").write_text(json.dumps({"schema": "midstory.journal/1", "run_id": RUN, "state": "applying", "files": []}))
    assert st.recover() == []
    assert (notes / "Meetings/A.md").exists() and not (folder / "journal.json").exists()


def test_stale_plan_changes_nothing(tmp_path):
    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    plan = st.check(proposal(op("append", "Daily/a.md", "one"), op("create", "Meetings/A.md", "a\n")), POLICY)
    put(notes, "Daily/a.md", "alpha edited\n")
    before = snapshot(notes)
    with pytest.raises(PlanStale):
        st.apply(plan)
    assert snapshot(notes) == before
    assert not (home / "changes" / RUN).exists()


def test_same_run_id_cannot_be_applied_twice(tmp_path):
    notes, home, st = make_env(tmp_path)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    st.apply(plan)
    with pytest.raises(Refused, match="never applied twice"):
        st.apply(plan)


def test_plan_with_refusals_is_refused(tmp_path):
    notes, home, st = make_env(tmp_path)
    plan = st.check(proposal(op("create", "Elsewhere/A.md", "a\n")), POLICY)
    assert plan.refusals
    with pytest.raises(Refused):
        st.apply(plan)


def test_run_id_that_is_a_path_trick_is_refused(tmp_path):
    notes, home, st = make_env(tmp_path)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n"), run_id="../x"), POLICY)
    with pytest.raises(Refused):
        st.apply(plan)
    assert not (tmp_path / "x").exists() and not (home / "changes").exists()


# ---------------------------------------------------------------- stops


def _stop_cases(tmp_path):
    return {
        "writer off": ("[writer]\nenabled = false\n", NOON, None),
        "stop file": ("", NOON, "STOP"),
        "module off": ("[modules.meeting-notes]\nenabled = false\n", NOON, None),
        "quiet hours": ('[writer]\nquiet_hours = "22:00-07:00"\n', datetime(2026, 12, 2, 23, 30, tzinfo=timezone.utc), None),
    }


@pytest.mark.parametrize("case", ["writer off", "stop file", "module off", "quiet hours"])
def test_stops_refuse_apply_and_change_nothing(tmp_path, case):
    extra, clock, stopfile = _stop_cases(tmp_path)[case]
    notes, home, st = make_env(tmp_path, config_extra=extra, clock=clock)
    if stopfile:
        (home / stopfile).write_text("anything at all")
    before = snapshot(notes)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    with pytest.raises(Refused):
        st.apply(plan)
    assert snapshot(notes) == before and not (home / "changes").exists()


def test_stop_set_while_apply_waits_for_the_lock_still_wins(tmp_path):
    import threading

    from midstory.lock import writer_lock

    notes, home, st = make_env(tmp_path, timeout=5)
    before = snapshot(notes)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    outcome = {}

    def other():
        try:
            st.apply(plan)
            outcome["applied"] = True
        except Refused as err:
            outcome["refused"] = str(err)

    with writer_lock(home):
        t = threading.Thread(target=other)
        t.start()
        t.join(0.3)  # the apply is now waiting for the lock
        (home / "STOP").write_text("")
    t.join(10)
    assert "refused" in outcome
    assert snapshot(notes) == before and not (home / "changes").exists()


def test_quiet_hours_allow_apply_outside_the_window(tmp_path):
    notes, home, st = make_env(tmp_path, config_extra='[writer]\nquiet_hours = "22:00-07:00"\n')
    st.apply(st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY))
    assert (notes / "Meetings/A.md").exists()


# ---------------------------------------------------------------- claim and lock


def test_missing_claim_refuses(tmp_path):
    notes, home, st = make_env(tmp_path, claim=False)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    with pytest.raises(Refused, match="midstory init"):
        st.apply(plan)
    assert not (notes / "Meetings").exists()


def test_claim_of_another_home_refuses(tmp_path):
    notes, home, st = make_env(tmp_path)
    other = tmp_path / "other-home"
    other.mkdir()
    (notes / ".midstory-writer").unlink()
    from midstory.home import claim_notes_root

    claim_notes_root(notes, other)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    with pytest.raises(Refused, match="claimed by"):
        st.apply(plan)


def test_lock_held_elsewhere_makes_apply_wait_then_refuse(tmp_path):
    notes, home, st = make_env(tmp_path, timeout=0.2)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    fd = os.open(home / "writer.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(Refused, match="busy"):
            st.apply(plan)
    finally:
        os.close(fd)
    assert not (notes / "Meetings/A.md").exists()
    st.apply(plan)
    assert (notes / "Meetings/A.md").exists()


def test_hard_link_appearing_is_not_followed_and_created_file_is_exclusive(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)
    real = FileStorage._file_bytes
    state = {"n": 0}

    def sneaky(self, disk):
        out = real(self, disk)
        state["n"] += 1
        if state["n"] == 2 and disk == "Meetings/A.md":  # just before the exclusive create: someone else makes the file
            (notes / "Meetings").mkdir(exist_ok=True)
            (notes / "Meetings/A.md").write_text("theirs\n")
        return out

    monkeypatch.setattr(FileStorage, "_file_bytes", sneaky)
    with pytest.raises(PlanStale):
        st.apply(plan)
    assert (notes / "Meetings/A.md").read_text() == "theirs\n"
    assert not tmp_files(notes)


def test_link_fallback_when_no_hard_links(tmp_path, monkeypatch):
    notes, home, st = make_env(tmp_path)
    plan = st.check(proposal(op("create", "Meetings/A.md", "a\n")), POLICY)

    def nolink(a, b):
        raise OSError(1, "not supported")

    monkeypatch.setattr(os, "link", nolink)
    st.apply(plan)
    assert (notes / "Meetings/A.md").read_text() == "a\n" and not tmp_files(notes)


def test_failure_writing_the_record_rolls_everything_back(tmp_path, monkeypatch):
    from midstory.storage import changes

    notes, home, st = make_env(tmp_path)
    put(notes, "Daily/a.md", "alpha\n")
    before = snapshot(notes)
    real = changes.write_atomic

    def failing(path, data, mode=0o644):
        if path.name == "record.json":
            raise OSError("disk full")
        return real(path, data, mode)

    monkeypatch.setattr(changes, "write_atomic", failing)
    plan = st.check(proposal(op("append", "Daily/a.md", "one"), op("create", "Meetings/N/x.md", "y")), POLICY)
    with pytest.raises(OSError):
        st.apply(plan)
    assert snapshot(notes) == before
    assert json.loads((home / "changes" / RUN / "journal.json").read_text())["state"] == "rolled_back"
    assert not (home / "changes" / RUN / "record.json").exists()
