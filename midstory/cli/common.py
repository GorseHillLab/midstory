"""Shared by the command groups: open a home, load its config and modules, and build the agent, the writer and the answer
handlers the same way everywhere."""

from __future__ import annotations

import os
import sys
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

    def feed_adapter(self):
        """The runner of the Wispr Flow fetcher (a `claude -p` run per call). Tests replace this."""
        import shutil

        from midstory.feeds.wispr import ClaudeFeedAdapter

        return ClaudeFeedAdapter(shutil.which("claude") or "claude")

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


def unit_dir(backend: str) -> Path:
    """Where the timer files go: ~/Library/LaunchAgents for launchd, the user's systemd folder otherwise (unused by cron)."""
    if backend == "launchd":
        return Path.home() / "Library" / "LaunchAgents"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def scheduler_args(home_path: Path, backend: str) -> dict:
    """The command, PATH and unit folder that `schedule install`, `uninstall`, `check` and `doctor` all use, so doctor checks
    exactly what install writes. `-I` (isolated mode) keeps a stray `json.py` or `calendar.py` in the person's folders from
    shadowing a standard module in a service that runs on its own."""
    return dict(home=home_path, command=[sys.executable, "-I", "-m", "midstory"], path_env=os.environ.get("PATH", ""),
                unit_dir=unit_dir(backend))
