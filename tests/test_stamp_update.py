"""The service tick moves the version stamp to new code after an in-place app update, and never to older code."""
import json
import plistlib
import sys

import pytest

from midstory import scheduler


def make_app(root, build, sha, name="Midstory.app"):
    contents = root / name / "Contents"
    (contents / "Resources" / "runtime" / "bin").mkdir(parents=True, exist_ok=True)
    (contents / "Resources" / "midstory-build.json").write_text(json.dumps({"commit": "abc1234", "package_sha256": sha}))
    with open(contents / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleVersion": build}, fh)
    return str(contents / "Resources" / "runtime" / "bin" / "python3")


def stamp(version, interp, sha, build):
    return f"{version}\n{interp}\n{sha}\n{build}\n"


def as_app(monkeypatch, py):
    monkeypatch.setattr(sys, "executable", py)


def test_the_stamp_carries_the_package_hash_and_build_number_of_an_app(tmp_path):
    py = make_app(tmp_path, "7", "a" * 64)
    assert scheduler.runtime_stamp(py).splitlines()[1:] == [py, "a" * 64, "7"]
    assert scheduler.build_identity(py) == ("a" * 64, "7")


def test_outside_an_app_the_identity_is_empty_and_the_stamp_is_still_four_lines():
    assert scheduler.build_identity("/usr/bin/python3") == ("", "")
    assert scheduler.runtime_stamp("/usr/bin/python3").split("\n")[2:] == ["", "", ""]


def test_same_version_and_path_but_a_new_package_hash_is_a_different_stamp():
    py = "/x/Midstory.app/Contents/Resources/runtime/bin/python3"
    assert scheduler.runtime_stamp(py, ("a" * 64, "7")) != scheduler.runtime_stamp(py, ("b" * 64, "7"))


@pytest.mark.parametrize(
    "current_build, recorded_build, want",
    [("8", "7", "rewrite"), ("6", "7", "older"), ("", "7", "rewrite"), ("7", "", "rewrite"), ("", "", "rewrite"),
     ("10", "9", "rewrite"), ("9", "10", "older"), ("1.2", "1.10", "older"), ("x", "7", "rewrite")],
)
def test_the_decision(current_build, recorded_build, want):
    cur = stamp("1.0", "/p", "new", current_build)
    rec = stamp("1.0", "/p", "old", recorded_build)
    assert scheduler.stamp_decision(cur, rec) == want


def test_identical_stamps_need_nothing_and_old_two_line_stamps_are_rewritten():
    s = stamp("1.0", "/p", "h", "5")
    assert scheduler.stamp_decision(s, s) == "nothing"
    assert scheduler.stamp_decision(s, "0.9\n/p\n") == "rewrite"


def test_a_tick_after_an_in_place_update_rewrites_the_stamp(tmp_path, monkeypatch):
    home = tmp_path / "home"
    py = make_app(tmp_path, "7", "a" * 64)
    scheduler._write_private(scheduler.stamp_path(home), scheduler.runtime_stamp(py))
    make_app(tmp_path, "8", "b" * 64)  # the same app, replaced in place
    as_app(monkeypatch, py)
    lines = []
    assert scheduler.refresh_stamp(home, lines.append) == "rewritten"
    assert scheduler.read_stamp(home) == scheduler.runtime_stamp(py)
    assert scheduler.read_stamp(home).splitlines()[2:] == ["b" * 64, "8"]
    assert lines and scheduler.refresh_stamp(home, lines.append) == "nothing"  # now current


def test_a_tick_never_moves_the_services_to_an_older_build(tmp_path, monkeypatch):
    home = tmp_path / "home"
    py = make_app(tmp_path, "9", "a" * 64)
    scheduler._write_private(scheduler.stamp_path(home), scheduler.runtime_stamp(py))
    before = scheduler.read_stamp(home)
    make_app(tmp_path, "8", "b" * 64)
    as_app(monkeypatch, py)
    lines = []
    assert scheduler.refresh_stamp(home, lines.append) == "older"
    assert scheduler.refresh_stamp(home, lines.append) == "older"
    assert scheduler.read_stamp(home) == before
    assert len(lines) == 1 and "older" in lines[0]  # said once, not every minute
    note = scheduler.older_than_stamp_note(home)
    assert note and "build 8" in note and "build 9" in note


def test_a_tick_leaves_another_interpreters_stamp_and_command_line_installs_alone(tmp_path, monkeypatch):
    home = tmp_path / "home"
    as_app(monkeypatch, make_app(tmp_path, "8", "b" * 64))
    other = stamp("1.0", "/elsewhere/Midstory.app/Contents/Resources/runtime/bin/python3", "a" * 64, "7")
    scheduler._write_private(scheduler.stamp_path(home), other)
    assert scheduler.refresh_stamp(home) == "nothing" and scheduler.read_stamp(home) == other
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    scheduler._write_private(scheduler.stamp_path(home), "0.0.1\n/usr/bin/python3\n")
    assert scheduler.refresh_stamp(home) == "nothing" and scheduler.read_stamp(home) == "0.0.1\n/usr/bin/python3\n"


def test_no_stamp_means_no_rewrite(tmp_path, monkeypatch):
    as_app(monkeypatch, make_app(tmp_path, "8", "b" * 64))
    assert scheduler.refresh_stamp(tmp_path / "home") == "nothing"
    assert not scheduler.stamp_path(tmp_path / "home").exists()


def test_a_failed_rewrite_is_logged_and_changes_nothing(tmp_path, monkeypatch):
    home = tmp_path / "home"
    py = make_app(tmp_path, "7", "a" * 64)
    scheduler._write_private(scheduler.stamp_path(home), scheduler.runtime_stamp(py))
    before = scheduler.read_stamp(home)
    make_app(tmp_path, "8", "b" * 64)
    as_app(monkeypatch, py)

    def refuse(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(scheduler, "_write_private", refuse)
    lines = []
    assert scheduler.refresh_stamp(home, lines.append) == "nothing"
    assert lines and "could not" in lines[0]
    assert scheduler.read_stamp(home) == before


def test_the_bare_shell_and_sleep_are_full_paths():
    seen = []
    scheduler._later(lambda argv, **k: seen.append(argv), "launchd", [["launchctl", "list"]])
    assert seen[0][:2] == ["/bin/sh", "-c"] and seen[0][2].startswith("/bin/sleep 2; ")
