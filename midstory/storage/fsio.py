"""Small durable-file helpers shared by the storage backend and the home files: fsync a folder, write a file atomically."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


def fsync_dir(path: Path) -> None:
    """Flush a folder's entries to disk. A file system that can't do it is not an error."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_new(path: Path, data: bytes, mode: int = 0o666) -> None:
    """Create `path` exclusively (never replacing a file), write, flush and fsync it."""
    fd = os.open(path, _FLAGS, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def write_atomic(path: Path, data: bytes, mode: int = 0o644) -> None:
    """Write `path` through a temporary file in the same folder and a rename, then fsync the folder."""
    tmp = path.parent / f".tmp-{secrets.token_hex(4)}"
    try:
        write_new(tmp, data, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    fsync_dir(path.parent)
