"""A home reached through a symlink is one home everywhere, and the app's problem text speaks to the app.
The OS calls are faked; nothing touches the real launchctl, systemctl, crontab or ~/Library."""

import functools
import json
import sys

import pytest
from runner_env import Env
from test_scheduler_install import FakeRun

from midstory import scheduler
from midstory.cli import common, main
from midstory.cli import setup as setup_cmd


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    e = Env(tmp_path)
    monkeypatch.setenv("MIDSTORY_HOME", str(e.home))
    e.run = FakeRun()
    monkeypatch.setattr(scheduler, "resolve_backend", lambda b, run=None: "launchd")
    for name in ("install", "check", "uninstall", "restart", "prove_command"):
        monkeypatch.setattr(scheduler, name, functools.partial(getattr(scheduler, name), run=e.run))
    return e


@pytest.fixture
def linked(env, tmp_path):
    """The same home under a second spelling: a symlink to its folder."""
    link = tmp_path / "link"
    link.symlink_to(env.home.resolve(), target_is_directory=True)
    assert str(link) != str(link.resolve())
    return link


def as_app(monkeypatch, tmp_path):
    py = tmp_path / "Applications" / "Midstory.app" / "Contents" / "Resources" / "python" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_text("")
    monkeypatch.setattr(sys, "executable", str(py))
    return py


def unit_texts():
    return {p.name: p.read_text() for p in sorted(common.unit_dir("launchd").glob("*.plist"))}


def test_a_home_given_through_a_symlink_installs_then_checks_clean_with_the_resolved_contents(env, linked, capsys):
    assert main(["schedule", "install", "--home", str(linked)]) == 0
    written = unit_texts()
    assert written and str(env.home.resolve()) in "".join(written.values())
    assert str(linked) not in "".join(written.values())
    capsys.readouterr()
    assert main(["schedule", "check", "--home", str(linked)]) == 0
    assert main(["schedule", "check", "--home", str(env.home.resolve())]) == 0
    args = common.scheduler_args(env.home, "launchd")
    same = scheduler.render("launchd", home=env.home.resolve(), command=args["command"], path_env=args["path_env"], lookout=True)
    assert written == same


def test_check_and_render_compare_against_the_resolved_path_even_when_given_the_unresolved_one(env, linked):
    assert main(["schedule", "install"]) == 0
    args = common.scheduler_args(env.home, "launchd")
    args["home"] = linked  # a caller that did not resolve
    assert scheduler.check("launchd", lookout=True, **args) == []
    assert scheduler.render("launchd", home=linked, command=args["command"], path_env=args["path_env"], lookout=True) == \
        scheduler.render("launchd", home=env.home, command=args["command"], path_env=args["path_env"], lookout=True)


def test_a_home_that_does_not_exist_yet_resolves_through_its_nearest_parent(env, linked):
    assert scheduler.resolve_home(linked / "new" / "home") == env.home.resolve() / "new" / "home"


def test_an_owner_record_from_an_older_build_still_counts(env, linked, monkeypatch, tmp_path):
    py = as_app(monkeypatch, tmp_path)
    (env.home / "state").mkdir(parents=True, exist_ok=True)
    record = {
        "schema": scheduler.SERVICE_SCHEMA, "owner": "app", "interpreter": str(py), "command": [str(py), "-m", "midstory"],
        "path": "/usr/bin", "claude": None, "installed": "2026-01-01T00:00:00+00:00",
    }
    scheduler.service_path(linked).parent.mkdir(parents=True, exist_ok=True)
    scheduler.service_path(linked).write_text(json.dumps(record))  # written under the unresolved spelling
    monkeypatch.setattr(sys, "executable", sys.base_prefix + "/bin/python3")  # now a terminal
    assert scheduler.read_service(linked)["owner"] == "app" and scheduler.read_service(env.home)["owner"] == "app"
    assert scheduler.held_by_app(linked) and scheduler.held_by_app(env.home)


def test_the_apps_own_check_says_open_the_setup_tab_and_never_a_terminal_command(env, monkeypatch, tmp_path, capsys):
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    for p in common.unit_dir("launchd").glob("*.plist"):
        p.unlink()
    capsys.readouterr()
    assert main(["schedule", "check"]) == 1
    out = capsys.readouterr().out
    assert "open the Setup tab and press Install" in out
    assert "midstory schedule install" not in out


def test_the_apps_check_with_no_record_also_speaks_to_the_app(env, monkeypatch, tmp_path):
    as_app(monkeypatch, tmp_path)
    args = common.scheduler_args(env.home, "launchd")
    problems = scheduler.check("launchd", lookout=True, **args)
    assert problems and all("Setup tab" in p and "midstory schedule install" not in p for p in problems)


def test_the_apps_window_names_no_file_but_the_terminal_doctor_keeps_the_paths(env, monkeypatch, tmp_path):
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    first = sorted(common.unit_dir("launchd").glob("*.plist"))
    for p in first:
        p.write_text("changed")
    monkeypatch.setattr(setup_cmd.subprocess, "run", env.run)
    window, terminal = [], []
    setup_cmd._check_scheduler(env.home, window.append, lambda t, f=None: window.append((None, t)), paths=False)
    setup_cmd._check_scheduler(env.home, terminal.append, lambda t, f=None: terminal.append((None, t)))
    text = " ".join(str(r) for r in window)
    assert "The background timer for this home is out of date" in text and "The Lookout service for this home is out of date" in text
    assert str(common.unit_dir("launchd")) not in text and ".plist" not in text and "/Users" not in text
    assert str(common.unit_dir("launchd")) in " ".join(str(r) for r in terminal)


def test_a_service_lookout_prints_how_to_pair_and_no_link(env, monkeypatch, capsys):
    from midstory.lookout import server as srv

    monkeypatch.setattr(srv, "run_until_stopped", lambda server, *a, **kw: None)
    assert main(["lookout", "--service", "--port", "0"]) == 0
    out = capsys.readouterr().out
    assert "/pair/" not in out and "Pair a phone" in out and "midstory lookout pair" in out


def test_a_lookout_started_by_hand_still_prints_the_link(env, monkeypatch, capsys):
    from midstory.lookout import server as srv

    monkeypatch.setattr(srv, "run_until_stopped", lambda server, *a, **kw: None)
    assert main(["lookout", "--port", "0"]) == 0
    assert "/pair/" in capsys.readouterr().out


def test_schedule_check_plain_names_no_path(env, monkeypatch, tmp_path, capsys):
    as_app(monkeypatch, tmp_path)
    assert main(["schedule", "install"]) == 0
    for p in common.unit_dir("launchd").glob("*.plist"):
        p.unlink()
    capsys.readouterr()
    assert main(["schedule", "check"]) == 1
    assert str(tmp_path) in capsys.readouterr().out  # the command line keeps its paths
    assert main(["schedule", "check", "--plain"]) == 1
    first = capsys.readouterr().out.splitlines()[0]
    assert str(tmp_path) not in first and "/" not in first and ".plist" not in first
    assert first.startswith("The background timer for this home is missing")
