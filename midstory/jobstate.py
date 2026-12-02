"""Job state (CONTRACTS.md section 3, step 5): `state/jobs.json` in the home.

Per full job id: its state (`shadow`, `ask` or `live`), the prompt hash it was last confirmed with, and the time its last
successful run started. A job never seen is in `shadow`. Writes are atomic and happen under the writer lock.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from midstory.errors import Refused
from midstory.lock import writer_lock
from midstory.storage.fsio import write_atomic

SCHEMA = "midstory.job-state/1"
STATES = ("shadow", "ask", "live")


def _path(home: Path) -> Path:
    return Path(home) / "state" / "jobs.json"


def _load(home: Path) -> dict:
    try:
        raw = _path(home).read_bytes()
    except FileNotFoundError:
        return {}
    except OSError:
        raise Refused("The job state file could not be read; check that state/jobs.json is readable.") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Refused("The job state file is not valid; check state/jobs.json or restore it from a backup.") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("jobs"), dict):
        raise Refused("The job state file has a version this Midstory does not know; update Midstory.")
    return data["jobs"]


def _save(home: Path, jobs: dict) -> None:
    path = _path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"schema": SCHEMA, "jobs": jobs}, indent=2, sort_keys=True) + "\n"
    write_atomic(path, body.encode("utf-8"))


def _entry(jobs: dict, full_id: str) -> dict:
    e = jobs.get(full_id)
    return dict(e) if isinstance(e, dict) else {}


def get_state(home: Path, full_id: str) -> str:
    state = _entry(_load(home), full_id).get("state")
    return state if state in STATES else "shadow"


def prompt_hash(home: Path, full_id: str) -> str | None:
    """The prompt hash the job was last confirmed with, or None."""
    h = _entry(_load(home), full_id).get("prompt_sha256")
    return h if isinstance(h, str) else None


def set_state(home: Path, full_id: str, state: str, *, prompt_sha256: str | None = None, keep_hash: bool = False) -> None:
    """Set a job's state. `prompt_sha256` records the prompt the person confirmed; `keep_hash` leaves the stored one as it is."""
    if state not in STATES:
        raise Refused("A job's state must be shadow, ask or live.")
    with writer_lock(home):
        jobs = _load(home)
        e = _entry(jobs, full_id)
        if state == "shadow" and e.get("state") != "shadow":
            e["shadow_since"] = datetime.now(timezone.utc).isoformat()  # when it entered shadow; offers count a week from here
        e["state"] = state
        if not keep_hash:
            e["prompt_sha256"] = prompt_sha256
        jobs[full_id] = e
        _save(home, jobs)


def last_success(home: Path, full_id: str) -> datetime | None:
    """When the last successful run of the job started, or None if it never succeeded."""
    value = _entry(_load(home), full_id).get("last_success")
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None and dt.utcoffset() is not None else None


def record_success(home: Path, full_id: str, started: datetime, prompt_sha256: str | None = None) -> None:
    """Note a successful run. In shadow, a prompt that differs from the one the earlier runs used starts the week again."""
    if started.tzinfo is None or started.utcoffset() is None:
        raise ValueError("a start time needs a UTC offset")
    with writer_lock(home):
        jobs = _load(home)
        e = _entry(jobs, full_id)
        if e.setdefault("state", "shadow") == "shadow":
            e.setdefault("shadow_since", started.isoformat())  # an old file without it counts from the first run seen
            seen = e.get("shadow_prompt_sha256")
            if prompt_sha256 is not None:
                if isinstance(seen, str) and seen != prompt_sha256:
                    e["shadow_since"] = started.isoformat()  # a new prompt has never run: the clean week starts over
                e["shadow_prompt_sha256"] = prompt_sha256
        e["last_success"] = started.isoformat()
        jobs[full_id] = e
        _save(home, jobs)


def shadow_since(home: Path, full_id: str) -> datetime | None:
    """When the job entered shadow, or None if that was not recorded (an older state file)."""
    value = _entry(_load(home), full_id).get("shadow_since")
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None and dt.utcoffset() is not None else None
