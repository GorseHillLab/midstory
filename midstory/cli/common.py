"""Shared by the command groups: open a home, load its config and modules, and build the agent, the writer and the answer
handlers the same way everywhere."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from midstory import actions, config as config_mod, data
from midstory.agents import ClaudeAdapter
from midstory.errors import MidstoryError
from midstory.manifest import Module, load_modules
from midstory.writer import Writer


class NoHome(MidstoryError):
    """There is no Midstory home at the given folder."""


@dataclass
class Home:
    path: Path
    config: config_mod.Config
    modules: dict[str, Module]

    def writer(self) -> Writer:
        return Writer(self.path)

    def adapter(self) -> ClaudeAdapter:
        return ClaudeAdapter(notes_root=self.config.notes_root, home=self.path)

    def handlers(self) -> dict:
        return actions.handlers(self.path, self.modules)


def module_folders(home: Path) -> list[Path]:
    """First-party modules, then the person's own modules in `<home>/modules/`; each a folder with a `module.toml`."""
    found: list[Path] = []
    for root in (data.modules_dir(), Path(home) / "modules"):
        if root.is_dir():
            found += sorted(p for p in root.iterdir() if (p / "module.toml").is_file() and not p.is_symlink())
    return found


def open_home(path: Path) -> Home:
    path = Path(path).expanduser()
    if not (path / "config.toml").is_file():
        raise NoHome(f"There is no Midstory home at {path}; make one with: midstory init {path}")
    cfg = config_mod.load(path)
    return Home(path, cfg, load_modules(module_folders(path)))
