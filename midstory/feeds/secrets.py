"""Calendar links are passwords: they live in `secrets/calendar.urls` in the home, private to the owner.

A link is never printed, logged or put in an error message; people and messages refer to "calendar link 1", "calendar link 2".
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from midstory.feeds.files import FeedError

RELATIVE = "secrets/calendar.urls"


def _file(home: Path) -> Path:
    return Path(home) / "secrets" / "calendar.urls"


def _check_private(path: Path) -> None:
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise FeedError(f"{RELATIVE} must be a plain file, not a link or a folder; replace it with a regular file.")
    if info.st_mode & 0o077:
        raise FeedError(f"{RELATIVE} can be read by other users; run: chmod 600 {RELATIVE} (inside your Midstory home).")


def read_calendar_urls(home: Path) -> list[str]:
    """The saved calendar links, in order. No file means no links. A file others can read is refused."""
    path = _file(home)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return []
    _check_private(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise FeedError(f"{RELATIVE} could not be opened; check that it is a plain file you own.") from None
    with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read(1_000_000)
    urls = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            urls.append(line)
    return urls


def add_calendar_url(home: Path, url: str) -> None:
    """Save a link, creating `secrets/` (700) and the file (600) if missing. Adding a link already saved changes nothing."""
    url = url.strip()
    if not url or any(c.isspace() for c in url) or not url.lower().startswith(("https://", "webcal://")):
        raise FeedError("A calendar link must be one address starting with https:// or webcal://.")
    if "@" in url.split("://", 1)[1].split("/", 1)[0].split("?", 1)[0]:
        raise FeedError("A calendar link can't hold a user name or password (user@). Use the private address the calendar app gives you.")
    folder = Path(home) / "secrets"
    if not folder.exists():
        folder.mkdir(parents=True)
        os.chmod(folder, 0o700)
    path = _file(home)
    if os.path.lexists(path):
        existing = read_calendar_urls(home)
        if url in existing:
            return
        text = path.read_text(encoding="utf-8", errors="replace")
        prefix = "" if (not text or text.endswith("\n")) else "\n"
    else:
        prefix = ""
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(prefix + url + "\n")
        handle.flush()
        os.fsync(handle.fileno())
