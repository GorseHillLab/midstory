"""Shared by the command groups: open a home, load its config and modules, and build the agent, the writer and the answer
handlers the same way everywhere."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from midstory import actions, config as config_mod, data, devlog, scheduler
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
    path = scheduler.resolve_home(path)
    if not (path / "config.toml").is_file():
        raise NoHome(f"There is no Midstory home at {path}; make one with: midstory init {path}")
    cfg = config_mod.load(path)
    return Home(path, cfg, load_modules(module_folders(path)))


def unit_dir(backend: str) -> Path:
    """Where the timer files go: ~/Library/LaunchAgents for launchd, the user's systemd folder otherwise (unused by cron)."""
    if backend == "launchd":
        return Path.home() / "Library" / "LaunchAgents"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def scheduler_args(home_path: Path, backend: str, installed: bool = False) -> dict:
    """The command, PATH and unit folder that `schedule install` and `uninstall` use. With `installed`, `check` and `doctor`
    compare the units with the record `install` left (`state/service.json`), not with this caller's own interpreter and PATH, so
    a terminal does not report drift on a home the Mac app installed. Without a record they use this caller's, as install does. `-I` (isolated mode) keeps a stray `json.py` or `calendar.py` in the person's folders from
    shadowing a standard module in a service that runs on its own."""
    home_path = scheduler.resolve_home(home_path)
    command, path_env = [sys.executable, "-I", "-m", "midstory"], os.environ.get("PATH", "")
    if sys.flags.dont_write_bytecode:  # carry the installer's `-B` into the services, so they don't write .pyc files either
        command.insert(2, "-B")
    record = scheduler.read_service(home_path) if installed else None
    dev = devlog.env_on()  # a unit carries MIDSTORY_DEV=1 only when dev mode was on when it was installed
    if record is not None:
        # A record that says dev is drift once dev mode is off again (a release install is how the units are refreshed).
        command, path_env, dev = list(record["command"]), record["path"], bool(record.get("dev")) and dev
    extra = dict(verify_interpreter=True) if installed else {}  # only `check` takes it; `installed` is for checking
    return dict(home=home_path, command=command, path_env=path_env, unit_dir=unit_dir(backend), dev=dev, **extra)
