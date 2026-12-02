"""Services and dev mode: the units carry MIDSTORY_DEV=1 only when they were installed while dev mode was on, and `schedule check`
does not call that drift afterwards. The OS calls are faked."""

import plistlib
import sys

from test_service_record import env  # noqa: F401 - a fixture

from midstory import scheduler
from midstory.cli import common, main

HOME = "/tmp/midstory-example-home"
COMMAND = [sys.executable, "-I", "-m", "midstory"]


def render(backend, **kw):
    return scheduler.render(backend, home=HOME, command=COMMAND, path_env="/usr/bin", lookout=True, **kw)


def test_without_dev_the_units_are_exactly_what_they_always_were():
    for backend in ("launchd", "systemd", "cron"):
        assert render(backend) == render(backend, dev=False)
        assert "MIDSTORY_DEV" not in "".join(render(backend).values())


def test_with_dev_every_unit_carries_the_variable():
    plists = [plistlib.loads(t.encode()) for t in render("launchd", dev=True).values()]
    assert len(plists) == 2 and all(p["EnvironmentVariables"]["MIDSTORY_DEV"] == "1" for p in plists)
    systemd = render("systemd", dev=True)
    assert all("Environment=MIDSTORY_DEV=1" in text for name, text in systemd.items() if name.endswith(".service"))
    assert "env MIDSTORY_DEV=1 " in render("cron", dev=True)["crontab"]


def test_install_while_dev_is_on_carries_it_and_check_stays_quiet(env, monkeypatch, capsys):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    assert main(["schedule", "install"]) == 0
    assert scheduler.read_service(env.home)["dev"] is True
    written = [(common.unit_dir("launchd") / n).read_text() for n in sorted(p.name for p in common.unit_dir("launchd").iterdir())]
    assert written and all("MIDSTORY_DEV" in t for t in written)
    capsys.readouterr()
    assert main(["schedule", "check"]) == 0, capsys.readouterr().out  # quiet only while dev mode is still on
    monkeypatch.delenv("MIDSTORY_DEV")  # dev mode off: units from a test build are drift until a release install refreshes them
    assert main(["schedule", "check"]) != 0
    capsys.readouterr()
    assert main(["schedule", "install"]) == 0
    assert scheduler.read_service(env.home)["dev"] is False
    assert main(["schedule", "check"]) == 0, capsys.readouterr().out


def test_install_while_dev_is_off_carries_nothing(env, monkeypatch):
    monkeypatch.delenv("MIDSTORY_DEV", raising=False)
    assert main(["schedule", "install"]) == 0
    assert scheduler.read_service(env.home)["dev"] is False
    assert all("MIDSTORY_DEV" not in (common.unit_dir("launchd") / p.name).read_text() for p in common.unit_dir("launchd").iterdir())
    monkeypatch.setenv("MIDSTORY_DEV", "1")  # dev turned on later: check compares with the record, so no drift
    assert main(["schedule", "check"]) == 0
