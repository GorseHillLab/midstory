"""`midstory schedule install --dry-run`: prints the files and commands, changes nothing. No real launchctl, systemctl or crontab."""

import subprocess
from types import SimpleNamespace

import pytest
from runner_env import Env
from test_scheduler_install import CMD, PATH, FakeRun

from midstory import scheduler
from midstory.cli import main


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def tree(path):
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*")) if path.exists() else None


@pytest.mark.parametrize("backend", ["launchd", "systemd", "cron"])
def test_dry_run_prints_files_and_commands_and_changes_nothing(env, capsys, monkeypatch, tmp_path, backend):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: backend)

    def forbidden(*a, **k):
        raise AssertionError("a dry run must not run anything or write units")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(scheduler, "install", forbidden)
    monkeypatch.setattr(scheduler, "_write_unit", forbidden)
    before = (tree(env.home), tree(tmp_path / "userhome"))
    assert main(["schedule", "install", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert (tree(env.home), tree(tmp_path / "userhome")) == before
    assert "Dry run: nothing is written and nothing is run" in out and "without --dry-run" in out
    assert str(env.home) in out  # the unit names the home it ticks
    expect = {"launchd": ["/bin/launchctl bootstrap", ".plist", "midstory.lookout"],
              "systemd": ["systemctl --user daemon-reload", "OnCalendar", "midstory-lookout"],
              "cron": ["crontab -", "* * * * *", "tick --home"]}[backend]
    for text in expect:
        assert text in out, text


def test_dry_run_without_the_lookout_leaves_it_out(env, capsys, monkeypatch):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "launchd")
    assert main(["schedule", "install", "--dry-run", "--no-lookout"]) == 0
    assert "lookout" not in capsys.readouterr().out.lower().replace("without --dry-run", "")


@pytest.mark.parametrize("backend", ["launchd", "systemd", "cron"])
def test_what_it_describes_is_what_install_does(tmp_path, backend):
    home = tmp_path / "my home"
    home.mkdir()
    kw = dict(home=home, command=CMD, path_env=PATH, unit_dir=tmp_path / "units")
    said_backend, where, commands = scheduler.describe_install(backend, run=FakeRun(), lookout=True, **kw)
    assert said_backend == backend and where
    run = FakeRun()
    written = scheduler.install(backend, run=run, lookout=True, spawn=lambda *a, **k: SimpleNamespace(), **kw)
    done = [c for c in run.calls if c[0] in ("/bin/launchctl", "systemctl", "crontab")]
    assert done == commands
    if backend != "cron":
        assert sorted(written) == sorted(p for p, _ in where)
        for place, content in where:
            assert (tmp_path / "units" / place.rsplit("/", 1)[1]).read_text() == content
