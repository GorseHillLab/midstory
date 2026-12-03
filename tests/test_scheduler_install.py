"""Installing the ticker: render, install, uninstall, check. `run` is always a fake; no real launchctl, systemctl or crontab."""

import os
import plistlib
import shlex
from types import SimpleNamespace

import pytest

from midstory import scheduler as sch
from midstory.scheduler import SchedulerError, check, install, render, uninstall


class FakeRun:
    """Records commands; returns canned results. Keeps a fake crontab and a set of loaded units."""

    def __init__(self, systemd_ok=True):
        self.calls = []
        self.crontab = None  # None = no crontab
        self.loaded = set()
        self.systemd_ok = systemd_ok
        self.stopped = set()  # labels or unit names that are loaded but not running

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        ok = SimpleNamespace(returncode=0, stdout="", stderr="")
        fail = SimpleNamespace(returncode=1, stdout="", stderr="nope")
        exe, rest = args[0], args[1:]
        if exe == "crontab":
            if rest == ["-l"]:
                if self.crontab is None:
                    return fail
                return SimpleNamespace(returncode=0, stdout=self.crontab, stderr="")
            self.crontab = kw["input"]
            return ok
        if exe == "/bin/launchctl":
            target = rest[-1]
            lbl = os.path.basename(target)
            if lbl.endswith(".plist"):
                lbl = lbl[: -len(".plist")]
            if rest[0] == "bootstrap":
                self.loaded.add(lbl)
                return ok
            if rest[0] == "bootout":
                had = lbl in self.loaded
                self.loaded.discard(lbl)
                return ok if had else fail
            if rest[0] == "print":
                if lbl not in self.loaded:
                    return fail
                state = "waiting" if lbl in self.stopped else "running"
                return SimpleNamespace(returncode=0, stdout=f"state = {state}\n", stderr="")
        if exe == "systemctl":
            if rest[1] == "show-environment":
                return ok if self.systemd_ok else fail
            if rest[1] == "enable":
                self.loaded.add(rest[-1])
            if rest[1] == "disable":
                self.loaded.discard(rest[-1])
            if rest[1] == "is-active":
                return ok if rest[-1] in self.loaded and rest[-1] not in self.stopped else fail
            if rest[1] == "is-enabled":
                return ok if rest[-1] in self.loaded else fail
            return ok
        return ok


CMD = ["/opt/tools/midstory"]
PATH = "/usr/local/bin:/usr/bin:/bin"


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "my home"  # a space on purpose
    home.mkdir()
    units = tmp_path / "units"
    return SimpleNamespace(home=home, units=units, run=FakeRun(), kw=dict(command=CMD, path_env=PATH))


def kw(env, backend, **extra):
    return dict(home=env.home, unit_dir=env.units, run=env.run, **env.kw, **extra)


