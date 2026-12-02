"""Small file helpers shared by the feeds: atomic writes inside the home's feeds/ folder."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from midstory.errors import MidstoryError


class FeedError(MidstoryError):
    """A feed could not do its job. The message is one plain sentence and never contains a calendar link."""


def atomic_write_bytes(path: Path, data: bytes) -> bool:
    """Write `data` to `path` through a temporary file in the same folder. Returns False (touching nothing) if unchanged."""
    try:
        if path.is_file() and not path.is_symlink() and path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def atomic_write_text(path: Path, text: str) -> bool:
    return atomic_write_bytes(path, text.encode("utf-8"))
