"""Module approval (CONTRACTS.md section 4, "Widening", and section 5, `approve_module_change`).

`state/modules.json` records what the person allowed: per module id, the approved snapshot, its fingerprint and when.
A module runs only while its current fingerprint equals the approved one. `review` compares every loaded module with what was
approved: a change that widens what the module can do raises one kernel ask; a change that only narrows it, or leaves it as it
was, is stored without asking. Writes are atomic and happen under the writer lock.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import midstory
from midstory import asks, data, manifest
from midstory.errors import ConfigError, Refused
from midstory.lock import writer_lock
from midstory.manifest import Module
from midstory.storage.fsio import write_atomic

SCHEMA = "midstory.modules-state/1"
FILE = "modules.json"
PACKAGE_MODULES = data.modules_dir()  # first-party modules: inside the package, or modules/ in a checkout
ASK_MODULE = "kernel"
_MORE = "And more."


def _path(home: Path) -> Path:
    return Path(home) / "state" / FILE


def _read(home: Path) -> dict[str, dict[str, Any]]:
    path = _path(home)
    bad = ConfigError("state/modules.json is damaged; delete it and every module will be asked about again.")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return {}
    except OSError:
        raise bad from None
    try:
        with os.fdopen(fd, "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        raise bad from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("modules"), dict):
        raise bad
    for entry in data["modules"].values():
        if not isinstance(entry, dict) or not isinstance(entry.get("snapshot"), dict) or not isinstance(entry.get("fingerprint"), str):
            raise bad
    return data["modules"]


def _write(home: Path, items: dict[str, dict[str, Any]]) -> None:
    path = _path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": SCHEMA, "modules": {k: items[k] for k in sorted(items)}}
    write_atomic(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"), 0o600)


def _store(home: Path, module: Module, now: datetime | None) -> None:
    when = now or datetime.now(timezone.utc)
    with writer_lock(home):
        items = _read(home)
        items[module.id] = {
            "snapshot": manifest.snapshot(module),
            "fingerprint": manifest.fingerprint(module),
            "approved_at": when.isoformat(timespec="seconds"),
        }
        _write(home, items)


def is_approved(home: Path, module: Module) -> bool:
    """True only if the stored fingerprint equals the module's current one."""
    entry = _read(home).get(module.id)
    return entry is not None and entry["fingerprint"] == manifest.fingerprint(module)


def _first_party(module: Module, root: Path) -> bool:
    try:
        return Path(module.folder).resolve().is_relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False


def _clean(text: str) -> str:
    """Make a manifest sentence safe to show: no `>` (nested folders read "A - B")."""
    return text.replace(" > ", " - ")


def _body(sentences: list[str]) -> str:
    sentences = [_clean(s) for s in sentences]
    full = " ".join(sentences)
    if len(full) <= asks.BODY_MAX:
        return full
    out: list[str] = []
    for s in sentences:
        candidate = " ".join(out + [s, _MORE])
        if len(candidate) > asks.BODY_MAX:
            break
        out.append(s)
    return " ".join(out + [_MORE])


def _shown_name(name: str, fallback: str) -> str:
    name = name.strip()
    if len(name) > 40 or asks.text_problem(name):
        return fallback
    return name


def _declined(home: Path, dedupe_key: str) -> bool:
    """True if the person already answered "Not now" to this exact question (same module, same fingerprint).

    The scheduler calls `review` every minute; without this, a "Not now" would be asked again at the next tick. A changed
    module has a new fingerprint and so a new question. An ask that expired unanswered is asked again.
    """
    done = home / "asks" / "done"
    if not done.is_dir():
        return False
    for path in done.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        answer = data.get("answer") if isinstance(data, dict) else None
        if data.get("dedupe_key") == dedupe_key and isinstance(answer, dict) and answer.get("option") == "not-now":
            return True
    return False


def _raise(home: Path, module: Module, fp: str, old: Module | None, first_party: bool, now: datetime | None,
           models: Mapping[str, str] | None = None) -> bool:
    name = _shown_name(module.name, module.id)
    sentences = manifest.widening(old, module, dict(models) if models else None)
    if asks.text_problem(" ".join(sentences).replace(" > ", " - ")):
        sentences = [f"{name} asks for more than it was allowed before."]
    title = f"Allow {name} to start?" if old is None else f"Allow the update to {name}?"
    key = f"module:{module.id}:{fp[:16]}"
    # an older question about this module (it changed again before that one was answered) can no longer be allowed: close it
    asks.withdraw(home, module=ASK_MODULE, key_prefix=f"module:{module.id}:", keep=key, now=now)
    if _declined(home, key):
        return False
    asks.raise_ask(
        home,
        module=ASK_MODULE,
        title=title,
        body=_body(sentences),
        options=[asks.Option("allow", "Allow", first_party), asks.Option("not-now", "Not now", not first_party)],
        action=asks.Action("allow", "approve_module_change", {"module": module.id, "fingerprint": fp}),
        dedupe_key=key,
        now=now,
    )
    return True


def review(
    home: Path,
    modules: Mapping[str, Module] | list[Module],
    *,
    now: datetime | None = None,
    first_party_root: Path | None = None,
    models: Mapping[str, str] | None = None,
) -> list[str]:
    """Compare each module with what was approved; ask about widening, store the rest. Returns ids still waiting."""
    root = PACKAGE_MODULES if first_party_root is None else Path(first_party_root)
    mods = list(modules.values()) if isinstance(modules, Mapping) else list(modules)
    waiting: list[str] = []
    for m in mods:
        fp = manifest.fingerprint(m)
        entry = _read(home).get(m.id)
        if entry is not None and entry["fingerprint"] == fp:
            continue
        try:
            old = manifest.from_snapshot(entry["snapshot"]) if entry is not None else None
        except (KeyError, TypeError, ValueError, ConfigError):
            old = None
        if old is not None and not manifest.widening(old, m):
            _store(home, m, now)
            continue
        _raise(home, m, fp, old, _first_party(m, root), now, models)
        waiting.append(m.id)  # still waiting even when declined: it doesn't run until allowed
    return waiting


def pending_widening(home: Path, module: Module, models: Mapping[str, str] | None = None) -> list[str]:
    """What the person still has to allow before this module may run: the widening sentences, or [] if it is approved or
    changed only in ways that don't widen what it can do. Changes nothing (a dry run uses it)."""
    entry = _read(home).get(module.id)
    if entry is not None and entry["fingerprint"] == manifest.fingerprint(module):
        return []
    try:
        old = manifest.from_snapshot(entry["snapshot"]) if entry is not None else None
    except (KeyError, TypeError, ValueError, ConfigError):
        old = None
    return manifest.widening(old, module, dict(models) if models else None)


def approve_module_change(home: Path, modules: Mapping[str, Module] | list[Module], params: dict[str, Any]) -> str:
    """The handler body for `approve_module_change`: store the snapshot if the module is still as it was when asked."""
    if not isinstance(params, dict) or not isinstance(params.get("module"), str) or not isinstance(params.get("fingerprint"), str):
        raise Refused("This question is missing which module it is about; ask again.")
    by_id = dict(modules) if isinstance(modules, Mapping) else {m.id: m for m in modules}
    module = by_id.get(params["module"])
    if module is None:
        raise Refused("That module is not installed any more, so there is nothing to allow.")
    if manifest.fingerprint(module) != params["fingerprint"]:
        raise Refused("The module changed again; a new question will be asked.")
    _store(home, module, None)
    return f"{module.name} is allowed."
