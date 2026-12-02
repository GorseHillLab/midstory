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


def _find_home(home_id: str, near: Path) -> Path | None:
    """The folder of the home with this id, looked for where homes usually are: the default home, the folders beside `near`
    and the folders in the user's own folder. None if it isn't found (it may be on another computer or gone)."""
    places: list[Path] = []
    env = os.environ.get("MIDSTORY_HOME")
    places.append(Path(env).expanduser() if env else Path.home() / "midstory-home")
    for parent in (Path(near).parent, Path.home()):
        try:
            places.extend(sorted(p for p in parent.iterdir() if p.is_dir() and not p.is_symlink())[:300])
        except OSError:
            pass
    for place in places:
        try:
            if _read_json(place / HOME_FILE, HOME_SCHEMA, "home").get("id") == home_id:
                return place
        except (OSError, Refused):
            continue
    return None


def other_home_claims(notes_root: Path, claimed: str, home: Path, *, doing: str) -> Refused:
    """The refusal for a notes folder another home claims: which home (its folder, when found) and how to release the folder."""
    notes_root, home = Path(notes_root), Path(home)
    claim = notes_root / CLAIM_FILE
    owner = _find_home(claimed, home)
    if owner is not None:
        who = f"the Midstory home at {owner}"
        how = (f"If you still use that home, use it (add --home {owner} to the commands) or pick another notes folder. "
               f"If you don't, release this notes folder by deleting the file {claim}, then run this again.")
    else:
        who = f"another Midstory home (id {claimed}), whose folder wasn't found on this computer"
        how = (f"If that home is on another computer, use it there or pick another notes folder. If it is gone, release this notes "
               f"folder by deleting the file {claim}, then run this again.")
    return Refused(f"This notes folder is claimed by {who}, so this one won't {doing}. {how}")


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
    claimed = _claimed_home(notes_root)
    if claimed != mine:
        raise other_home_claims(notes_root, claimed, home, doing="write to it")


def check_claim(notes_root: Path, home: Path) -> None:
    """Refuse unless the notes folder's claim names this home."""
    claimed = _claimed_home(notes_root)
    if claimed is None:
        raise Refused("This notes folder hasn't been set up for Midstory; run midstory init.")
    if claimed != ensure_home_id(home):
        raise other_home_claims(notes_root, claimed, home, doing="write to it")