def test_label_and_hash_come_from_the_real_path(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    link = tmp_path / "link"
    link.symlink_to(a)
    assert sch.unit_hash(a) == sch.unit_hash(link) != sch.unit_hash(b)
    assert len(sch.unit_hash(a)) == 8 and sch.label(a) == "midstory.tick." + sch.unit_hash(a)


def test_render_launchd(env):
    files = render("launchd", home=env.home, **env.kw)
    (name, text), = files.items()
    assert name == sch.label(env.home) + ".plist"
    p = plistlib.loads(text.encode())
    assert p["Label"] == sch.label(env.home)
    assert p["ProgramArguments"] == [*CMD, "tick", "--home", str(env.home), "--service"]
    assert p["StartInterval"] == 60 and p["RunAtLoad"] is False
    assert p["EnvironmentVariables"] == {"PATH": PATH}
    log = str(env.home / "logs" / "tick.log")
    assert p["StandardOutPath"] == p["StandardErrorPath"] == log


def test_render_systemd_quotes_arguments(env):
    files = render("systemd", home=env.home, command=["/opt/my tools/midstory", "--x=$y"], path_env=PATH)
    h = sch.unit_hash(env.home)
    assert set(files) == {f"midstory-tick-{h}.service", f"midstory-tick-{h}.timer"}
    svc, tmr = files[f"midstory-tick-{h}.service"], files[f"midstory-tick-{h}.timer"]
    assert "Type=oneshot" in svc and f"Environment=PATH={PATH}" in svc
    assert f'ExecStart="/opt/my tools/midstory" "--x=$$y" "tick" "--home" "{env.home}"' in svc
    assert "OnCalendar=*-*-* *:*:00" in tmr and f"Unit=midstory-tick-{h}.service" in tmr and "WantedBy=timers.target" in tmr


def test_render_cron_quotes_arguments(env):
    files = render("cron", home=env.home, command=["/opt/my tools/midstory"], path_env=PATH)
    (line,) = files["crontab"].splitlines()
    h = sch.unit_hash(env.home)
    assert line.startswith("* * * * * ") and line.endswith(f" # midstory-tick-{h}")
    words = shlex.split(line.split(" # ")[0])
    assert words[5:] == ["/opt/my tools/midstory", "tick", "--home", str(env.home), "--service", ">>", str(env.home / "logs" / "tick.log"), "2>&1"]


def test_render_unknown_backend(env):
    with pytest.raises(SchedulerError):
        render("windows", home=env.home, **env.kw)


def test_auto_backend(env, monkeypatch):
    monkeypatch.setattr(sch.sys, "platform", "darwin")
    assert sch.resolve_backend("auto", env.run) == "launchd"
    monkeypatch.setattr(sch.sys, "platform", "linux")
    assert sch.resolve_backend("auto", env.run) == "systemd"
    assert sch.resolve_backend("auto", FakeRun(systemd_ok=False)) == "cron"


# ---------------------------------------------------------------- launchd


def test_launchd_install_twice_equals_once_and_uninstall(env):
    first = install("launchd", **kw(env, "launchd"))
    snap = {p.name: p.read_text() for p in env.units.iterdir()}
    second = install("launchd", **kw(env, "launchd"))
    assert first == second and {p.name: p.read_text() for p in env.units.iterdir()} == snap
    cmds = [c for c in env.run.calls if c[0] == "/bin/launchctl"]
    gui = f"gui/{os.getuid()}"
    assert cmds[0] == ["/bin/launchctl", "bootout", f"{gui}/{sch.label(env.home)}"]
    assert cmds[1] == ["/bin/launchctl", "print", f"{gui}/{sch.label(env.home)}"]
    assert cmds[2] == ["/bin/launchctl", "bootstrap", gui, first[0]]
    assert check("launchd", **kw(env, "launchd")) == []
    removed = uninstall("launchd", **kw(env, "launchd"))
    assert removed == first and not list(env.units.iterdir())
    assert any("not loaded" in p for p in check("launchd", **kw(env, "launchd")))


def test_launchd_check_finds_missing_changed_and_unloaded(env):
    probs = check("launchd", **kw(env, "launchd"))
    assert any("missing" in p for p in probs) and any("not loaded" in p for p in probs)
    assert all("midstory schedule install" in p for p in probs)
    (path,) = install("launchd", **kw(env, "launchd"))
    open(path, "a").write("<!-- edited -->")
    assert [p for p in check("launchd", **kw(env, "launchd")) if "different" in p]
    install("launchd", **kw(env, "launchd"))
    env.run.loaded.clear()
    probs = check("launchd", **kw(env, "launchd"))
    assert len(probs) == 1 and "not loaded" in probs[0]
    assert ["/bin/launchctl", "print", f"gui/{os.getuid()}/{sch.label(env.home)}"] in env.run.calls


# ---------------------------------------------------------------- systemd


def test_systemd_install_twice_equals_once_and_uninstall(env):
    h = sch.unit_hash(env.home)
    first = install("systemd", **kw(env, "systemd"))
    snap = {p.name: p.read_text() for p in env.units.iterdir()}
    second = install("systemd", **kw(env, "systemd"))
    assert sorted(first) == sorted(second) and {p.name: p.read_text() for p in env.units.iterdir()} == snap
    assert ["systemctl", "--user", "daemon-reload"] in env.run.calls
    assert ["systemctl", "--user", "enable", "--now", f"midstory-tick-{h}.timer"] in env.run.calls
    assert check("systemd", **kw(env, "systemd")) == []
    removed = uninstall("systemd", **kw(env, "systemd"))
    assert sorted(removed) == sorted(first) and not list(env.units.iterdir())
    assert ["systemctl", "--user", "disable", "--now", f"midstory-tick-{h}.timer"] in env.run.calls


def test_systemd_check_finds_missing_changed_and_unloaded(env):
    probs = check("systemd", **kw(env, "systemd"))
    assert sum("missing" in p for p in probs) == 2 and any("not loaded" in p for p in probs)
    install("systemd", **kw(env, "systemd"))
    timer = next(p for p in env.units.iterdir() if p.suffix == ".timer")
    timer.write_text(timer.read_text() + "# edited\n")
    assert [p for p in check("systemd", **kw(env, "systemd")) if "different" in p]
    install("systemd", **kw(env, "systemd"))
    env.run.loaded.clear()
    probs = check("systemd", **kw(env, "systemd"))
    assert len(probs) == 1 and "not loaded" in probs[0]


# ---------------------------------------------------------------- cron


def test_cron_install_twice_equals_once_keeps_other_lines_and_uninstalls(env):
    env.run.crontab = "0 5 * * * /bin/other-job\n"
    assert install("cron", **kw(env, "cron")) == []
    once = env.run.crontab
    install("cron", **kw(env, "cron"))
    assert env.run.crontab == once
    lines = once.splitlines()
    assert lines[0] == "0 5 * * * /bin/other-job" and len(lines) == 2
    assert check("cron", **kw(env, "cron")) == []
    uninstall("cron", **kw(env, "cron"))
    assert env.run.crontab == "0 5 * * * /bin/other-job\n"


def test_cron_replaces_an_old_line_for_this_home_only(env):
    tag = f"# midstory-tick-{sch.unit_hash(env.home)}"
    env.run.crontab = f"* * * * * /old/path tick --home x {tag}\n* * * * * /x tick --home y # midstory-tick-deadbeef\n"
    install("cron", **kw(env, "cron"))
    lines = env.run.crontab.splitlines()
    assert len(lines) == 2 and "/old/path" not in env.run.crontab and "deadbeef" in env.run.crontab


def test_cron_check(env):
    assert any("no line" in p for p in check("cron", **kw(env, "cron")))  # no crontab at all
    env.run.crontab = "* * * * * /old tick # " + f"midstory-tick-{sch.unit_hash(env.home)}\n"
    assert any("different" in p and "midstory schedule install" in p for p in check("cron", **kw(env, "cron")))


def test_fake_run_never_reaches_the_real_tools(env):
    install("cron", **kw(env, "cron"))
    assert {c[0] for c in env.run.calls} == {"crontab"}


# ---------------------------------------------------------------- the Lookout service


def lookout_kw(env, **extra):
    return dict(home=env.home, unit_dir=env.units, run=env.run, lookout=True, **env.kw, **extra)


def test_render_launchd_lookout_service(env):
    files = render("launchd", home=env.home, lookout=True, **env.kw)
    assert set(files) == {sch.label(env.home) + ".plist", sch.lookout_label(env.home) + ".plist"}
    p = plistlib.loads(files[sch.lookout_label(env.home) + ".plist"].encode())
    assert p["Label"] == sch.lookout_label(env.home)
    assert p["ProgramArguments"] == [*CMD, "lookout", "--home", str(env.home), "--service"]
    assert p["RunAtLoad"] is True and p["KeepAlive"] is True
    assert p["EnvironmentVariables"] == {"PATH": PATH}
    log = str(env.home / "logs" / "lookout.log")
    assert p["StandardOutPath"] == p["StandardErrorPath"] == log
    assert set(render("launchd", home=env.home, **env.kw)) == {sch.label(env.home) + ".plist"}  # off by default


def test_render_systemd_lookout_service(env):
    files = render("systemd", home=env.home, lookout=True, **env.kw)
    h = sch.unit_hash(env.home)
    assert set(files) == {f"midstory-tick-{h}.service", f"midstory-tick-{h}.timer", f"midstory-lookout-{h}.service"}
    svc = files[f"midstory-lookout-{h}.service"]
    assert f'ExecStart="/opt/tools/midstory" "lookout" "--home" "{env.home}" "--service"' in svc
    assert f"Environment=PATH={PATH}" in svc and "Restart=always" in svc and "WantedBy=default.target" in svc
    assert f'StandardOutput=append:"{env.home}/logs/lookout.log"' in svc and "Type=oneshot" not in svc


def test_render_cron_has_no_lookout_service(env):
    assert render("cron", home=env.home, lookout=True, **env.kw) == render("cron", home=env.home, **env.kw)


def test_launchd_lookout_install_check_uninstall(env):
    written = install("launchd", **lookout_kw(env))
    assert len(written) == 2 and check("launchd", **lookout_kw(env)) == []
    gui = f"gui/{os.getuid()}"
    assert ["/bin/launchctl", "bootstrap", gui, str(env.units / (sch.lookout_label(env.home) + ".plist"))] in env.run.calls
    assert install("launchd", **lookout_kw(env)) == written  # twice equals once
    env.run.stopped.add(sch.lookout_label(env.home))
    (probs,) = check("launchd", **lookout_kw(env))
    assert "Lookout service" in probs and "not running" in probs and "midstory schedule install" in probs
    removed = uninstall("launchd", **lookout_kw(env))
    assert sorted(removed) == sorted(written) and not list(env.units.iterdir()) and not env.run.loaded


def test_launchd_lookout_missing_and_different(env):
    install("launchd", **kw(env, "launchd"))  # timer only (--no-lookout)
    assert check("launchd", **kw(env, "launchd")) == []
    probs = check("launchd", **lookout_kw(env))
    assert len(probs) == 2 and all(p.startswith("The Lookout service") for p in probs)
    assert any("is missing;" in p for p in probs) and any("is not loaded;" in p for p in probs)
    install("launchd", **lookout_kw(env))
    plist = env.units / (sch.lookout_label(env.home) + ".plist")
    plist.write_text(plist.read_text() + "<!-- edited -->")
    (probs,) = check("launchd", **lookout_kw(env))
    assert probs.startswith("The Lookout service file") and "is different from what Midstory writes now" in probs


def test_systemd_lookout_install_check_uninstall(env):
    h = sch.unit_hash(env.home)
    svc = f"midstory-lookout-{h}.service"
    written = install("systemd", **lookout_kw(env))
    assert len(written) == 3 and check("systemd", **lookout_kw(env)) == []
    assert ["systemctl", "--user", "enable", svc] in env.run.calls and ["systemctl", "--user", "restart", svc] in env.run.calls
    env.run.stopped.add(svc)
    (probs,) = check("systemd", **lookout_kw(env))
    assert "installed but not running" in probs
    removed = uninstall("systemd", **lookout_kw(env))
    assert sorted(removed) == sorted(written) and not list(env.units.iterdir())
    assert ["systemctl", "--user", "disable", svc] in env.run.calls and ["systemctl", "--user", "stop", svc] in env.run.calls


def test_systemd_no_lookout_leaves_the_service_alone(env):
    install("systemd", **kw(env, "systemd"))
    assert not [c for c in env.run.calls if any("lookout" in a for a in c)]
    assert sorted(p.suffix for p in env.units.iterdir()) == [".service", ".timer"]


def test_cron_check_and_install_say_nothing_about_the_lookout(env):
    assert install("cron", **lookout_kw(env)) == []
    assert check("cron", **lookout_kw(env)) == []


def _index(calls, *needle):
    return next(i for i, c in enumerate(calls) if all(n in c for n in needle))


@pytest.mark.parametrize("backend", ["launchd", "systemd"])
def test_uninstall_removes_the_files_before_stopping_the_lookout_service(env, backend):
    install(backend, **lookout_kw(env))
    seen = []
    real = env.run

    def run(args, **k):  # what is on disk at the moment the Lookout is stopped
        if ("bootout" in args and sch.lookout_label(env.home) in args[-1]) or "stop" in args:
            seen.append(sorted(p.name for p in env.units.iterdir()))
        return real(args, **k)

    env.run = run
    uninstall(backend, **lookout_kw(env))
    assert seen == [[]]  # stopped only after every file was removed
    env.run = real


@pytest.mark.parametrize("backend", ["launchd", "systemd"])
def test_a_deferred_lookout_stop_is_left_to_a_detached_child(env, backend):
    install(backend, **lookout_kw(env))
    spawned = []
    env.run.calls.clear()
    removed = uninstall(backend, defer_lookout=True, spawn=lambda argv, **k: spawned.append((argv, k)), **lookout_kw(env))
    assert removed and not list(env.units.iterdir())
    assert not any("stop" in c or (c[:2] == ["/bin/launchctl", "bootout"] and sch.lookout_label(env.home) in c[-1]) for c in env.run.calls)
    [(argv, k)] = spawned
    assert k["start_new_session"] is True
    assert ("stop" in argv[-1] and "midstory-lookout-" in argv[-1]) if backend == "systemd" else sch.lookout_label(env.home) in argv[-1]
    assert "sleep" in argv[-1]


def test_a_deferred_lookout_restart_is_left_to_a_detached_child(env):
    spawned = []
    install("systemd", defer_lookout=True, spawn=lambda argv, **k: spawned.append(argv), **lookout_kw(env))
    svc = f"midstory-lookout-{sch.unit_hash(env.home)}.service"
    assert ["systemctl", "--user", "restart", svc] not in env.run.calls
    [argv] = spawned
    assert "restart" in argv[-1] and svc in argv[-1]


# ---------------------------------------------------------------- launchd reload race


def _launchd_calls(env):
    return [c[1] for c in env.run.calls if c[0] == "/bin/launchctl"]


def test_bootstrap_waits_until_launchd_has_let_go(env):
    install("launchd", **kw(env, "launchd"))
    lbl = sch.label(env.home)
    lingering = {"n": 2}
    base = env.run.__call__
    order = []

    def run(args, **k):
        if args[:2] == ["/bin/launchctl", "bootout"]:
            order.append("bootout")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if args[:2] == ["/bin/launchctl", "print"] and args[-1].endswith(lbl):
            order.append("print")
            if lingering["n"] > 0:
                lingering["n"] -= 1
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=113, stdout="", stderr="")
        if args[:2] == ["/bin/launchctl", "bootstrap"]:
            order.append("bootstrap")
        return base(args, **k)

    sleeps = []
    install("launchd", **{**kw(env, "launchd"), "run": run}, sleep=sleeps.append)
    assert order == ["bootout", "print", "print", "print", "bootstrap"]
    assert sleeps == [0.2, 0.2]


