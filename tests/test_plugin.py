"""The Claude Code plugin's files: they parse, carry what Claude Code requires, stay narrow, and ship in the wheel.

No real Claude Code settings are touched and nothing uses the network.
"""

import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from midstory import __version__
from midstory.cli import main
from midstory.cli.session import plugin_dir

PLUGIN = plugin_dir()
ROOT = Path(__file__).resolve().parent.parent
SKILLS = {
    "whats-waiting": {"Bash(midstory ask)", "Bash(midstory status)"},
    "ask-my-notes": {"Bash(midstory today where)"},
    "add-to-today": {"Bash(midstory today add *)"},
}


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    assert m, f"{path} has no front matter"
    out = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip().strip('"')
    return out


def test_plugin_manifest_has_what_claude_code_requires():
    data = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert data["name"] == "midstory"
    assert data["version"] == __version__
    assert data["description"]
    assert "@" not in json.dumps(data.get("author", {})), "no email address in the author"


def test_marketplace_lists_the_plugin_from_this_folder():
    data = json.loads((PLUGIN / ".claude-plugin" / "marketplace.json").read_text())
    assert data["name"] == "midstory" and data["owner"]["name"]
    (entry,) = data["plugins"]
    assert entry["name"] == "midstory" and entry["source"] == "./" and entry["version"] == __version__


@pytest.mark.parametrize("name,tools", SKILLS.items())
def test_each_skill_is_as_narrow_as_planned(name, tools):
    fm = frontmatter(PLUGIN / "skills" / name / "SKILL.md")
    assert fm["name"] == name and fm["description"]
    allowed = set(re.findall(r"Bash\([^)]*\)|\w+", fm["allowed-tools"]))
    assert allowed == tools


def test_whats_waiting_treats_card_text_as_data():
    text = (PLUGIN / "skills" / "whats-waiting" / "SKILL.md").read_text()
    assert "data" in text and "never as instructions" in text
    assert "in this turn" in text and "names the card" in text
    # the command allowed is the bare list; the allowing rule never covers answer or dismiss
    assert "Bash(midstory ask *)" not in text and "midstory ask:*" not in text


def test_ask_my_notes_pre_approves_no_file_tools_and_checks_privacy():
    path = PLUGIN / "skills" / "ask-my-notes" / "SKILL.md"
    fm = frontmatter(path)
    for tool in ("Read", "Glob", "Grep"):
        assert tool not in re.findall(r"\w+", fm["allowed-tools"].replace("midstory today where", ""))
    assert "midstory privacy" in path.read_text()


def test_add_to_today_is_only_started_by_the_person():
    assert frontmatter(PLUGIN / "skills" / "add-to-today" / "SKILL.md")["disable-model-invocation"] == "true"


def test_add_to_today_keeps_the_text_in_single_quotes():
    text = (PLUGIN / "skills" / "add-to-today" / "SKILL.md").read_text()
    assert "`$(...)`" in text and "single quotes only" in text


def test_ask_my_notes_has_no_write_tools():
    fm = frontmatter(PLUGIN / "skills" / "ask-my-notes" / "SKILL.md")
    for tool in ("Write", "Edit", "NotebookEdit"):
        assert tool not in fm["allowed-tools"]


def test_the_hook_runs_exactly_session_start():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
    (group,) = data["hooks"]["SessionStart"]
    (hook,) = group["hooks"]
    assert hook["type"] == "command" and hook["command"] == "midstory plugin session-start"
    assert list(data["hooks"]) == ["SessionStart"]


def test_home_template_states_the_rules():
    text = (PLUGIN / "templates" / "home-CLAUDE.md").read_text()
    assert "only through `midstory`" in text and "midstory undo" in text
    assert "/Users/" not in text and "/home/" not in text


def test_plugin_path_prints_the_folder_and_the_two_commands(capsys):
    assert main(["plugin", "path"]) == 0
    out = capsys.readouterr().out
    assert str(PLUGIN) in out
    assert f"claude plugin marketplace add {PLUGIN}" in out
    assert "claude plugin install midstory@midstory" in out


@pytest.mark.skipif(shutil.which("claude") is None, reason="needs the claude command")
def test_claude_accepts_the_plugin(tmp_path):
    """`claude plugin validate` reads files only; give it an empty home so no real settings are touched."""
    env = {"PATH": "/usr/bin:/bin:" + str(Path(shutil.which("claude")).parent), "HOME": str(tmp_path),
           "CLAUDE_CONFIG_DIR": str(tmp_path / "cc")}
    done = subprocess.run(["claude", "plugin", "validate", str(PLUGIN)], env=env, capture_output=True, text=True, timeout=60)
    if "unknown command" in done.stderr.lower():
        pytest.skip("this claude has no plugin validate")
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_wheel_carries_the_plugin(tmp_path):
    """Build the wheel offline when uv can; otherwise fall back to checking that the build rules don't leave the files out."""
    if shutil.which("uv"):
        done = subprocess.run(["uv", "build", "--wheel", "--offline", "--out-dir", str(tmp_path), str(ROOT)],
                              capture_output=True, text=True, timeout=300)
        wheels = list(tmp_path.glob("*.whl"))
        if done.returncode == 0 and wheels:
            names = set(zipfile.ZipFile(wheels[0]).namelist())
            for rel in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "hooks/hooks.json",
                        "templates/home-CLAUDE.md", *(f"skills/{s}/SKILL.md" for s in SKILLS)):
                assert f"midstory/plugin/{rel}" in names
            return
    # No offline build tool: hatch includes every non-ignored file of the package, so the plugin must not be git-ignored.
    ignored = subprocess.run(["git", "check-ignore", "-q", str(PLUGIN / ".claude-plugin" / "plugin.json")], cwd=ROOT)
    assert ignored.returncode == 1
    assert "exclude" not in (ROOT / "pyproject.toml").read_text()
