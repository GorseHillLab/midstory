"""Settings changed by an answer (CONTRACTS.md sections 2 and 5: the `set_setting` action).

The person's `config.toml` is never rewritten. An answer that changes a setting is kept in `state/overrides.json`, and
`config.load` applies it on top of the file. Only a short list of keys can be changed this way; anything else refuses.
Every write is atomic and happens under the writer lock.
"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from midstory.errors import ConfigError, Refused
from midstory.lock import writer_lock
from midstory.storage.fsio import write_atomic

SCHEMA = "midstory.overrides/1"
FILE = "overrides.json"
LABEL = "state/overrides.json"

_MODULE_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_NAME = re.compile(r"^[a-z0-9_]+$")
_KIND = re.compile(r"^[a-z0-9_]+$")
_PLACES = ("claude", "local")
_SCALARS = (str, int, float, bool)


def _path(home: Path) -> Path:
    return Path(home) / "state" / FILE


def _scalar_ok(v: Any) -> bool:
    return isinstance(v, _SCALARS) and not (isinstance(v, float) and not math.isfinite(v))


def check(key: Any, value: Any) -> Any:
    """The value in its stored form if `key` may be overridden with it; otherwise raises ConfigError (one plain sentence)."""
    if not isinstance(key, str):
        raise ConfigError("A setting name must be text.")
    parts = key.split(".")
    shown = f'"{key}"'
    if len(parts) == 2 and parts[0] == "privacy" and _KIND.match(parts[1]):
        if not isinstance(value, list) or not all(isinstance(d, str) and d in _PLACES for d in value):
            raise ConfigError(f'The setting {shown} must be a list that holds only "claude" and "local".')
        return list(dict.fromkeys(value))
    if len(parts) == 3 and parts[0] == "modules" and _MODULE_ID.match(parts[1]) and parts[2] == "enabled":
        if not isinstance(value, bool):
            raise ConfigError(f"The setting {shown} must be true or false.")
        return value
    if len(parts) == 4 and parts[0] == "modules" and _MODULE_ID.match(parts[1]) and parts[2] == "settings" and _NAME.match(parts[3]):
        if _scalar_ok(value) or (isinstance(value, list) and all(_scalar_ok(x) for x in value)):
            return list(value) if isinstance(value, list) else value
        raise ConfigError(f"The setting {shown} must be text, a number, true or false, or a list of those.")
    if parts == ["writer", "enabled"]:
        if not isinstance(value, bool):
            raise ConfigError(f"The setting {shown} must be true or false.")
        return value
    if parts == ["voice", "enabled"]:  # the Sources page's switch (a local request); config.toml itself is never rewritten
        if not isinstance(value, bool):
            raise ConfigError(f"The setting {shown} must be true or false.")
        return value
    raise ConfigError(f"The setting {shown} can't be changed by an answer; change it in config.toml.")


def _read(home: Path) -> dict[str, dict[str, Any]]:
    """The stored overrides, key -> {"value", "set_at"}; empty if there is no file. A damaged file is a ConfigError."""
    path = _path(home)
    bad = ConfigError(f"{LABEL} is damaged; fix it or delete the file to drop the changes made by your answers.")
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
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("overrides"), dict):
        raise bad
    out: dict[str, dict[str, Any]] = {}
    for key, entry in data["overrides"].items():
        if not isinstance(entry, dict) or "value" not in entry or not isinstance(entry.get("set_at"), str):
            raise bad
        try:
            item = {"value": check(key, entry["value"]), "set_at": entry["set_at"]}
            if "file" in entry:  # privacy only: what config.toml said for the kind when the answer was stored
                f = entry["file"]
                if not key.startswith("privacy.") or not (f is None or (isinstance(f, list) and all(d in _PLACES for d in f))):
                    raise bad
                item["file"] = None if f is None else sorted(set(f))
            out[key] = item
        except ConfigError:
            raise ConfigError(f"{LABEL} holds a setting that can't be changed by an answer; fix or delete the file.") from None
    return out


def _write(home: Path, items: dict[str, dict[str, Any]]) -> None:
    path = _path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": SCHEMA, "overrides": {k: items[k] for k in sorted(items)}}
    write_atomic(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"), 0o600)


def load_overrides(home: Path) -> dict[str, dict[str, Any]]:
    """For `config.load`: the stored overrides, read without the lock (writes are atomic)."""
    return _read(home)


def list_overrides(home: Path) -> dict[str, dict[str, Any]]:
    """Every override: key -> {"value": ..., "set_at": ISO time}."""
    return _read(home)


_UNSET: Any = object()


def set_override(home: Path, key: str, value: Any, *, now: datetime | None = None, file_value: Any = _UNSET) -> None:
    """Store an override. For a privacy key, `file_value` is what config.toml lists for that kind right now (None if it
    doesn't list the kind); `config.load` drops the override if the file's value later differs from it."""
    value = check(key, value)
    if file_value is not _UNSET and not key.startswith("privacy."):
        raise ValueError("file_value only applies to privacy settings")
    when = now or datetime.now(timezone.utc)
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError("now needs a time with a UTC offset")
    with writer_lock(home):
        items = _read(home)
        items[key] = {"value": value, "set_at": when.isoformat(timespec="seconds")}
        if file_value is not _UNSET:
            items[key]["file"] = None if file_value is None else sorted(set(file_value))
        _write(home, items)


def privacy_entry_stale(entry: dict[str, Any], in_file: Any) -> bool:
    """True if a privacy answer no longer stands. `in_file` is what config.toml lists for the kind now (None if unlisted).
    The stricter setting wins: an answer stands only while the file still says what it said when the answer was given, and
    an answer stored without the file's value stands only while the file says nothing about the kind."""
    if "file" in entry:
        return entry["file"] != (None if in_file is None else sorted(in_file))
    return in_file is not None


def drop_stale_privacy(home: Path, file_privacy: dict[str, Any]) -> None:
    """Delete the privacy answers that no longer stand, under the writer lock. Never raises: if the lock is busy or the
    home can't be written, the answers are still skipped by `config.load` and are deleted on a later load."""
    try:
        with writer_lock(home, timeout=2.0):
            items = _read(home)
            gone = [k for k, e in items.items() if k.startswith("privacy.") and privacy_entry_stale(e, file_privacy.get(k.split(".", 1)[1]))]
            for k in gone:
                del items[k]
            if gone:
                _write(home, items)
    except (OSError, Refused, ConfigError):
        pass


def clear_override(home: Path, key: str) -> bool:
    """Drop one override so `config.toml` applies again. False if there was none."""
    with writer_lock(home):
        items = _read(home)
        if key not in items:
            return False
        del items[key]
        _write(home, items)
        return True


def set_setting(home: Path, params: dict[str, Any]) -> str:
    """The handler body for the `set_setting` action: params `key` and `value`."""
    if not isinstance(params, dict) or set(params) != {"key", "value"}:
        raise Refused("A setting change needs exactly a key and a value.")
    if isinstance(params["key"], str) and params["key"].startswith("privacy."):
        # A privacy answer must carry what config.toml said when it was given; only the privacy question does that.
        raise Refused("A privacy setting can only be changed by answering a privacy question.")
    if isinstance(params["key"], str) and params["key"].startswith("voice."):
        # Turning voice notes on or off is a setup change: only the Sources page on this computer makes it, never an answer
        # (answers can come from a phone).
        raise Refused("Voice notes are turned on or off only on the Sources page, on this computer.")
    try:
        set_override(home, params["key"], params["value"])
    except ConfigError as e:
        raise Refused(str(e)) from None
    return "Setting changed."
