"""Write policy: the folders and ops a module may write, from its manifest's `[writes]` table (CONTRACTS.md section 4).

There is no on/off flag here. The module's kill switch is checked by the runner's gate and by `apply`, not by the policy.
"""

from __future__ import annotations

from dataclasses import dataclass

from midstory.errors import ConfigError
from midstory.names import fold

OPS = ("create", "append", "replace")


@dataclass(frozen=True)
class WritePolicy:
    module_id: str
    # (folded folder segments, folder as declared, allowed ops); never the notes root.
    folders: tuple[tuple[tuple[str, ...], str, frozenset[str]], ...]

    @classmethod
    def from_writes(cls, module_id: str, writes: dict[str, list[str]]) -> "WritePolicy":
        if not isinstance(writes, dict):
            raise ConfigError(f"Module {module_id}: [writes] must be a table of folders and ops.")
        seen: dict[tuple[str, ...], str] = {}
        out = []
        for folder, ops in writes.items():
            where = f'Module {module_id}: the [writes] folder "{folder}"'
            if not isinstance(folder, str) or folder in ("", ".", "/"):
                raise ConfigError(f"Module {module_id}: [writes] cannot name the notes folder itself; name a folder inside it.")
            if "\\" in folder or folder.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in folder):
                raise ConfigError(f"{where} must be a relative folder name separated by /.")
            segs = folder.split("/")
            for seg in segs:
                if seg == "" or seg == "." or seg == "..":
                    raise ConfigError(f"{where} must not have empty, . or .. parts.")
                if seg.startswith("."):
                    raise ConfigError(f"{where} must not have a part starting with a dot.")
            if not isinstance(ops, list) or not ops or not all(isinstance(o, str) and o in OPS for o in ops):
                raise ConfigError(f"{where} must list one or more of create, append and replace.")
            key = tuple(fold(s) for s in segs)
            if key in seen:
                raise ConfigError(f'{where} is the same folder as "{seen[key]}"; list it once.')
            seen[key] = folder
            out.append((key, folder, frozenset(ops)))
        return cls(module_id, tuple(out))

    def _deepest(self, path: str) -> frozenset[str] | None:
        """The ops of the deepest declared folder that covers `path` (whole segments, recursive), or None."""
        parts = path.split("/")
        dirs = tuple(fold(s) for s in parts[:-1])  # the file name itself never counts as a folder
        best: tuple[int, frozenset[str]] | None = None
        for key, _folder, ops in self.folders:
            if len(key) <= len(dirs) and dirs[: len(key)] == key and (best is None or len(key) > best[0]):
                best = (len(key), ops)
        return best[1] if best else None

    def covers(self, path: str) -> bool:
        """True if some declared folder covers the path."""
        return self._deepest(path) is not None

    def allows(self, path: str, op: str) -> bool:
        """True if the deepest declared folder covering `path` allows `op`."""
        ops = self._deepest(path)
        return ops is not None and op in ops
