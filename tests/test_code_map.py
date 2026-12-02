"""docs/design/code-map.md lists every source file of the release, and names only files that exist.

A new file under midstory/, modules/, tools/ or apps/apple/scripts/ (or a new non-test .swift file under apps/apple/) cannot be
added without a line in the map. Needs a git checkout (it asks git which files are tracked); skipped otherwise.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "docs" / "design" / "code-map.md"
PREFIXES = ("midstory/", "modules/", "tools/", "apps/", "tests/", "docs/", "demo/")


def tracked() -> list[str]:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (or no git): the code map is checked against `git ls-files`")
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def in_scope(path: str) -> bool:
    if path.startswith(("midstory/", "modules/", "tools/", "apps/apple/scripts/")):
        return True
    return path.startswith("apps/apple/") and path.endswith(".swift") and "/Tests/" not in path


def named_paths(text: str) -> set[str]:
    found = set()
    for token in re.findall(r"`([^`\s]+)`", text):
        if token.startswith(PREFIXES) and "<" not in token and "*" not in token:
            found.add(token)
    return found


def test_every_source_file_is_in_the_map():
    text = MAP.read_text(encoding="utf-8")
    named = named_paths(text)
    missing = [p for p in tracked() if in_scope(p) and p not in named]
    assert not missing, "add a line to docs/design/code-map.md for: " + ", ".join(missing)


def test_every_path_the_map_names_exists():
    named = named_paths(MAP.read_text(encoding="utf-8"))
    gone = sorted(p for p in named if not (ROOT / p.rstrip("/")).exists())
    assert not gone, "docs/design/code-map.md names files that do not exist: " + ", ".join(gone)


def test_the_map_marks_the_safety_files_and_lists_each_file_once():
    text = MAP.read_text(encoding="utf-8")
    assert "**(S)**" in text
    for path in ("midstory/writer.py", "midstory/storage/changes.py", "midstory/runner.py", "midstory/lookout/pairing.py"):
        line = next(line for line in text.splitlines() if f"`{path}`" in line)
        assert "**(S)**" in line, f"{path} should be marked (S)"
    listed = re.findall(r"^- `([^`]+)`", text, flags=re.M)
    assert len(listed) == len(set(listed)), "a file is listed twice in the code map"
