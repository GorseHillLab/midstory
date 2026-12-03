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
    ('[lookout]\nallowed_hosts = ["a.example.com"]\nport = 9000\n', '[lookout]\nallowed_hosts = ["a.example.com", "{n}"]\nport = 9000\n'),
    ('[lookout]\nallowed_hosts = [\n  "a.example.com"\n]\n', '[lookout]\nallowed_hosts = [\n  "a.example.com",\n  "{n}",\n]\n'),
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
