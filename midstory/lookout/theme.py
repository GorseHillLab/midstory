"""The Lookout's colour theme: one setting for the whole Lookout, kept in `<home>/state/theme.json` as `{"theme": "<name>"}`.

"system" follows the device's light or dark setting. The others are the organizer look's named themes (docs/design/look.md,
"Colour and themes"). A missing, oversized, unreadable or tampered file means "system", never an error page; only a name from
`THEMES` is ever written or returned, so nothing a file says can reach a page or a style sheet.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path

from midstory.storage.fsio import write_atomic

THEMES = ("system", "classic", "backlight", "paper", "night", "amber")
DEFAULT = "system"
LABELS = {
    "system": "Match the system", "classic": "Classic", "backlight": "Backlight", "paper": "Paper", "night": "Night",
    "amber": "Amber",
}
_MAX_BYTES = 1024
_lock = threading.Lock()


def _file(home: Path) -> Path:
    return Path(home) / "state" / "theme.json"


def _read_file(path: Path) -> bytes:
    """The file's bytes through one open: never a symlink, never blocking on a pipe, only a regular file, at most the limit."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(_MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > _MAX_BYTES:
        raise ValueError("too large")
    return data


def load(home: Path) -> str:
    """The saved theme name, or "system" for anything missing, unreadable, oversized, not JSON, or not a known name."""
    try:
        data = json.loads(_read_file(_file(home)))
    except (OSError, ValueError, RecursionError):
        return DEFAULT
    name = data.get("theme") if isinstance(data, dict) else None
    return name if isinstance(name, str) and name in THEMES else DEFAULT


def save(home: Path, name: str) -> None:
    """Keep `name` as the theme. A name not in `THEMES` raises `ValueError` and writes nothing."""
    if not isinstance(name, str) or name not in THEMES:
        raise ValueError("not a theme")
    with _lock:
        folder = Path(home) / "state"
        folder.mkdir(parents=True, exist_ok=True)
        write_atomic(_file(home), (json.dumps({"theme": name}) + "\n").encode("utf-8"), 0o600)
