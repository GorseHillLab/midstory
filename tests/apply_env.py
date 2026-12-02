"""Shared fixtures for the apply, undo and writer tests. Invented data only."""

import hashlib
from datetime import datetime, timezone

from midstory.home import claim_notes_root
from midstory.policy import WritePolicy
from midstory.proposal import Proposal
from midstory.storage.files import FileStorage

POLICY = WritePolicy.from_writes(
    "meeting-notes",
    {"Meetings": ["create"], "Daily": ["create", "append"], "People": ["append", "replace"]},
)
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def make_env(tmp_path, config_extra="", clock=NOON, claim=True, timeout=0.3):
    notes, home = tmp_path / "notes", tmp_path / "home"
    notes.mkdir()
    home.mkdir()
    (home / "config.toml").write_text(f"schema = 'midstory.config/1'\n{config_extra}\n[notes]\nroot = '{notes}'\n")
    if claim:
        claim_notes_root(notes, home)
    return notes, home, FileStorage(notes, home, lock_timeout=timeout, clock=lambda: clock)


def put(notes, rel, data):
    p = notes / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def op(kind, path, content="", **kw):
    return {"op": kind, "path": path, "content": content, **kw}


def proposal(*ops, run_id="20261202T121503Z-3f9a0c1e", module="meeting-notes", bases=None):
    data = {"summary": "File notes", "ops": [{"why": "w", "content": "", **o} for o in ops], "notes_for_user": [], "sources": []}
    return Proposal.from_agent(data, run_id, module, bases)


def snapshot(notes):
    """Every file and folder under the notes root except the writer claim: {relative path: bytes, or None for a folder}."""
    out = {}
    for p in sorted(notes.rglob("*")):
        rel = p.relative_to(notes).as_posix()
        if rel == ".midstory-writer":
            continue
        out[rel] = None if p.is_dir() else p.read_bytes()
    return out
