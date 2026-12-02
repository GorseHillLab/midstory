"""Ids and the writer lock: invented data, temporary folders only."""

import threading
from datetime import datetime, timedelta, timezone

import pytest

from midstory.errors import Refused
from midstory.ids import is_id, is_run_id, new_id, new_run_id
from midstory.lock import writer_lock


def test_run_id_format_and_utc():
    at = datetime(2026, 12, 2, 7, 15, 3, tzinfo=timezone(timedelta(hours=-5)))
    rid = new_run_id(at)
    assert rid.startswith("20261202T121503Z-") and is_run_id(rid)
    assert new_run_id(at) != rid


def test_run_id_needs_an_offset():
    with pytest.raises(ValueError):
        new_run_id(datetime(2026, 12, 2, 7, 15))


@pytest.mark.parametrize("bad", ["../x", "20261202T121503Z-3F9A0C1E", "20261202T121503Z-3f9a0c1", "", None, 7,
                                 "20261202T121503Z-3f9a0c1e/..", "20261202T121503Z-3f9a0c1e\n"])
def test_bad_run_ids(bad):
    assert not is_run_id(bad)


def test_new_id():
    ids = {new_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(len(i) == 26 and is_id(i) for i in ids)
    assert not is_id("../../etc") and not is_id(new_id().upper()) and not is_id(new_id() + "a")


def test_lock_needs_an_existing_home(tmp_path):
    with pytest.raises(Refused):
        with writer_lock(tmp_path / "missing"):
            pass


def test_lock_is_reentrant_in_one_thread(tmp_path):
    with writer_lock(tmp_path):
        with writer_lock(tmp_path, timeout=0.1):
            pass
    assert (tmp_path / "writer.lock").exists()


def test_other_thread_waits_then_gives_up(tmp_path):
    outcome = {}

    def other():
        try:
            with writer_lock(tmp_path, timeout=0.2):
                outcome["got"] = True
        except Refused as err:
            outcome["refused"] = str(err)

    with writer_lock(tmp_path):
        t = threading.Thread(target=other)
        t.start()
        t.join(5)
    assert "refused" in outcome and "busy" in outcome["refused"]

    t = threading.Thread(target=other)
    t.start()
    t.join(5)
    assert outcome.get("got") is True


def test_lock_released_after_an_error(tmp_path):
    with pytest.raises(RuntimeError):
        with writer_lock(tmp_path):
            raise RuntimeError("boom")
    done = []

    def other():
        with writer_lock(tmp_path, timeout=0.2):
            done.append(True)

    t = threading.Thread(target=other)
    t.start()
    t.join(5)
    assert done == [True]