def test_a_label_that_was_never_loaded_does_not_wait(env):
    sleeps = []
    install("launchd", **kw(env, "launchd"), sleep=sleeps.append)
    assert sleeps == []
    assert _launchd_calls(env) == ["bootout", "print", "bootstrap"]


def test_bootstrap_is_retried_after_an_io_error(env):
    base = env.run.__call__
    fails = {"n": 1}

    def run(args, **k):
        if args[:2] == ["/bin/launchctl", "bootstrap"] and fails["n"] > 0:
            fails["n"] -= 1
            return SimpleNamespace(returncode=5, stdout="", stderr="Bootstrap failed: 5: Input/output error")
        return base(args, **k)

    sleeps = []
    assert install("launchd", **{**kw(env, "launchd"), "run": run}, sleep=sleeps.append)
    assert sleeps == [1]


def test_bootstrap_that_always_fails_raises_launchds_message_after_retries(env):
    base = env.run.__call__
    tries = []

    def run(args, **k):
        if args[:2] == ["/bin/launchctl", "bootstrap"]:
            tries.append(args)
            return SimpleNamespace(returncode=5, stdout="", stderr="Bootstrap failed: 5: Input/output error")
        return base(args, **k)

    sleeps = []
    with pytest.raises(SchedulerError, match="Input/output error"):
        install("launchd", **{**kw(env, "launchd"), "run": run}, sleep=sleeps.append)
    assert len(tries) == 4 and sleeps == [1, 1, 1]


def test_the_deferred_lookout_script_waits_and_retries_with_quoted_arguments(env):
    spawned = []
    install("launchd", defer_lookout=True, spawn=lambda argv, **k: spawned.append(argv), **lookout_kw(env))
    [argv] = spawned
    script = argv[-1]
    lbl = sch.lookout_label(env.home)
    path = str(env.units / (lbl + ".plist"))
    assert script.startswith("/bin/sleep 2; ")
    assert f"bootout gui/{os.getuid()}/{lbl}" in script
    assert "while" in script and "launchctl print" in script and ">/dev/null 2>&1" in script and "/bin/sleep 0.2" in script
    assert "until" in script and "bootstrap" in script and "/bin/sleep 1" in script
    assert script.index("bootout") < script.index("print") < script.index("bootstrap")
    assert shlex.quote(path) in script
