"""The home's git record. Invented data only, temporary folders only."""

import subprocess

import pytest
from apply_env import POLICY, make_env, op, proposal

from midstory import homegit
from midstory.writer import Writer

RUN = "20261202T121503Z-3f9a0c1e"


@pytest.fixture(autouse=True)
def git_env(tmp_path, monkeypatch):
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))


def git(home, *args):
    return subprocess.run(["git", *args], cwd=home, capture_output=True, text=True, check=True).stdout


def apply_one(notes, home):
    w = Writer(home, lock_timeout=0.3)
    p = proposal(op("create", "Meetings/A.md", "a\n"))
    plan = w.check(p, POLICY)
    return w, w.apply_approved(p, POLICY, plan.plan_sha256)


def test_apply_and_undo_commit_their_records(tmp_path):
    notes, home, _ = make_env(tmp_path)
    git(home, "init", "--quiet")
    w, change = apply_one(notes, home)
    log = git(home, "log", "--name-only", "--format=%s").splitlines()
    assert f"changes/{RUN}/record.json" in log
    assert git(home, "status", "--porcelain", "--", "changes/").strip() == ""
    w.undo(change.run_id)
    assert len([ln for ln in git(home, "log", "--format=%s").splitlines() if ln]) == 2


def test_home_that_is_not_a_repo_is_left_alone(tmp_path):
    notes, home, _ = make_env(tmp_path)
    apply_one(notes, home)
    assert not (home / ".git").exists()
    assert (home / "changes" / RUN / "record.json").is_file()


def test_secrets_are_never_committed(tmp_path):
    _, home, _ = make_env(tmp_path)
    git(home, "init", "--quiet")
    (home / "secrets").mkdir()
    (home / "secrets" / "calendar.url").write_text("https://example.com/private\n")
    (home / "config.toml").write_text((home / "config.toml").read_text() + "\n")
    assert homegit.commit(home, [home / "secrets" / "calendar.url"], "no") is False
    assert homegit.commit(home, [home / "secrets" / "calendar.url", home / "config.toml"], "config only") is True
    assert "secrets" not in git(home, "log", "--name-only", "--format=%s")


def test_commit_never_raises_and_logs(tmp_path, monkeypatch):
    _, home, _ = make_env(tmp_path)
    git(home, "init", "--quiet")

    def boom(*a, **k):
        raise OSError("no git today")

    monkeypatch.setattr(homegit.subprocess, "run", boom)
    assert homegit.commit(home, [home / "config.toml"], "x") is False
    assert "no git today" in (home / "logs" / "homegit.log").read_text()


def test_no_git_installed_does_nothing(tmp_path, monkeypatch):
    _, home, _ = make_env(tmp_path)
    monkeypatch.setattr(homegit, "git_path", lambda: None)
    assert homegit.commit(home, [home / "config.toml"], "x") is False
