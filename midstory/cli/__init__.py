"""The `midstory` command.

Each group of commands lives in its own module here and adds its subcommands with `register(subparsers)`. A group module
that doesn't exist yet is skipped, and every planned command that no group has registered is a stub that says "not built
yet" on stderr and returns 2, so the command list is complete from the start.

A subcommand's handler is `args.func(args) -> int`. Every subcommand takes `--home` (through `home_parent()`); without it
the home is `$MIDSTORY_HOME`, else `~/midstory-home`. A `MidstoryError` from a handler is printed as one plain sentence and
the exit code is 1.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

from midstory import __version__
from midstory.errors import MidstoryError

# Group modules under midstory.cli, in help order. Missing ones are skipped.
GROUPS = ("setup", "jobs", "decisions", "background", "session", "report", "dev")

PLANNED: dict[str, str] = {
    "init": "make a home folder with config, state, asks and logs",
    "doctor": "check the home, the notes root and the Claude Code install",
    "demo": "run the demo notes folder through the kernel",
    "undo": "undo the changes of one run",
    "run": "run one job now",
    "status": "show job state, recent runs and failures",
    "ask": "list or answer open asks",
    "privacy": "show what data may leave this computer, and to which models",
    "schedule": "show or install the job timers",
    "tick": "run what is due now (the timers call this every minute)",
    "calendar": "add a private calendar link or refresh the calendar",
    "transcripts": "choose the transcripts folder or sync it now",
    "lookout": "start the Lookout, the phone app",
    "setup": "set Midstory up from your browser (no terminal needed after this)",
    "today": "add to today's daily note, or find it",
    "plugin": "the Claude Code plugin",
    "report": "write a problem report that is safe to send",
}


def default_home() -> Path:
    env = os.environ.get("MIDSTORY_HOME")
    return Path(env).expanduser() if env else Path.home() / "midstory-home"


def home_parent() -> argparse.ArgumentParser:
    """A parent parser that gives a subcommand the `--home` option."""
    parent = argparse.ArgumentParser(add_help=False)
    # SUPPRESS: a nested subcommand's own --home must not reset one given earlier on the line (`ask --home X answer ...`).
    parent.add_argument("--home", type=Path, default=argparse.SUPPRESS, help="the home folder (default: $MIDSTORY_HOME or ~/midstory-home)")
    return parent


def _stub(args: argparse.Namespace) -> int:
    print(f"midstory {args.command}: not built yet", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="midstory",
        description="A local-first chief of staff for people who keep their notes in Markdown.",
        epilog="To make a job run now: midstory run JOB (JOB is module.job, for example meeting-notes.daily). "
               "Add --dry-run to see what it would change and change nothing.",
    )
    parser.add_argument("--version", action="version", version=f"midstory {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")
    for group in GROUPS:
        try:
            module = importlib.import_module(f"midstory.cli.{group}")
        except ModuleNotFoundError as exc:
            if exc.name != f"midstory.cli.{group}":
                raise
            continue
        module.register(subparsers)
    for name, help_text in PLANNED.items():
        if name not in subparsers.choices:
            stub = subparsers.add_parser(name, help=help_text, description=help_text, parents=[home_parent()])
            stub.set_defaults(func=_stub, stub=True)
    return parser


def is_stub(name: str) -> bool:
    sub = build_parser()._subparsers._group_actions[0].choices[name]  # type: ignore[union-attr]
    return bool(sub.get_default("stub"))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    if getattr(args, "home", None) is None:
        args.home = default_home()
    from midstory import scheduler

    args.home = scheduler.resolve_home(args.home)  # one spelling of the home everywhere (symlinks followed)
    try:
        return int(args.func(args) or 0)
    except MidstoryError as exc:
        print(f"midstory {args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
