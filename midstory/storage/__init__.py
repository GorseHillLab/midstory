"""Storage interface: the only way notes are read and changed (CONTRACTS.md section 2).

`Storage` is the abstract base; `files.py` holds the v0.1 plain-file backend. A SQLite backend may follow.
Every method is a stub until the kernel is built.
"""

from __future__ import annotations

import abc
from typing import Any


class Storage(abc.ABC):
    """The six calls every backend provides. Types are named in CONTRACTS.md section 2."""

    @abc.abstractmethod
    def read(self, path: str) -> Any:
        """Return the text, SHA-256 and modified time of one note, or None if it is missing."""
        raise NotImplementedError

    @abc.abstractmethod
    def list(self, folder: str, glob: str) -> list[str]:
        """Return the notes under a folder that match a glob, sorted."""
        raise NotImplementedError

    @abc.abstractmethod
    def check(self, proposal: Any, policy: Any) -> Any:
        """Validate every op against the write policy and the notes as they are now. Returns a Plan; changes nothing."""
        raise NotImplementedError

    @abc.abstractmethod
    def apply(self, plan: Any, run_id: str) -> Any:
        """Apply a checked plan, all ops or none, under the home's lock. Returns a Change."""
        raise NotImplementedError

    @abc.abstractmethod
    def undo(self, run_id: str, force: bool = False) -> Any:
        """Restore every file a run touched to its exact prior bytes. Returns a Change."""
        raise NotImplementedError

    @abc.abstractmethod
    def history(self, n: int) -> list[Any]:
        """Return the newest n changes, newest first."""
        raise NotImplementedError
