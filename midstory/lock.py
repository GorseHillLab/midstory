"""The writer lock (CONTRACTS.md sections 2 and 5): one OS file lock in the home, `writer.lock`.

Every change to notes and every answer to an ask happens while holding it. A second holder waits up to 60 seconds, then gives
up with a plain sentence. The lock is re-entrant within one thread, so code that holds it (answering an ask) can call code that
takes it again (applying the change the ask approved) without waiting on itself. Other threads and other processes wait.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import threading
import time
from pathlib import Path
from typing import Iterator

from midstory.errors import Refused

LOCK_NAME = "writer.lock"
WAIT_SECONDS = 60.0

_held = threading.local()


def _depths() -> dict[str, int]:
    if not hasattr(_held, "depths"):
        _held.depths = {}
    return _held.depths


@contextlib.contextmanager
def writer_lock(home: Path, timeout: float = WAIT_SECONDS, poll: float = 0.05) -> Iterator[None]:
    """Hold the home's writer lock for the duration of the `with` block."""
    home = Path(home)
    if not home.is_dir():
        raise Refused(f"The Midstory home folder {home.name!r} doesn't exist; run midstory init first.")
    key = os.path.realpath(home)
    depths = _depths()
    if depths.get(key, 0) > 0:
        depths[key] += 1
        try:
            yield
        finally:
            depths[key] -= 1
        return

    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(os.path.join(key, LOCK_NAME), flags, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Refused("Another Midstory writer is busy; try again in a minute.") from None
                time.sleep(poll)
        depths[key] = 1
        try:
            yield
        finally:
            depths.pop(key, None)
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
