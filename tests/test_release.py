"""tools/release.py: bump, changelog and the wheel check. Temporary git repositories, a fake uv, no network."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parent.parent / "tools" / "release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=Pat Example", "-c", "user.email=pat@example.com", *args],
                   cwd=root, check=True, capture_output=True)


def commit(root, subject):
    git(root, "commit", "--allow-empty", "-m", subject)


PBXPROJ = """// !$*UTF8*$!
{
\tobjects = {
\t\tAAA /* Debug */ = {
\t\t\tbuildSettings = {
\t\t\t\tCURRENT_PROJECT_VERSION = 4;
\t\t\t\tMARKETING_VERSION = 0.1.0;
\t\t\t\tPRODUCT_NAME = "Example";
\t\t\t};
\t\t};
\t\tBBB /* Release */ = {
\t\t\tbuildSettings = {
\t\t\t\tCURRENT_PROJECT_VERSION = 4;
\t\t\t\tMARKETING_VERSION = 0.1.0;
\t\t\t\tSWIFT_VERSION = 5.0;
\t\t\t};
\t\t};
\t};
}
"""


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    plugin = root / "midstory" / "plugin" / ".claude-plugin"
    plugin.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname = "midstory"\nversion = "0.1.0"\n')
    (root / "midstory" / "__init__.py").write_text('"""Doc."""\n\n__version__ = "0.1.0"\n')
    (plugin / "plugin.json").write_text(json.dumps({"name": "midstory", "version": "0.1.0"}, indent=2) + "\n")
    (plugin / "marketplace.json").write_text(json.dumps({"plugins": [{"name": "midstory", "version": "0.1.0"}]}, indent=2) + "\n")
    xcode = root / release.PBXPROJ
    xcode.parent.mkdir(parents=True)
    xcode.write_text(PBXPROJ)
    git(root, "init", "-q")
    git(root, "add", "-A")
    commit(root, "Start the project")
    return root


def test_bump_changes_all_four(repo):
    release.bump(repo, "0.2.0", out=lambda *_: None)
    versions = release.read_versions(repo)
    assert len(versions) == 4 and set(versions.values()) == {"0.2.0"}
    assert json.loads((repo / "midstory/plugin/.claude-plugin/plugin.json").read_text())["version"] == "0.2.0"
    assert 'name = "midstory"' in (repo / "pyproject.toml").read_text()


def test_bump_sets_the_xcode_version_and_raises_the_build_number(repo):
    lines = []
    release.bump(repo, "0.2.0", out=lines.append)
    text = (repo / release.PBXPROJ).read_text()
    assert text == PBXPROJ.replace("MARKETING_VERSION = 0.1.0;", "MARKETING_VERSION = 0.2.0;").replace(
        "CURRENT_PROJECT_VERSION = 4;", "CURRENT_PROJECT_VERSION = 5;")
    assert text.count("MARKETING_VERSION = 0.2.0;") == 2 and "SWIFT_VERSION = 5.0;" in text
    assert any("build number only goes up" in l for l in lines)
    assert release.check_xcode(repo, "0.2.0") == 5


def test_bump_builds_one_above_the_highest_build_number(repo):
    p = repo / release.PBXPROJ
    p.write_text(PBXPROJ.replace("CURRENT_PROJECT_VERSION = 4;", "CURRENT_PROJECT_VERSION = 7;", 1))
    git(repo, "commit", "-qam", "Uneven builds")
    release.bump(repo, "0.2.0", out=lambda *_: None)
    assert release.check_xcode(repo, "0.2.0") == 8


def test_check_xcode_catches_a_mismatch(repo):
    p = repo / release.PBXPROJ
    p.write_text(PBXPROJ.replace("MARKETING_VERSION = 0.1.0;", "MARKETING_VERSION = 0.0.9;", 1))
    with pytest.raises(release.ReleaseError, match="MARKETING_VERSION"):
        release.check_xcode(repo, "0.1.0")
    p.write_text(PBXPROJ.replace("CURRENT_PROJECT_VERSION = 4;", "CURRENT_PROJECT_VERSION = 3;", 1))
    with pytest.raises(release.ReleaseError, match="CURRENT_PROJECT_VERSION"):
        release.check_xcode(repo, "0.1.0")


def test_bump_refuses_a_project_without_the_keys_and_changes_nothing(repo):
    p = repo / release.PBXPROJ
    p.write_text("// empty project\n")
    git(repo, "commit", "-qam", "Strip")
    with pytest.raises(release.ReleaseError, match="no MARKETING_VERSION"):
        release.bump(repo, "0.2.0", out=lambda *_: None)
    assert set(release.read_versions(repo).values()) == {"0.1.0"}
    assert p.read_text() == "// empty project\n"


def test_bump_check_changes_nothing(repo):
    lines = []
    release.bump(repo, "0.2.0", dry=True, out=lines.append)
    assert len(lines) == 5 and set(release.read_versions(repo).values()) == {"0.1.0"}
    assert (repo / release.PBXPROJ).read_text() == PBXPROJ
    assert any("CURRENT_PROJECT_VERSION 4 -> 5" in l for l in lines)


@pytest.mark.parametrize("bad", ["0.1.0", "0.0.9", "1.2", "v1.0.0", "1.0.0-rc1"])
def test_bump_refuses_a_version_that_is_not_newer_or_not_a_version(repo, bad):
    with pytest.raises(release.ReleaseError):
        release.bump(repo, bad)
    assert set(release.read_versions(repo).values()) == {"0.1.0"}


def test_bump_refuses_a_dirty_tree(repo):
    (repo / "stray.txt").write_text("x")
    with pytest.raises(release.ReleaseError, match="not clean"):
        release.bump(repo, "0.2.0")
    assert set(release.read_versions(repo).values()) == {"0.1.0"}


def test_bump_refuses_places_that_disagree(repo):
    p = repo / "midstory" / "__init__.py"
    p.write_text(p.read_text().replace("0.1.0", "0.1.1"))
    git(repo, "commit", "-qam", "Drift")
    with pytest.raises(release.ReleaseError, match="disagree"):
        release.bump(repo, "0.3.0")
    assert "0.1.1" in p.read_text()


def test_changelog_groups_subjects_since_the_last_tag(repo):
    commit(repo, "Add the old thing")
    git(repo, "tag", "v0.1.0")
    commit(repo, "Add a new thing")
    commit(repo, "Fix a crash")
    commit(repo, "Rename a file")
    commit(repo, "Tidy up")
    release.changelog(repo, "0.2.0", today="2030-01-02", out=lambda *_: None)
    text = (repo / "CHANGELOG.md").read_text()
    assert "## 0.2.0 - 2030-01-02" in text
    assert text.index("### Added") < text.index("### Changed") < text.index("### Fixed") < text.index("### Other")
    assert "- Add a new thing" in text and "- Fix a crash" in text and "- Rename a file" in text and "- Tidy up" in text
    assert "old thing" not in text and "Start the project" not in text


def test_changelog_without_a_tag_starts_at_the_first_commit_and_keeps_unreleased_on_top(repo):
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\nWords.\n")
    release.changelog(repo, "0.1.0", today="2030-01-02", out=lambda *_: None)
    text = (repo / "CHANGELOG.md").read_text()
    assert "- Start the project" in text
    assert text.index("## Unreleased") < text.index("## 0.1.0")


def test_changelog_does_not_duplicate_a_section_and_check_changes_nothing(repo):
    release.changelog(repo, "0.1.0", dry=True, out=lambda *_: None)
    assert not (repo / "CHANGELOG.md").exists()
    release.changelog(repo, "0.1.0", out=lambda *_: None)
    before = (repo / "CHANGELOG.md").read_text()
    with pytest.raises(release.ReleaseError, match="already has"):
        release.changelog(repo, "0.1.0", out=lambda *_: None)
    assert (repo / "CHANGELOG.md").read_text() == before


def test_changelog_never_invents_entries(repo):
    git(repo, "tag", "v0.1.0")
    release.changelog(repo, "0.1.1", today="2030-01-02", out=lambda *_: None)
    text = (repo / "CHANGELOG.md").read_text()
    assert "No commits since" in text and "\n- " not in text


def fake_uv(tmp_path, fail_on):
    """A uv that logs each call and fails on one subcommand."""
    log = tmp_path / "uv.log"
    script = tmp_path / "uv"
    script.write_text("#!/bin/sh\necho \"$1\" >> '%s'\n[ \"$1\" = '%s' ] && { echo boom >&2; exit 3; }\nexit 0\n" % (log, fail_on))
    script.chmod(0o755)
    return script, log


def test_check_stops_at_the_first_failing_step(repo, tmp_path):
    work = tmp_path / "fake"
    work.mkdir()
    uv, log = fake_uv(work, "build")
    lines = []
    with pytest.raises(release.ReleaseError, match="uv build --offline"):
        release.check(repo, out=lines.append, uv=str(uv))
    assert log.read_text().split() == ["build"]  # nothing after the build ran
    assert lines == ["ok: the four version places agree on 0.1.0",
                     "ok: the Xcode project says 0.1.0, build 4, in every configuration"]


def test_check_stops_before_building_when_xcode_disagrees(repo, tmp_path):
    (repo / release.PBXPROJ).write_text(PBXPROJ.replace("MARKETING_VERSION = 0.1.0;", "MARKETING_VERSION = 0.0.9;", 1))
    work = tmp_path / "fake"
    work.mkdir()
    uv, log = fake_uv(work, "never")
    with pytest.raises(release.ReleaseError, match="MARKETING_VERSION"):
        release.check(repo, out=lambda *_: None, uv=str(uv))
    assert not log.exists() or log.read_text() == ""


def test_check_stops_before_building_when_versions_disagree(repo, tmp_path):
    p = repo / "pyproject.toml"
    p.write_text(p.read_text().replace("0.1.0", "0.1.1"))
    work = tmp_path / "fake"
    work.mkdir()
    uv, log = fake_uv(work, "never")
    with pytest.raises(release.ReleaseError, match="disagree"):
        release.check(repo, uv=str(uv))
    assert not log.exists()


def test_check_says_plainly_when_uv_is_missing(repo, tmp_path):
    with pytest.raises(release.ReleaseError, match="not installed"):
        release.check(repo, uv=str(tmp_path / "no-such-uv"))
