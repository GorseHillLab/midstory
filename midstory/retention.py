"""Keeping what privacy.md promises: the text of what was said is gone after 30 days (`voice.RECORD_KEEP`, whatever `keep_days` says), and logs never outlive it either.

One daily step (run by the tick, next to the writer's prune). After the retention period it
- deletes closed reword requests (`requests/*/done/`), which hold the words of the request;
- blanks the text of answers that came by voice (`via` ends `+voice`) in `asks/done/`; the choice and the time stay;
- deletes each run's log, proposal and plan (`runs/<id>/log.txt`, `proposal.json`, `plan.json`); the run's small
  `record.json` stays, so status and history still work.
Undo does not need any of these: it uses `changes/`, which the writer's own prune handles.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import asks, config as config_mod, itemnotes, voice
from midstory.errors import MidstoryError
from midstory.ids import is_run_id
from midstory.storage.fsio import write_atomic

RUN_FILES = ("log.txt", "proposal.json", "plan.json")


def _run_time(run_id: str) -> datetime | None:
    try:
        return datetime.strptime(run_id[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _apply_run_ids(home: Path, now: datetime) -> set[str]:
    """The runs whose apply ask is still open and not expired: their proposal and plan are what answering yes applies. (An
    expired ask can no longer be answered, so it keeps nothing.)"""
    try:
        return {
            a.action.params["run_id"]
            for a in asks._load_open(Path(home))
            if a.action is not None and "run_id" in a.action.params and not asks._expired(a, now)
        }
    except OSError:
        return set()


def prune_runs(home: Path, cutoff: datetime, now: datetime) -> int:
    """Delete the log, proposal and plan of every run started before `cutoff`, except a run whose apply ask is still open.
    Returns how many files went."""
    base = Path(home) / "runs"
    removed = 0
    keep = _apply_run_ids(home, now)
    try:
        names = [n for n in os.listdir(base) if is_run_id(n)]
    except OSError:
        return 0
    for name in names:
        at = _run_time(name)
        if at is None or at >= cutoff or name in keep:
            continue
        for fname in RUN_FILES:
            try:
                (base / name / fname).unlink()
                removed += 1
            except OSError:
                pass
    return removed


def prune_done_requests(home: Path, cutoff: datetime) -> int:
    """Delete closed requests (`requests/<module>/done/*.json`) closed before `cutoff`, or with no readable close time and older
    than `cutoff` by file time."""
    removed = 0
    root = Path(home) / "requests"
    try:
        modules = os.listdir(root)
    except OSError:
        return 0
    for module in modules:
        done = root / module / "done"
        try:
            names = os.listdir(done)
        except OSError:
            continue
        for name in names:
            path = done / name
            if name.startswith(".tmp-"):
                continue
            try:
                try:
                    closed = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["closed"])
                    if closed.tzinfo is None:
                        closed = closed.replace(tzinfo=timezone.utc)
                except (ValueError, KeyError, TypeError, OSError):
                    closed = datetime.fromtimestamp(path.lstat().st_mtime, timezone.utc)
                if closed < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    return removed


def blank_voice_answers(home: Path, cutoff: datetime) -> int:
    """Remove the text of answers that came by voice, in closed asks answered before `cutoff`. Returns how many were blanked."""
    done = Path(home) / "asks" / "done"
    blanked = 0
    try:
        names = [n for n in os.listdir(done) if n.endswith(".json") and not n.startswith(".")]
    except OSError:
        return 0
    for name in names:
        path = done / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            ans = data.get("answer")
            if not isinstance(ans, dict) or not isinstance(ans.get("via"), str) or not ans["via"].endswith("+voice"):
                continue
            if not ans.get("text"):
                continue
            at = datetime.fromisoformat(ans["at"])
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if at >= cutoff:
                continue
            ans["text"] = None
            write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
            blanked += 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return blanked


def clear_voice_marker(home: Path) -> bool:
    """Remove the marker that says a spoken reply's text is kept, once no closed ask holds one. Returns True if it was removed."""
    from midstory.lock import writer_lock

    try:
        with writer_lock(home):  # an answer being stored holds the lock, so a new reply cannot slip in between the look and the delete
            if config_mod._voice_answer_text_in_asks(Path(home)):
                return False
            (Path(home) / config_mod.VOICE_REPLY_FILE).unlink()
            return True
    except (OSError, MidstoryError):
        return False


def prune_text(home: Path, now: datetime) -> None:
    """The daily step: everything above, for anything older than `voice.RECORD_KEEP` (30 days, whatever `keep_days` says)."""
    cutoff = now - voice.RECORD_KEEP
    prune_runs(home, cutoff, now)
    prune_done_requests(home, cutoff)
    blank_voice_answers(home, cutoff)
    clear_voice_marker(home)
