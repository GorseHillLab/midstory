"""The home folder's identity and the writer claim on a notes folder (CONTRACTS.md section 2).

`home.json` names the home. The notes root holds `.midstory-writer` naming the one home allowed to write there, so two computers
sharing a synced notes folder can't both write. `midstory init` (a later brief) calls `ensure_home_id` and `claim_notes_root`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from midstory.errors import Refused
from midstory.ids import is_id, new_id
from midstory.storage.fsio import fsync_dir, write_atomic, write_new

HOME_SCHEMA = "midstory.home/1"
CLAIM_SCHEMA = "midstory.writer-claim/1"
HOME_FILE = "home.json"
CLAIM_FILE = ".midstory-writer"


def _read_json(path: Path, schema: str, what: str) -> dict:
    """The JSON object in `path`; FileNotFoundError if there is none; Refused if it is damaged or has an unknown schema."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        raise
    except OSError:
        raise Refused(f"The {what} file {path.name} could not be read; check that it is a normal readable file.") from None
    try:
        with os.fdopen(fd, "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        raise Refused(f"The {what} file {path.name} is not valid; check it or restore it from a backup.") from None
    if not isinstance(data, dict) or data.get("schema") != schema:
        raise Refused(f"The {what} file {path.name} has a version this Midstory does not know; update Midstory.")
    return data


def ensure_home_id(home: Path) -> str:
    """The home's id from `home.json`, creating the file on first use."""
    home = Path(home)
    if not home.is_dir():
        raise Refused("The Midstory home folder doesn't exist; run midstory init first.")
    path = home / HOME_FILE
    try:
        data = _read_json(path, HOME_SCHEMA, "home")
    except FileNotFoundError:
        data = {"schema": HOME_SCHEMA, "id": new_id()}
        write_atomic(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
        return data["id"]
    if not is_id(data.get("id")):
        raise Refused("home.json has no valid id; check the file or restore it from a backup.")
    return data["id"]


def _claimed_home(notes_root: Path) -> str | None:
    try:
        data = _read_json(Path(notes_root) / CLAIM_FILE, CLAIM_SCHEMA, "writer claim")
    except FileNotFoundError:
        return None
    hid = data.get("home_id")
    if not is_id(hid):
        raise Refused("The writer claim in the notes folder has no valid home id; check or remove .midstory-writer.")
    return hid


def claim_notes_root(notes_root: Path, home: Path) -> None:
    """Write the writer claim if the notes folder has none. Fine if this home already holds it; refuses another home's."""
    notes_root = Path(notes_root)
    mine = ensure_home_id(home)
    body = json.dumps({"schema": CLAIM_SCHEMA, "home_id": mine}, indent=2) + "\n"
    try:
        write_new(notes_root / CLAIM_FILE, body.encode("utf-8"), 0o644)
        fsync_dir(notes_root)
        return
    except FileExistsError:
        pass
    if _claimed_home(notes_root) != mine:
        raise Refused("This notes folder is already claimed by a different Midstory home, so this one won't write to it.")


def check_claim(notes_root: Path, home: Path) -> None:
    """Refuse unless the notes folder's claim names this home."""
    claimed = _claimed_home(notes_root)
    if claimed is None:
        raise Refused("This notes folder hasn't been set up for Midstory; run midstory init.")
    if claimed != ensure_home_id(home):
        raise Refused("This notes folder is claimed by a different Midstory home, so this one won't write to it.")
