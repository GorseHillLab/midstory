"""Home config: the `config.toml` in the home folder (CONTRACTS.md sections 2, 3 and 4).

Holds the notes root, the writer's settings, the time zone, per-module switches and the data-kind tags on notes folders.
Also holds the `[models]` tier mapping, the `[privacy]` table (data kind -> where it may go; a kind not listed goes nowhere)
and the user's values for each module's settings.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from midstory.errors import ConfigError
from midstory import overrides as overrides_mod
from midstory.overrides import load_overrides

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

SCHEMA = "midstory.config/1"
TIERS = ("small", "medium", "large")
DEFAULT_MODELS = {"small": "haiku", "medium": "sonnet", "large": "opus"}
DESTINATIONS = ("claude", "local")
_KIND = re.compile(r"^[a-z0-9_]+$")
_QUIET = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


@dataclass(frozen=True)
class Config:
    notes_root: Path
    writer_enabled: bool = True
    quiet_hours: tuple[time, time] | None = None
    keep_days: int = 30
    zone: str = "UTC"
    modules: dict[str, bool] = field(default_factory=dict)
    folder_kinds: dict[str, tuple[str, ...]] = field(default_factory=dict)
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    privacy: dict[str, tuple[str, ...]] = field(default_factory=dict)
    module_values: dict[str, dict[str, Any]] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    overridden: tuple[str, ...] = ()
    privacy_file: dict[str, tuple[str, ...]] = field(default_factory=dict)  # [privacy] as the file says it, before answers
    privacy_dropped: tuple[str, ...] = ()  # privacy overrides not in force because config.toml was edited for that kind
    lookout_host: str = "127.0.0.1"
    lookout_port: int = 8765
    lookout_allowed_hosts: tuple[str, ...] = ()
    notify_private: bool = False  # [notify] private: pushes say only that something waits (off when the key is absent)
    voice_enabled: bool = False  # [voice] enabled: voice notes are accepted (off until the person turns it on)
    voice_tagged: bool = False  # voice is on, or was on once (state/voice-notes-tag): the folders voice writes to carry `voice_notes`
    voice_request_open: bool = False  # an open reword request came from a voice note (requests last 7 days)
    voice_answer_present: bool = False  # a closed ask holds a spoken reply's text (it is staged as `own_answers` until blanked)

    def model_for(self, tier: str) -> str:
        """The model name (for Claude Code's `--model`) behind a tier: small, medium or large."""
        if tier not in TIERS:
            raise ConfigError(f'"{tier}" is not a model tier; use small, medium or large.')
        return self.models.get(tier, DEFAULT_MODELS[tier])

    def allowed_destinations(self, kind: str) -> tuple[str, ...]:
        """Where data of this kind may go. A kind not listed in `[privacy]` may go nowhere (fail closed)."""
        return tuple(self.privacy.get(kind, ()))

    def module_settings(self, module_id: str) -> dict[str, Any]:
        """The user's own values for a module's settings (not yet typed; see `manifest.resolve_settings`)."""
        return dict(self.module_values.get(module_id, {}))

    def in_quiet_hours(self, now: datetime) -> bool:
        """True if `now` falls inside the quiet hours, read in the configured zone. A naive time is taken as zone time."""
        if self.quiet_hours is None:
            return False
        tz = ZoneInfo(self.zone)
        local = now.replace(tzinfo=tz) if now.tzinfo is None else now.astimezone(tz)
        t = local.time().replace(second=0, microsecond=0)
        start, end = self.quiet_hours
        if start < end:
            return start <= t < end
        return t >= start or t < end

    def module_enabled(self, module_id: str) -> bool:
        """The module's own on/off switch; a module not mentioned in config is on."""
        return self.modules.get(module_id, True)


VOICE_REPLY_FILE = "state/voice-reply-text"  # present while a closed ask may hold the text of a spoken reply; retention removes it when none is left
VOICE_TAG_FILE = "state/voice-notes-tag"  # made the first time voice notes are used; turning voice off leaves it (the text is in the notes)
VOICE_FOLDERS = ("Commitments", "Daily")  # the two folders voice notes can write to, as the typed notes allow today
VOICE_KIND = "voice_notes"


def _voice_request_open(home: Path) -> bool:
    """True if any open reword request was spoken. A small read of the request files; never raises."""
    folder = home / "requests" / "commitments"
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json") and not n.startswith("."))[:200]
    except OSError:
        return False
    for name in names:
        try:
            with open(folder / name, "rb") as fh:
                raw = json.loads(fh.read(64 * 1024).decode("utf-8"))
            if isinstance(raw, dict) and raw.get("source") == "voice":
                return True
        except (OSError, ValueError):
            continue
    return False


def _voice_answer_text_in_asks(home: Path) -> bool:
    """True if any closed ask holds the text of an answer that came by voice (`via` ends `+voice`). Scans `asks/done/`, so only
    the daily retention step calls it. Never raises."""
    folder = home / "asks" / "done"
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json") and not n.startswith(".")]
    except OSError:
        return False
    for name in names:
        try:
            raw = (folder / name).read_bytes()
            if b"+voice" not in raw:
                continue
            answer = json.loads(raw.decode("utf-8")).get("answer")
            if isinstance(answer, dict) and str(answer.get("via")).endswith("+voice") and answer.get("text"):
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def _voice_answer_present(home: Path) -> bool:
    """True if a spoken reply's text may still be kept: the marker file written when one is stored (it is removed once none is
    left). Checks one file, never the closed asks. Never raises."""
    try:
        return (home / VOICE_REPLY_FILE).is_file()
    except OSError:
        return False


def _table(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"In config.toml, [{name}] must be a table; fix it and try again.")
    return value


def _no_unknown(table: dict[str, Any], allowed: set[str], name: str) -> None:
    for key in table:
        if key not in allowed:
            raise ConfigError(f'In config.toml, [{name}] has an unknown key "{key}"; check the spelling or remove it.')


def _typed(table: dict[str, Any], key: str, kind: type, name: str, default: Any) -> Any:
    if key not in table:
        return default
    v = table[key]
    if not isinstance(v, kind) or (kind is int and isinstance(v, bool)):
        word = {bool: "true or false", int: "a whole number", str: "text"}[kind]
        raise ConfigError(f"In config.toml, {key} in [{name}] must be {word}; fix it and try again.")
    return v


def _parse_quiet(text: str) -> tuple[time, time]:
    m = _QUIET.match(text)
    if m:
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60 and (h1, m1) != (h2, m2):
            return time(h1, m1), time(h2, m2)
    raise ConfigError('In config.toml, quiet_hours must look like "22:00-07:00" with different start and end times.')


def load(home: Path) -> Config:
    """Read and check `<home>/config.toml`."""
    path = Path(home) / "config.toml"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError("There is no config.toml in the Midstory home folder; run `midstory init` first.") from None
    except OSError:
        raise ConfigError("config.toml could not be read; check that the file is readable.") from None
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        raise ConfigError("config.toml is not valid TOML; open it and fix the line that is wrong.") from None

    schema = data.get("schema")
    if schema != SCHEMA:
        raise ConfigError(f'config.toml must start with schema = "{SCHEMA}"; this version does not know {schema!r}.')

    notes = _table(data.get("notes", {}), "notes")
    _no_unknown(notes, {"root"}, "notes")
    if "root" not in notes:
        raise ConfigError('config.toml needs a [notes] table with root = "<your notes folder>".')
    root = Path(_typed(notes, "root", str, "notes", None)).expanduser()
    if not root.is_absolute():
        raise ConfigError("In config.toml, root in [notes] must be a full path (it may start with ~).")

    writer = _table(data.get("writer", {}), "writer")
    _no_unknown(writer, {"enabled", "quiet_hours", "keep_days"}, "writer")
    enabled = _typed(writer, "enabled", bool, "writer", True)
    keep_days = _typed(writer, "keep_days", int, "writer", 30)
    if keep_days < 1:
        raise ConfigError("In config.toml, keep_days in [writer] must be 1 or more.")
    quiet = writer.get("quiet_hours")
    if quiet is not None and not isinstance(quiet, str):
        raise ConfigError('In config.toml, quiet_hours must look like "22:00-07:00".')
    quiet_hours = _parse_quiet(quiet) if quiet is not None else None

    tm = _table(data.get("time", {}), "time")
    _no_unknown(tm, {"zone"}, "time")
    zone = _typed(tm, "zone", str, "time", "UTC")
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ConfigError(f'In config.toml, zone "{zone}" is not a known time zone name such as "Europe/London".') from None

    modules: dict[str, bool] = {}
    module_values: dict[str, dict[str, Any]] = {}
    for mid, mt in _table(data.get("modules", {}), "modules").items():
        mt = _table(mt, f"modules.{mid}")
        _no_unknown(mt, {"enabled", "settings"}, f"modules.{mid}")
        modules[mid] = _typed(mt, "enabled", bool, f"modules.{mid}", True)
        if "settings" in mt:
            module_values[mid] = dict(_table(mt["settings"], f"modules.{mid}.settings"))

    mdl = _table(data.get("models", {}), "models")
    _no_unknown(mdl, set(TIERS), "models")
    models = {t: _typed(mdl, t, str, "models", DEFAULT_MODELS[t]) for t in TIERS}
    for t, name in models.items():
        if not name.strip():
            raise ConfigError(f'In config.toml, {t} in [models] must be a model name such as "{DEFAULT_MODELS[t]}".')

    privacy: dict[str, tuple[str, ...]] = {}
    for kind, dests in _table(data.get("privacy", {}), "privacy").items():
        if not _KIND.match(kind):
            raise ConfigError(f'In config.toml, "{kind}" in [privacy] is not a data kind name; use lowercase letters, digits and _.')
        if not isinstance(dests, list) or not all(isinstance(d, str) for d in dests):
            raise ConfigError(f'In config.toml, {kind} in [privacy] must be a list such as ["claude"] or [].')
        for d in dests:
            if d not in DESTINATIONS:
                raise ConfigError(f'In config.toml, {kind} in [privacy] names "{d}"; the places are "claude" and "local".')
        privacy[kind] = tuple(dict.fromkeys(dests))

    folder_kinds: dict[str, tuple[str, ...]] = {}
    for folder, ft in _table(data.get("folders", {}), "folders").items():
        ft = _table(ft, f"folders.{folder}")
        _no_unknown(ft, {"kinds"}, f"folders.{folder}")
        kinds = ft.get("kinds", [])
        if not isinstance(kinds, list) or not all(isinstance(k, str) for k in kinds):
            raise ConfigError(f'In config.toml, kinds in [folders."{folder}"] must be a list of text values.')
        folder_kinds[folder] = tuple(kinds)

    if "hub" in data:
        raise ConfigError("In config.toml, the [hub] table was renamed: change [hub] to [lookout].")
    lookout = _table(data.get("lookout", {}), "lookout")
    _no_unknown(lookout, {"host", "port", "allowed_hosts"}, "lookout")
    lookout_host = _typed(lookout, "host", str, "lookout", "127.0.0.1").strip()
    if not lookout_host or any(c.isspace() for c in lookout_host):
        raise ConfigError('In config.toml, host in [lookout] must be an address such as "127.0.0.1".')
    lookout_port = _typed(lookout, "port", int, "lookout", 8765)
    if not 0 <= lookout_port <= 65535:
        raise ConfigError("In config.toml, port in [lookout] must be a number from 0 to 65535.")
    allowed = lookout.get("allowed_hosts", [])
    if not isinstance(allowed, list) or not all(isinstance(h, str) and h.strip() and not any(c.isspace() for c in h) for h in allowed):
        raise ConfigError('In config.toml, allowed_hosts in [lookout] must be a list of host names such as ["laptop.example.com"].')
    lookout_allowed = tuple(dict.fromkeys(h.strip() for h in allowed))

    notify = _table(data.get("notify", {}), "notify")
    _no_unknown(notify, {"private"}, "notify")
    notify_private = _typed(notify, "private", bool, "notify", False)

    voice = _table(data.get("voice", {}), "voice")
    _no_unknown(voice, {"enabled"}, "voice")
    voice_enabled = _typed(voice, "enabled", bool, "voice", False)

    privacy_file = dict(privacy)
    overridden = []
    dropped = []
    for key, entry in load_overrides(Path(home)).items():
        value = entry["value"]
        parts = key.split(".")
        if parts[0] == "privacy":
            # The stricter setting wins: an answer stands only while config.toml still says what it said then.
            # An answer stored without the file's value is stale whenever the file lists the kind.
            if overrides_mod.privacy_entry_stale(entry, privacy.get(parts[1])):
                dropped.append(key)
                continue
            privacy[parts[1]] = tuple(value)
        elif parts[0] == "writer":
            enabled = value
        elif parts[0] == "voice":
            voice_enabled = value
        elif parts[2] == "enabled":
            modules[parts[1]] = value
        else:
            module_values.setdefault(parts[1], {})[parts[3]] = value
        overridden.append(key)

    if dropped:
        overrides_mod.drop_stale_privacy(Path(home), privacy_file)

    known = {"schema", "notes", "writer", "time", "modules", "folders", "models", "privacy", "lookout", "notify", "voice"}
    return Config(
        notes_root=root,
        writer_enabled=enabled,
        quiet_hours=quiet_hours,
        keep_days=keep_days,
        zone=zone,
        modules=modules,
        models=models,
        privacy=privacy,
        module_values=module_values,
        folder_kinds=folder_kinds,
        extra={k: v for k, v in data.items() if k not in known},
        overridden=tuple(overridden),
        privacy_file=privacy_file,
        privacy_dropped=tuple(dropped),
        lookout_host=lookout_host,
        lookout_port=lookout_port,
        lookout_allowed_hosts=lookout_allowed,
        notify_private=notify_private,
        voice_enabled=voice_enabled,
        voice_tagged=voice_enabled or (Path(home) / VOICE_TAG_FILE).is_file(),
        voice_request_open=_voice_request_open(Path(home)),
        voice_answer_present=_voice_answer_present(Path(home)),
    )


# ------------------------------------------------------------------ the [wispr] table (checked like [audio], when the Wispr step runs)

WISPR_KEYS = ("every_minutes", "lookback_days", "max_meetings_per_sync", "max_usd_per_day")
WISPR_MIN_EVERY_MINUTES = 30


def _wispr_number(table: dict[str, Any], key: str, default: float, low: float, high: float, whole: bool) -> float:
    v = table.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int if whole else (int, float)):
        word = "a whole number" if whole else "a number"
        raise ConfigError(f"In config.toml, {key} in [wispr] must be {word}; fix it and try again.")
    if not low <= v <= high:
        raise ConfigError(f"In config.toml, {key} in [wispr] must be between {low:g} and {high:g}; fix it and try again.")
    return v


def wispr_settings(cfg: Config) -> dict[str, Any]:
    """The `[wispr]` limits with defaults filled in. Read lazily, so a typo stops the Wispr step and not opening the home."""
    table = cfg.extra.get("wispr", {})
    if not isinstance(table, dict):
        raise ConfigError("In config.toml, [wispr] must be a table; fix it and try again.")
    _no_unknown(table, set(WISPR_KEYS), "wispr")
    return {
        "every_minutes": _wispr_number(table, "every_minutes", 120, WISPR_MIN_EVERY_MINUTES, 10080, True),
        "lookback_days": _wispr_number(table, "lookback_days", 3, 1, 30, False),
        "max_meetings_per_sync": _wispr_number(table, "max_meetings_per_sync", 5, 1, 50, True),
        "max_usd_per_day": _wispr_number(table, "max_usd_per_day", 1.0, 0.01, 100, False),
    }
