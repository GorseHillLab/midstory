"""Plain-file storage backend: the v0.1 backend for the storage interface (CONTRACTS.md section 2).

Stub: every method raises NotImplementedError until the kernel is built.
"""

from __future__ import annotations

from typing import Any

from midstory.storage import Storage


class FileStorage(Storage):
    """Notes as plain Markdown files under the notes root."""

    def read(self, path: str) -> Any:
        raise NotImplementedError

    def list(self, folder: str, glob: str) -> list[str]:
        raise NotImplementedError

    def check(self, proposal: Any, policy: Any) -> Any:
        raise NotImplementedError

    def apply(self, plan: Any, run_id: str) -> Any:
        raise NotImplementedError

    def undo(self, run_id: str, force: bool = False) -> Any:
        raise NotImplementedError

    def history(self, n: int) -> list[Any]:
        raise NotImplementedError
