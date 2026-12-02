"""Home identity and the writer claim. Invented data only."""

import json

import pytest

from midstory.errors import Refused
from midstory.home import CLAIM_FILE, check_claim, claim_notes_root, ensure_home_id
from midstory.ids import is_id


def test_home_id_created_once_and_stable(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    a = ensure_home_id(home)
    assert is_id(a) and ensure_home_id(home) == a
    assert json.loads((home / "home.json").read_text()) == {"schema": "midstory.home/1", "id": a}


def test_home_unknown_schema_refused(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "home.json").write_text('{"schema": "midstory.home/9", "id": "x"}')
    with pytest.raises(Refused):
        ensure_home_id(home)


def test_home_missing_folder_refused(tmp_path):
    with pytest.raises(Refused):
        ensure_home_id(tmp_path / "nope")


def test_claim_twice_same_home_is_fine(tmp_path):
    notes, home = tmp_path / "n", tmp_path / "h"
    notes.mkdir()
    home.mkdir()
    claim_notes_root(notes, home)
    claim_notes_root(notes, home)
    check_claim(notes, home)
    assert json.loads((notes / CLAIM_FILE).read_text())["schema"] == "midstory.writer-claim/1"


def test_claim_by_other_home_refused(tmp_path):
    notes, h1, h2 = tmp_path / "n", tmp_path / "h1", tmp_path / "h2"
    for d in (notes, h1, h2):
        d.mkdir()
    claim_notes_root(notes, h1)
    with pytest.raises(Refused, match="claimed by"):
        claim_notes_root(notes, h2)
    with pytest.raises(Refused, match="claimed by"):
        check_claim(notes, h2)


def test_missing_claim_refused(tmp_path):
    notes, home = tmp_path / "n", tmp_path / "h"
    notes.mkdir()
    home.mkdir()
    with pytest.raises(Refused, match="midstory init"):
        check_claim(notes, home)


def test_claim_unknown_schema_refused(tmp_path):
    notes, home = tmp_path / "n", tmp_path / "h"
    notes.mkdir()
    home.mkdir()
    (notes / CLAIM_FILE).write_text('{"schema": "midstory.writer-claim/9", "home_id": "x"}')
    with pytest.raises(Refused):
        check_claim(notes, home)
