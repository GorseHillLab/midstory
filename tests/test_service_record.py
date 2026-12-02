"""The owner record (`state/service.json`): what `schedule install` wrote, who owns the services, and how check/doctor use it.
The OS calls are faked; nothing touches the real launchctl, systemctl or crontab."""

import functools
import json
import os
import stat
import subprocess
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
    for name in ("install", "check", "uninstall", "restart", "prove_command"):
        monkeypatch.setattr(scheduler, name, functools.partial(getattr(scheduler, name), run=e.run))
    return e


def _command():
    """What the services run: `-B` rides along when this Python was started with it (or PYTHONDONTWRITEBYTECODE=1)."""
    return [sys.executable, "-I", *(["-B"] if sys.flags.dont_write_bytecode else []), "-m", "midstory"]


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
    assert rec["command"] == _command() and rec["interpreter"] == sys.executable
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


def test_restart_kickstarts_launchd_services(env, capsys):
    assert main(["schedule", "install"]) == 0
    env.run.calls.clear()
    assert main(["schedule", "restart"]) == 0
    h = scheduler.unit_hash(env.home)
    gui = scheduler._gui()
    assert env.run.calls == [["/bin/launchctl", "kickstart", "-k", f"{gui}/midstory.tick.{h}"],
                             ["/bin/launchctl", "kickstart", "-k", f"{gui}/midstory.lookout.{h}"]]
    assert "Restarted" in capsys.readouterr().out


def test_restart_uses_systemd_restart(env, monkeypatch):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "systemd")
    assert main(["schedule", "install"]) == 0
    env.run.calls.clear()
    assert main(["schedule", "restart"]) == 0
    h = scheduler.unit_hash(env.home)
    assert env.run.calls == [["systemctl", "--user", "restart", f"midstory-tick-{h}.timer"],
                             ["systemctl", "--user", "restart", f"midstory-lookout-{h}.service"]]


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


# ------------------------------------------------------------------ -B, and proving the command under -I


def with_bytecode_flag(monkeypatch, on):
    # Keep every real flag and change only this one: Python itself reads others (sys.flags.verbose while importing, on 3.14).
    real = {n: getattr(sys.flags, n) for n in dir(sys.flags) if not n.startswith("_") and not callable(getattr(sys.flags, n))}
    monkeypatch.setattr(sys, "flags", SimpleNamespace(**{**real, "dont_write_bytecode": 1 if on else 0}))


@pytest.mark.parametrize("backend", ["launchd", "systemd", "cron"])
@pytest.mark.parametrize("flag", [True, False])
def test_dash_B_is_carried_only_when_the_installing_python_has_it(env, monkeypatch, backend, flag):
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: backend)
    with_bytecode_flag(monkeypatch, flag)
    args = common.scheduler_args(env.home, backend)
    assert args["command"] == ([sys.executable, "-I", "-B", "-m", "midstory"] if flag else [sys.executable, "-I", "-m", "midstory"])
    files = scheduler.render(backend, home=str(env.home), command=args["command"], path_env="/usr/bin", lookout=True)
    text = "".join(files.values())
    assert "-I" in text and ("-B" in text) == flag


def test_an_older_unit_without_I_is_still_noticed_when_B_is_on(env, monkeypatch, capsys):
    assert main(["schedule", "install"]) == 0  # rendered with -I, no -B
    old = scheduler.render("launchd", home=str(env.home), command=[sys.executable, "-m", "midstory"], path_env=os.environ["PATH"], lookout=True, marker=False)
    for name, text in old.items():
        (common.unit_dir("launchd") / name).write_text(text)
    scheduler.service_path(env.home).unlink()  # compare with this caller's own command, as before a record existed
    with_bytecode_flag(monkeypatch, True)
    assert main(["schedule", "check"]) == 1
    assert "without isolated mode" in capsys.readouterr().out


def test_install_proves_the_command_with_version_before_writing_anything(env, capsys):
    assert main(["schedule", "install"]) == 0
    assert env.run.calls[0] == [*_command(), "--version"]
    assert env.run.calls[1][0] == "/bin/launchctl"  # only then the units


def test_install_that_fails_the_proof_writes_nothing_and_says_why(env, monkeypatch, capsys):
    monkeypatch.setattr(scheduler, "prove_command", functools.partial(scheduler.prove_command, run=lambda a, **k: SimpleNamespace(
        returncode=1, stdout="", stderr="No module named midstory")))
    assert main(["schedule", "install"]) != 0
    err = capsys.readouterr().err
    assert "isolated mode" in err and "uv tool install" in err
    assert env.run.calls == [] and not scheduler.service_path(env.home).exists()
    assert not list(common.unit_dir("launchd").glob("midstory.*"))


def test_install_that_cannot_start_the_command_refuses_too(env, monkeypatch, capsys):
    def boom(a, **k):
        raise subprocess.TimeoutExpired(a, 1)

    monkeypatch.setattr(scheduler, "prove_command", functools.partial(scheduler.prove_command, run=boom))
    assert main(["schedule", "install"]) != 0 and "isolated mode" in capsys.readouterr().err


