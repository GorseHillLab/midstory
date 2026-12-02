"""Command-line entry point, the `midstory` command.

Every subcommand is a stub until its phase in ROADMAP.md is built: it reports "not built yet" on stderr and returns 2.
`main` returns the exit code; `--version` and `--help` exit through argparse, as usual.
"""

from __future__ import annotations

import argparse
import sys

from midstory import __version__

COMMANDS: dict[str, str] = {
    "init": "make a home folder with config, state, asks and logs",
    "doctor": "check the home, the notes root and the Claude Code install",
    "demo": "run the demo notes folder through the kernel",
    "undo": "undo the changes of one run",
    "schedule": "show or install the job timers",
    "hub": "start the Hub, the phone app",
    "privacy": "show what data may leave this computer, and to which models",
    "status": "show job state, recent runs and failures",
    "ask": "list or answer open asks",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="midstory",
        description="A local-first chief of staff for people who keep their notes in Markdown.",
    )
    parser.add_argument("--version", action="version", version=f"midstory {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")
    for name, help_text in COMMANDS.items():
        subparsers.add_parser(name, help=help_text, description=help_text)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    print(f"midstory {args.command}: not built yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
