"""docs/commands.md names every command: walk the real argparse tree and fail, naming what's missing.

A command counts as hidden (and is skipped) when its parent lists it without help text, or with `help=argparse.SUPPRESS`.
Hidden flags are not checked at all. Nothing here runs a command, touches the network or reads a home folder.
"""

import argparse
import re
from pathlib import Path

from midstory.cli import build_parser

PAGE = Path(__file__).resolve().parent.parent / "docs" / "commands.md"


def _command_paths(parser: argparse.ArgumentParser, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    paths: list[tuple[str, ...]] = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        visible = {a.dest for a in action._choices_actions if a.help is not argparse.SUPPRESS}
        for name, sub in action.choices.items():
            if name not in visible:  # hidden: no help text, or help=SUPPRESS
                continue
            paths.append(prefix + (name,))
            paths.extend(_command_paths(sub, prefix + (name,)))
    return paths


def test_the_walk_finds_commands():
    paths = _command_paths(build_parser())
    assert ("run",) in paths and ("ask", "answer") in paths and ("transcripts", "wispr", "sync") in paths


def test_every_command_is_in_the_commands_page():
    text = PAGE.read_text(encoding="utf-8")
    missing = []
    for path in _command_paths(build_parser()):
        full = " ".join(("midstory",) + path)
        if not re.search(rf"(?<![\w-]){re.escape(full)}(?![\w-])", text):
            missing.append(full)
    assert not missing, "docs/commands.md does not mention: " + ", ".join(missing)