# ------------------------------------------------------------------ the stamp comes first; only services watch it


def test_install_writes_the_record_and_the_stamp_before_any_unit_is_started(env, monkeypatch):
    seen = {}
    real_install = scheduler.install

    def spy(*a, **kw):
        seen["record"] = scheduler.service_path(env.home).exists()
        seen["stamp"] = scheduler.stamp_path(env.home).exists()
        return real_install(*a, **kw)

    monkeypatch.setattr(scheduler, "install", spy)
    assert main(["schedule", "install"]) == 0
    assert seen == {"record": True, "stamp": True}


def test_a_failed_install_puts_back_the_record_and_stamp_it_found(env, monkeypatch):
    assert main(["schedule", "install"]) == 0
    before = (scheduler.service_path(env.home).read_bytes(), scheduler.stamp_path(env.home).read_bytes())
    monkeypatch.setattr(sys, "executable", sys.executable + "-other")
    monkeypatch.setattr(scheduler, "prove_command", lambda *a, **kw: None)
    monkeypatch.setattr(scheduler, "install", lambda *a, **kw: (_ for _ in ()).throw(scheduler.SchedulerError("nope")))
    with pytest.raises(scheduler.SchedulerError):
        setup_actions.schedule_install(common.open_home(env.home), take_over=True)
    assert (scheduler.service_path(env.home).read_bytes(), scheduler.stamp_path(env.home).read_bytes()) == before


def test_a_first_install_that_fails_leaves_no_record_or_stamp(env, monkeypatch):
    monkeypatch.setattr(scheduler, "install", lambda *a, **kw: (_ for _ in ()).throw(scheduler.SchedulerError("nope")))
    with pytest.raises(scheduler.SchedulerError):
        setup_actions.schedule_install(common.open_home(env.home))
    assert not scheduler.service_path(env.home).exists() and not scheduler.stamp_path(env.home).exists()


@pytest.mark.parametrize("backend", ["launchd", "systemd", "cron"])
def test_every_rendered_command_carries_the_service_marker(env, backend):
    cmd = ["/x/py", "-I", "-m", "midstory"]
    files = scheduler.render(backend, home=str(env.home), command=cmd, path_env="/usr/bin", lookout=True)
    assert all("--service" in text for name, text in files.items() if not name.endswith(".timer"))
    bare = scheduler.render(backend, home=str(env.home), command=cmd, path_env="/usr/bin", lookout=True, marker=False)
    assert all("--service" not in text for text in bare.values())


def test_units_written_before_the_marker_are_told_to_reinstall_once(env, capsys):
    assert main(["schedule", "install"]) == 0
    args = common.scheduler_args(env.home, "launchd", installed=True)
    old = scheduler.render("launchd", home=str(env.home), command=args["command"], path_env=args["path_env"], lookout=True, marker=False)
    for name, text in old.items():
        (common.unit_dir("launchd") / name).write_text(text)
    capsys.readouterr()
    assert main(["schedule", "check"]) == 1
    out = capsys.readouterr().out
    assert "older Midstory" in out and "--service" in out and "isolated mode" in out and "is different from" not in out


# ------------------------------------------------------------------ an app-owned home: the fix is the app's Setup tab


def _app_installed_then_terminal(env, monkeypatch, tmp_path):
    real = sys.executable
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    monkeypatch.setattr(sys, "executable", real)  # now we are a terminal
    for p in common.unit_dir("launchd").glob("*.plist"):
        p.unlink()


def test_check_from_a_terminal_points_to_the_apps_setup_tab_on_an_app_owned_home(env, monkeypatch, tmp_path, capsys):
    _app_installed_then_terminal(env, monkeypatch, tmp_path)
    capsys.readouterr()
    assert main(["schedule", "check"]) == 1
    out = capsys.readouterr().out
    assert "Setup tab in the Midstory app" in out and "run `midstory schedule install" not in out


def test_doctor_from_a_terminal_points_to_the_apps_setup_tab_on_an_app_owned_home(env, monkeypatch, tmp_path):
    from midstory.cli import setup as setup_cmd

    _app_installed_then_terminal(env, monkeypatch, tmp_path)
    monkeypatch.setattr(setup_cmd.subprocess, "run", env.run)  # the faked launchctl, so this runs on Linux too
    results, notes = [], []
    setup_cmd._check_scheduler(env.home, results.append, lambda text, fix=None: notes.append(text))
    text = " ".join(str(r) for r in results) + " ".join(notes)
    assert "Setup tab in the Midstory app" in text and "`midstory schedule install" not in text


def test_a_cli_owned_home_still_says_to_run_the_command(env, monkeypatch, capsys):
    assert main(["schedule", "install"]) == 0
    for p in common.unit_dir("launchd").glob("*.plist"):
        p.unlink()
    capsys.readouterr()
    assert main(["schedule", "check"]) == 1
    assert "run `midstory schedule install" in capsys.readouterr().out
