"""The user docs: every command shown parses, every relative link points at a file, and no path from anyone's machine."""

import re
import shlex
from pathlib import Path

import pytest

from midstory.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))
FENCE = re.compile(r"^\s*```[a-z]*\s*$")
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


def _code_blocks(text: str) -> list[list[str]]:
    blocks, current, inside = [], [], False
    for line in text.splitlines():
        if FENCE.match(line):
            if inside:
                blocks.append(current)
                current = []
            inside = not inside
        elif inside:
            current.append(line)
    return blocks


def _midstory_commands(page: Path) -> list[str]:
    found = []
    for block in _code_blocks(page.read_text(encoding="utf-8")):
        for line in block:
            line = line.split("#", 1)[0] if re.search(r"\s#\s", line) else line  # a trailing shell comment
            tail = line.split("|")[-1].strip()
            if tail.startswith("midstory ") or tail == "midstory":
                found.append(tail)
    return found


COMMANDS = [(p.name, c) for p in PAGES for c in _midstory_commands(p)]


def test_pages_exist():
    names = {p.name for p in PAGES}
    assert {"README.md", "install.md", "first-hour.md", "safety.md", "privacy.md", "writing-a-module.md"} <= names
    assert COMMANDS


@pytest.mark.parametrize("page,command", COMMANDS, ids=[f"{p}: {c}" for p, c in COMMANDS])
def test_command_parses(page, command, capsys):
    argv = shlex.split(command)[1:]
    if argv in (["--version"], ["--help"]):  # these print and exit by design
        return
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        raise AssertionError(f"{page}: `{command}` does not parse: {capsys.readouterr().err.strip()}") from exc
    assert callable(getattr(args, "func", None)), f"{page}: `{command}` names no command"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_relative_links_exist(page):
    for target in LINK.findall(page.read_text(encoding="utf-8")):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
            continue
        path = target.split("#", 1)[0]
        if not (page.parent / path).resolve().is_relative_to(ROOT):
            # Only a link to the repository's own GitHub pages may climb out of the repo: GitHub resolves it from the file's
            # address (/<owner>/<repo>/blob/main/<folders>/<file>), so it must climb its folders plus two, exactly.
            climb = "../" * (len(page.relative_to(ROOT).parts) - 1 + 2)
            rest = path[len(climb):] if path.startswith(climb) else ""
            assert not rest.startswith("../") and re.fullmatch(r"(releases|issues|security)(/[a-z0-9/-]*)?", rest), \
                f"{page.name}: the link {target} climbs out of the repository but is not one of its GitHub pages"
            continue
        assert (page.parent / path).exists(), f"{page.name}: the link {target} points at a file that does not exist"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_no_machine_paths(page):
    text = page.read_text(encoding="utf-8")
    assert "/Users/" not in text and "/home/" not in text
