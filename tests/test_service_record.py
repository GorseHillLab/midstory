"""The owner record (`state/service.json`): what `schedule install` wrote, who owns the services, and how check/doctor use it.
The OS calls are faked; nothing touches the real launchctl, systemctl or crontab."""

import functools
import json
import stat
import sys
from types import SimpleNamespace

import pytest
from runner_env import Env
from test_scheduler_install import FakeRun

from midstory import scheduler, setup_actions
from midstory.cli import common, main


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    e = Env(tmp_path)
    e.run = FakeRun()
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "launchd")
    for name in ("install", "check", "uninstall", "restart"):
        monkeypatch.setattr(scheduler, name, functools.partial(getattr(scheduler, name), run=e.run))
    return e


def as_app(monkeypatch, tmp_path):
    py = tmp_path / "Applications" / "Midstory.app" / "Contents" / "Resources" / "python" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_text("")
    monkeypatch.setattr(sys, "executable", str(py))
    return py


def test_install_writes_the_record_and_the_stamp(env, monkeypatch, tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "claude").write_text("#!/bin/sh\n")
    (tools / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin")
    assert main(["schedule", "install"]) == 0
    rec = json.loads(scheduler.service_path(env.home).read_text())
    assert rec["command"] == [sys.executable, "-I", "-m", "midstory"] and rec["interpreter"] == sys.executable
    assert rec["path"] == f"{tools}:/usr/bin" and rec["claude"] == str(tools / "claude")
    assert rec["owner"] == "cli" and rec["installed"].endswith("+00:00")
    assert stat.S_IMODE(scheduler.service_path(env.home).stat().st_mode) == 0o600
    assert scheduler.stamp_path(env.home).read_text() == scheduler.runtime_stamp(sys.executable)


def test_owner_is_app_inside_an_app_bundle(env, monkeypatch, tmp_path):
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    assert scheduler.read_service(env.home)["owner"] == "app"
    assert scheduler.owner_of("/usr/local/bin/python3") == "cli"


def test_check_compares_with_the_record_not_the_callers_python(env, monkeypatch, tmp_path, capsys):
    app_py = as_app(monkeypatch, tmp_path)
    monkeypatch.setenv("PATH", "/app/path:/usr/bin")
    assert main(["schedule", "install"]) == 0
    # now a terminal, with another interpreter and PATH, runs check and doctor's check
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    monkeypatch.setenv("PATH", "/terminal/bin:/usr/bin")
    assert setup_actions.schedule_check(common.open_home(env.home)) == []
    assert main(["schedule", "check"]) == 0
    # the caller's own command would have been drift
    own = common.scheduler_args(env.home, "launchd")
    assert scheduler.check("launchd", lookout=True, **own) != []
    assert common.scheduler_args(env.home, "launchd", installed=True)["command"][0] == str(app_py)


def test_a_different_owner_is_refused_unless_it_takes_over(env, monkeypatch, tmp_path, capsys):
    py = as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    capsys.readouterr()
    for extra in ([], ["--dry-run"]):  # a dry run tells the same truth
        assert main(["schedule", "install", *extra]) != 0
        err = capsys.readouterr().err
        assert "the Midstory app" in err and str(py) in err and "--take-over" in err
    assert main(["schedule", "install", "--take-over"]) == 0
    assert scheduler.read_service(env.home)["owner"] == "cli"
    assert main(["schedule", "install"]) == 0  # same owner again: fine


def test_an_owner_whose_python_is_gone_no_longer_holds_the_services(env, monkeypatch, tmp_path):
    py = as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    py.unlink()
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    assert main(["schedule", "install"]) == 0


def test_an_unreadable_record_is_ignored(env):
    scheduler.service_path(env.home).parent.mkdir(parents=True, exist_ok=True)
    scheduler.service_path(env.home).write_text("{not json")
    assert scheduler.read_service(env.home) is None
    assert main(["schedule", "install"]) == 0


def test_restart_kickstarts_launchd_services_and_refreshes_the_stamp(env, capsys):
    assert main(["schedule", "install"]) == 0
    scheduler.stamp_path(env.home).write_text("0.0.0\n/old/python\n")
    env.run.calls.clear()
    assert main(["schedule", "restart"]) == 0
    h = scheduler.unit_hash(env.home)
    gui = scheduler._gui()
    assert env.run.calls == [["launchctl", "kickstart", "-k", f"{gui}/midstory.tick.{h}"],
                             ["launchctl", "kickstart", "-k", f"{gui}/midstory.lookout.{h}"]]
    assert scheduler.stamp_path(env.home).read_text() == scheduler.runtime_stamp(sys.executable)
    assert "Restarted" in capsys.readouterr().out


def test_restart_uses_systemd_restart(env, monkeypatch):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "systemd")
    assert main(["schedule", "install"]) == 0
    env.run.calls.clear()
    assert main(["schedule", "restart"]) == 0
    h = scheduler.unit_hash(env.home)
    assert env.run.calls == [["systemctl", "--user", "restart", f"midstory-tick-{h}.timer"],
                             ["systemctl", "--user", "restart", f"midstory-lookout-{h}.service"]]


def test_restart_from_another_python_leaves_the_stamp_alone(env, monkeypatch, tmp_path, capsys):
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    before = scheduler.stamp_path(env.home).read_text()
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    env.run.calls.clear()
    assert main(["schedule", "restart"]) != 0
    assert env.run.calls == [] and scheduler.stamp_path(env.home).read_text() == before


def test_restart_that_fails_says_so_and_what_to_run(env, monkeypatch, capsys):
    monkeypatch.setattr(scheduler, "restart", functools.partial(scheduler.restart.func, run=lambda a, **k: SimpleNamespace(
        returncode=113, stdout="", stderr="Could not find service")))
    assert main(["schedule", "restart"]) != 0
    assert "midstory schedule install" in capsys.readouterr().err


def test_restart_on_cron_has_nothing_to_do(env, monkeypatch, capsys):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "cron")
    assert main(["schedule", "restart"]) == 0
    assert env.run.calls == [] and "Nothing to restart" in capsys.readouterr().out


def test_uninstall_removes_the_record_and_the_stamp(env, capsys):
    assert main(["schedule", "install"]) == 0
    assert scheduler.service_path(env.home).exists() and scheduler.stamp_path(env.home).exists()
    assert main(["schedule", "uninstall"]) == 0
    assert not scheduler.service_path(env.home).exists() and not scheduler.stamp_path(env.home).exists()
    assert main(["schedule", "uninstall"]) == 0  # nothing left to remove is fine


def test_check_flags_a_unit_whose_python_is_gone_and_says_what_to_run(env, monkeypatch, tmp_path, capsys):
    py = as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    assert main(["schedule", "check"]) == 0
    py.unlink()  # the app went to the Trash
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    assert main(["schedule", "check"]) == 1
    out = capsys.readouterr().out
    assert str(py) in out and "no longer there" in out and "midstory schedule install" in out and "midstory schedule uninstall" in out


def test_doctor_reports_the_missing_python(env, monkeypatch, tmp_path):
    from midstory.cli import setup as cli_setup

    py = as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    py.unlink()
    monkeypatch.setattr(sys, "executable", "/usr/local/bin/python3")
    monkeypatch.setattr(cli_setup.subprocess, "run", env.run)
    seen = []
    cli_setup._check_scheduler(env.home, lambda r: seen.append(r), lambda *a: seen.append(("note",) + a))
    assert any(not r[0] and "no longer there" in r[1] and r[2] == "timers" for r in seen if r[0] != "note")
