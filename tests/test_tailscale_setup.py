"""`midstory lookout tailscale`, with a fake Tailscale and invented names. No network, no real Tailscale, no real home."""

import json

import pytest

from midstory import tailscale_setup as ts
from midstory.cli import main
from midstory.errors import MidstoryError

NAME = "laptop.example.ts.net"
TOOL = "/fake/tailscale"
STATUS = json.dumps({"BackendState": "Running", "Self": {"DNSName": NAME + "."}})
OURS = json.dumps({"TCP": {"443": {"HTTPS": True}}, "Web": {NAME + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}})
OTHER = json.dumps({"TCP": {"443": {"HTTPS": True}}, "Web": {NAME + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})
LINK = "https://login.tailscale.com/f/serve?node=n123"
BASE = 'schema = "midstory.config/1"\n[notes]\nroot = "{root}"\n'


class Fake:
    """A scripted `tailscale`: answers by subcommand, and keeps every command it was given."""

    def __init__(self, status=STATUS, serve_status="{}", serve=None):
        self.calls = []
        self.status = ts.Run(0, status) if isinstance(status, str) else status
        self.serve_status = ts.Run(0, serve_status) if isinstance(serve_status, str) else serve_status
        self.serve = serve or ts.Run(0, "Available within your tailnet")

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        assert timeout > 0
        if argv[1:3] == ["serve", "status"]:
            return self.serve_status
        if argv[1] == "serve":
            return self.serve
        return self.status

    def serve_calls(self):
        return [a for a, _ in self.calls if a[1:3] == ["serve", "--bg"]]


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    (tmp_path / "notes").mkdir()
    (h / "config.toml").write_text((BASE + "\n# my comment\n[time]\nzone = 'UTC'\n").replace("{root}", str(tmp_path / "notes")))
    return h


def run(home, fake, **kw):
    kw.setdefault("find", lambda: TOOL)
    return ts.setup(home, 8765, run=fake, **kw)


def hosts(home):
    from midstory import config
    return config.load(home).lookout_allowed_hosts


def test_ok_serves_and_adds_the_name_and_restarts(home):
    fake, restarted = Fake(), []
    r = run(home, fake, restart=lambda: restarted.append(1) or True)
    assert (r.status, r.host, r.base) == ("ok", NAME, "https://" + NAME)
    assert fake.serve_calls() == [[TOOL, "serve", "--bg", "8765"]]
    assert hosts(home) == (NAME,) and restarted == [1]


def test_config_is_edited_in_place_and_idempotent(home):
    before = (home / "config.toml").read_text()
    run(home, Fake())
    after = (home / "config.toml").read_text()
    assert after == before + f'\n[lookout]\nallowed_hosts = ["{NAME}"]\n'
    run(home, Fake(serve_status=OURS))
    assert (home / "config.toml").read_text() == after


@pytest.mark.parametrize("body,expect", [
    ("[lookout]\nport = 9000\n[time]\n", '[lookout]\nallowed_hosts = ["{n}"]\nport = 9000\n[time]\n'),
    ("[lookout]\nallowed_hosts = []  # none\n", '[lookout]\nallowed_hosts = ["{n}"]  # none\n'),
    ('[lookout]\nallowed_hosts = ["a.example.com"]\nport = 9000\n', '[lookout]\nallowed_hosts = ["{n}", "a.example.com"]\nport = 9000\n'),
    ('[lookout]\nallowed_hosts = [\n  "a.example.com"\n]\n', '[lookout]\nallowed_hosts = [\n  "{n}",\n  "a.example.com"\n]\n'),
    ('[lookout]\nallowed_hosts = [ "a.example.com",\n  "b.example.com"\n]\n',
     '[lookout]\nallowed_hosts = ["{n}", "a.example.com",\n  "b.example.com"\n]\n'),
])
def test_edits_keep_other_lines(home, body, expect):
    head = (home / "config.toml").read_text().replace("[time]\nzone = 'UTC'\n", "")
    (home / "config.toml").write_text(head + body)
    assert ts.add_allowed_host(home, NAME) is True
    assert (home / "config.toml").read_text() == head + expect.replace("{n}", NAME)
    assert ts.add_allowed_host(home, NAME) is False


def test_an_edit_that_would_break_the_file_writes_nothing(home):
    (home / "config.toml").write_text((home / "config.toml").read_text() + "lookout = { port = 9000 }\n")
    before = (home / "config.toml").read_bytes()
    with pytest.raises(MidstoryError):
        ts.add_allowed_host(home, NAME)
    assert (home / "config.toml").read_bytes() == before


def test_not_installed(home):
    r = ts.setup(home, 8765, run=Fake(), find=lambda: None)
    assert r.status == "not_installed" and "Install Tailscale" in r.message


def test_find_tailscale_order():
    assert ts.find_tailscale(which=lambda n: "/usr/bin/tailscale") == "/usr/bin/tailscale"
    assert ts.find_tailscale(which=lambda n: None, exists=lambda p: True, platform="darwin") == ts.MAC_TAILSCALE
    assert ts.find_tailscale(which=lambda n: None, exists=lambda p: True, platform="linux") is None


@pytest.mark.parametrize("status", [
    ts.Run(1, "", "not running"), ts.Run(-1, "", "", timed_out=True), "not json",
    json.dumps({"BackendState": "NeedsLogin", "Self": {"DNSName": NAME + "."}}),
])
def test_not_signed_in(home, status):
    fake = Fake(status=status)
    assert run(home, fake).status == "not_signed_in"
    assert not fake.serve_calls()


@pytest.mark.parametrize("dns", ["", "laptop.example.com.", ".ts.net.", "laptop"])
def test_no_name(home, dns):
    r = run(home, Fake(status=json.dumps({"BackendState": "Running", "Self": {"DNSName": dns}})))
    assert r.status == "no_name" and "MagicDNS" in r.message


def test_already_served_skips_serve(home):
    fake = Fake(serve_status=OURS)
    assert run(home, fake).status == "ok"
    assert not fake.serve_calls() and hosts(home) == (NAME,)


def test_something_else_on_443_changes_nothing(home):
    before = (home / "config.toml").read_bytes()
    for other in (OTHER, json.dumps({"TCP": {"443": {"TCPForward": "127.0.0.1:22"}}})):
        fake, restarted = Fake(serve_status=other), []
        r = run(home, fake, restart=lambda: restarted.append(1))
        assert r.status == "port_in_use" and not fake.serve_calls() and not restarted
    assert (home / "config.toml").read_bytes() == before


def _with(base, **extra):
    return json.dumps({**json.loads(base), **extra})


@pytest.mark.parametrize("serve_status", [
    _with(OURS, AllowFunnel={NAME + ":443": True}),
    _with(OTHER, AllowFunnel={NAME + ":443": True}),
    _with(OURS, AllowFunnel={"other.example.ts.net:8443": True}),
    json.dumps({"AllowFunnel": {NAME + ":443": True}}),  # funnel on with nothing on 443: still a stop
])
def test_funnel_on_stops_and_changes_nothing(home, serve_status):
    before = (home / "config.toml").read_bytes()
    fake, restarted = Fake(serve_status=serve_status), []
    r = run(home, fake, restart=lambda: restarted.append(1))
    assert r.status == "funnel_on" and "Funnel" in r.message
    assert not fake.serve_calls() and not restarted and (home / "config.toml").read_bytes() == before


def test_funnel_false_is_fine(home):
    r = run(home, Fake(serve_status=_with(OURS, AllowFunnel={NAME + ":443": False})))
    assert r.status == "ok" and hosts(home) == (NAME,)


@pytest.mark.parametrize("out", ["not json", "[1, 2]", '"text"', "42"])
def test_output_that_is_not_json_stops_without_serving(home, out):
    fake = Fake(serve_status=out)
    r = run(home, fake)
    assert r.status == "failed" and not fake.serve_calls() and hosts(home) == ()


@pytest.mark.parametrize("out", ["", "  \n", "null", "{}"])
def test_blank_null_or_empty_means_nothing_served(home, out):
    fake = Fake(serve_status=out)
    assert run(home, fake).status == "ok" and len(fake.serve_calls()) == 1


@pytest.mark.parametrize("fg", [{"s1": {"TCP": {"443": {"HTTPS": True}}}}, {"s1": {"TCP": {"8080": {}}}}])
def test_a_foreground_serve_counts_as_other(home, fg):
    fake = Fake(serve_status=json.dumps({"Foreground": fg}))
    assert run(home, fake).status == "port_in_use" and not fake.serve_calls()


@pytest.mark.parametrize("bad", [
    {"Web": {NAME + ":99999": {}}}, {"Web": {NAME + ":abc": {}}}, {"Web": {"[": {}}}, {"TCP": {"443": None}},
    {"TCP": []}, {"Web": "x"}, {"AllowFunnel": "yes"},
])
def test_unreadable_shapes_are_failed_not_a_traceback(home, bad):
    fake = Fake(serve_status=json.dumps(bad))
    r = run(home, fake)
    assert r.status == "failed" and not fake.serve_calls()


def test_a_failed_serve_status_call_is_not_called_port_in_use(home):
    for bad in (ts.Run(1, "", "boom"), ts.Run(-1, "", "", timed_out=True)):
        fake = Fake(serve_status=bad)
        r = run(home, fake)
        assert r.status == "failed" and "already serves" not in r.message and not fake.serve_calls()


def test_a_config_that_cannot_be_edited_stops_before_serve_runs(home):
    (home / "config.toml").write_text((home / "config.toml").read_text() + "lookout = { port = 9000 }\n")
    fake = Fake()
    r = run(home, fake)
    assert r.status == "config_failed" and not fake.serve_calls()


def test_without_a_service_the_ok_message_says_to_restart_by_hand(home):
    assert "restart" in run(home, Fake(), restart=lambda: False).message.lower()
    assert "restart" not in run(home, Fake(serve_status=OURS), restart=lambda: True).message.lower()


def test_a_link_with_a_control_character_is_refused():
    assert ts.enable_link("https://login.tailscale.com/f/serve\x1b[31m?x=1") == ""
    assert ts.enable_link("https://login.tailscale.com/f/serve\x07") == ""
    assert ts.enable_link(LINK) == LINK


def test_needs_enabling_returns_only_a_tailscale_link(home):
    fake = Fake(serve=ts.Run(-1, f"Serve is not enabled on your tailnet.\nTo enable, visit:\n  {LINK}\n", timed_out=True))
    r = run(home, fake)
    assert (r.status, r.link) == ("needs_enabling", LINK)
    assert hosts(home) == ()


@pytest.mark.parametrize("bad", ["https://login.tailscale.com.evil.example/f/serve", "https://evil.example/?u=login.tailscale.com",
                                 "http://login.tailscale.com/f/serve", "https://login.tailscale.com" + "@evil.example/x"])
def test_other_links_are_never_returned(home, bad):
    assert ts.enable_link(bad) == ""
    r = run(home, Fake(serve=ts.Run(-1, f"enable it: {bad}", timed_out=True)))
    assert r.status == "failed" and not r.link


def test_serve_timeout_and_error(home):
    assert run(home, Fake(serve=ts.Run(-1, "", "", timed_out=True))).status == "failed"
    r = run(home, Fake(serve=ts.Run(1, "", "boom")))
    assert r.status == "failed" and "boom" in r.message and hosts(home) == ()


def test_every_call_has_a_timeout(home):
    fake = Fake()
    run(home, fake)
    assert len(fake.calls) == 3 and all(0 < t <= 30 for _, t in fake.calls)


def test_dry_run_changes_nothing(home):
    before = (home / "config.toml").read_bytes()
    fake, restarted = Fake(), []
    r = run(home, fake, dry_run=True, restart=lambda: restarted.append(1))
    assert r.status == "ok" and r.would and any("serve --bg 8765" in w for w in r.would)
    assert not fake.serve_calls() and not restarted and (home / "config.toml").read_bytes() == before


def test_a_failed_restart_is_said(home):
    def boom():
        raise MidstoryError("Restarting x failed.")
    r = run(home, Fake(), restart=boom)
    assert r.status == "failed" and "midstory schedule restart" in r.message and hosts(home) == (NAME,)


def test_no_funnel_command_can_be_built():
    for args in (("funnel", "8765"), ("serve", "funnel", "on"), ("serve", "--funnel", "8765"), ("up",), ()):
        with pytest.raises(MidstoryError):
            ts.build_command(TOOL, *args)
    assert ts.build_command(TOOL, "serve", "--bg", "8765") == [TOOL, "serve", "--bg", "8765"]


def test_the_only_commands_run_are_status_and_serve(home):
    fake = Fake()
    run(home, fake)
    assert all("funnel" not in " ".join(a) and a[1] in ("status", "serve") for a, _ in fake.calls)


def test_the_command_prints_json_and_text(home, monkeypatch, capsys):
    monkeypatch.setattr(ts, "setup", lambda h, p, **kw: ts.Result("ok", "Fine.", host=NAME, base="https://" + NAME))
    assert main(["lookout", "tailscale", "--json", "--home", str(home)]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "message": "Fine.", "host": NAME, "base": "https://" + NAME}
    monkeypatch.setattr(ts, "setup", lambda h, p, **kw: ts.Result("not_installed", "Install it."))
    assert main(["lookout", "tailscale", "--home", str(home)]) == 1
    assert "Install it." in capsys.readouterr().out


# ---------------------------------------------------------------- after the pre-release review


def test_a_renamed_mac_puts_the_new_name_first_so_pairing_uses_it(home):
    old = "old-mac.example.ts.net"
    (home / "config.toml").write_text((home / "config.toml").read_text() + f'[lookout]\nallowed_hosts = ["{old}"]\n')
    r = run(home, Fake())
    assert r.status == "ok" and "can now pair" in r.message
    assert hosts(home) == (NAME, old)


def test_a_name_already_listed_but_not_first_says_pairing_uses_the_other(home):
    old = "old-mac.example.ts.net"
    (home / "config.toml").write_text((home / "config.toml").read_text() + f'[lookout]\nallowed_hosts = ["{old}", "{NAME}"]\n')
    r = run(home, Fake())
    assert r.status == "ok" and old in r.message and "front" in r.message and "can now pair" not in r.message
    assert hosts(home) == (old, NAME)


@pytest.mark.parametrize("odd", ["https://[x", LINK.replace(".com/", ".com:99999/")])
def test_an_address_urlparse_cannot_read_is_no_link_not_a_traceback(home, odd):
    assert ts.enable_link(odd) == ""
    assert ts.enable_link(f"{odd} then {LINK}") == LINK
    r = run(home, Fake(serve=ts.Run(-1, f"Serve is not enabled. To enable, visit: {odd}", timed_out=True)))
    assert r.status == "failed" and not r.link


def test_a_failed_config_write_after_serve_says_serve_is_on(home, monkeypatch):
    def boom(home, new):
        raise OSError("disk full")
    monkeypatch.setattr(ts, "write_allowed_host", boom)
    fake = Fake()
    r = run(home, fake)
    assert fake.serve_calls() and r.status == "config_failed"
    assert "Tailscale now serves the Lookout" in r.message and "disk full" not in r.message and hosts(home) == ()


def test_an_edit_made_while_serve_ran_is_kept(home):
    class Slow(Fake):
        def __call__(self, argv, timeout):
            if argv[1:3] == ["serve", "--bg"]:  # the person edits config.toml while `tailscale serve` runs
                (home / "config.toml").write_text((home / "config.toml").read_text() + "# added meanwhile\n")
            return super().__call__(argv, timeout)
    r = run(home, Slow())
    assert r.status == "ok" and "# added meanwhile" in (home / "config.toml").read_text() and hosts(home) == (NAME,)


def test_a_config_broken_while_serve_ran_writes_nothing(home):
    class Breaks(Fake):
        def __call__(self, argv, timeout):
            if argv[1:3] == ["serve", "--bg"]:
                (home / "config.toml").write_text((home / "config.toml").read_text() + "this is not toml\n")
            return super().__call__(argv, timeout)
    r = run(home, Breaks())
    assert r.status == "config_failed" and "Tailscale now serves the Lookout" in r.message
    assert (home / "config.toml").read_text().endswith("this is not toml\n")


@pytest.mark.parametrize("backend,unit", [("launchd", "kickstart"), ("systemd", "restart")])
def test_the_setup_restarts_only_the_lookout_not_the_timer(tmp_path, backend, unit):
    from types import SimpleNamespace

    from midstory import scheduler
    calls = []
    run_ = lambda argv, *a, **k: calls.append(list(argv)) or SimpleNamespace(returncode=0, stdout="", stderr="")  # noqa: E731
    both = scheduler.restart(backend, home=tmp_path, run=run_, lookout=True)
    only = scheduler.restart(backend, home=tmp_path, run=run_, lookout=True, timer=False)
    assert len(both) == 2 and only == [both[1]]
    assert all(unit in " ".join(c) for c in calls) and len(calls) == 3
