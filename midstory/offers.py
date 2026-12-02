"""The offer to leave shadow (CONTRACTS.md section 3).

A new job starts in `shadow`: it proposes, nothing is applied and nobody is asked. After a clean week the kernel offers, as one
kernel-written ask, to move it on. The words are the kernel's own: counts from the run records, never text an agent wrote.

An offer is raised when the job has been in shadow for 7 days, at least 5 runs ended `ok` in those days and none ended `failed`,
`refused` or `timed_out`. "Not now" is remembered for 14 days. A changed prompt is a new question.
`review` is called by `tick`; it does its work at most once a day (`state/offers.json`).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from midstory import asks, jobstate
from midstory.manifest import Module
from midstory.storage.fsio import write_atomic

SCHEMA = "midstory.offers-state/1"
WINDOW = timedelta(days=7)
MIN_OK = 5
BAD = ("failed", "refused", "timed_out")
NOT_NOW_FOR = timedelta(days=14)
EVERY = timedelta(days=1)
ASK_MODULE = "kernel"


def _state_path(home: Path) -> Path:
    return Path(home) / "state" / "offers.json"


def _time(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo is not None else None


def _last_review(home: Path) -> datetime | None:
    try:
        data = json.loads(_state_path(home).read_text(encoding="utf-8"))
        return _time(data["last_review"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _records(home: Path, full_id: str) -> list[dict]:
    """The run records of one job (dry runs left out)."""
    out = []
    runs = Path(home) / "runs"
    if not runs.is_dir():
        return out
    for path in runs.glob("*/record.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("job") == full_id and not rec.get("dry_run"):
            out.append(rec)
    return out


def _since(home: Path, full_id: str, records: list[dict]) -> datetime | None:
    """When the job entered shadow; for an old state file, the first run seen."""
    when = jobstate.shadow_since(home, full_id)
    if when is not None:
        return when
    starts = [t for t in (_time(r.get("started")) for r in records) if t is not None]
    return min(starts) if starts else None


def _not_now_recently(home: Path, key: str, now: datetime) -> bool:
    done = Path(home) / "asks" / "done"
    if not done.is_dir():
        return False
    for path in done.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        answer = data.get("answer") if isinstance(data, dict) else None
        if data.get("dedupe_key") != key or not isinstance(answer, dict) or answer.get("option") != "not-now":
            continue
        at = _time(answer.get("at"))
        if at is None or now - at < NOT_NOW_FOR:
            return True
    return False


def _name(module: Module, job_id: str) -> str:
    name = module.name.strip()
    if len(name) > 40 or asks.text_problem(name):
        name = module.id
    return name if len(module.jobs) <= 1 else f"{name} {job_id}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _offer(home: Path, module: Module, job, now: datetime) -> bool:
    full_id = job.full_id
    if jobstate.get_state(home, full_id) != "shadow":
        return False
    # Only runs made with the prompt as it is now count: a prompt that has never run has no clean week behind it.
    records = [r for r in _records(home, full_id) if r.get("prompt_sha256") == job.prompt_sha256]
    since = _since(home, full_id, records)
    if since is None or now - since < WINDOW:
        return False
    cutoff = now - WINDOW
    recent = [r for r in records if (t := _time(r.get("started"))) is not None and t >= cutoff]
    if any(r.get("status") in BAD for r in recent):
        return False
    ok = [r for r in recent if r.get("status") == "ok"]
    if len(ok) < MIN_OK:
        return False
    key = f"offer:{full_id}:{job.prompt_sha256[:16]}"
    if _not_now_recently(home, key, now):
        return False
    changes = sum(r["ops"] for r in ok if isinstance(r.get("ops"), int) and not isinstance(r.get("ops"), bool))
    body = (
        f"In the last 7 days it ran {_plural(len(ok), 'time')} with no problems. "
        f"It would have made {_plural(changes, 'change')} to your notes. "
        "Nothing was changed, because new jobs only propose at first. "
        "If you choose to let it file changes without asking, replacing a note still asks. "
        "You can move it back at any time, and every change can be undone."
    )
    asks.raise_ask(
        home,
        module=ASK_MODULE,
        title=f"{_name(module, job.id)} has run cleanly for a week. Let it file its changes?",
        body=body,
        options=[
            asks.Option("ask", "Yes, ask me before each change", True),
            asks.Option("live", "Yes, file changes without asking"),
            asks.Option("not-now", "Not now"),
        ],
        action=asks.Action(
            "ask", "set_job_state", {"job": full_id, "states": {"ask": "ask", "live": "live"}, "also_on": ["live"], "prompt_sha256": job.prompt_sha256}
        ),
        dedupe_key=key,
        now=now,
    )
    return True


def review(home: Path, modules: Mapping[str, Module] | list[Module], now: datetime | None = None) -> list[str]:
    """Offer to leave shadow for each job that has earned it. Works at most once a day; returns the jobs offered about."""
    home = Path(home)
    now = now or datetime.now(timezone.utc)
    last = _last_review(home)
    if last is not None and timedelta(0) <= now - last < EVERY:
        return []
    mods = list(modules.values()) if isinstance(modules, Mapping) else list(modules)
    offered = [j.full_id for m in mods for j in m.jobs if _offer(home, m, j, now)]
    state = _state_path(home)
    state.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(state, (json.dumps({"schema": SCHEMA, "last_review": now.isoformat()}, indent=2) + "\n").encode("utf-8"))
    return offered
