"""First run (`midstory setup`): a setup-only server on loopback, a one-time link, the form, the shared init, pairing and the
hand-over to the normal Lookout. Invented data only; the only network is the test's own 127.0.0.1 server."""

import http.client
import json
import itertools
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from runner_env import NOW

from midstory import setup_actions
from midstory.cli import background, main
from midstory.cli.common import open_home
from midstory.lookout import firstrun, pairing
from midstory.lookout import server as server_mod
from midstory.lookout.server import LookoutContext, make_server
from midstory.writer import Writer

CLOCK = {"now": NOW}


@pytest.fixture
def world(tmp_path, monkeypatch):
    userhome = tmp_path / "userhome"
    userhome.mkdir()
    bare = tmp_path / "bin"
    bare.mkdir()
    monkeypatch.setenv("HOME", str(userhome))
    monkeypatch.setenv("PATH", str(bare))  # no git, no claude: nothing real is touched
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "midstory-home"))
    CLOCK["now"] = NOW
    w = type("W", (), {})()
    w.tmp, w.userhome = tmp_path, userhome
    w.home = tmp_path / "midstory-home"
    w.notes = userhome / "MyNotes"
    w.notes.mkdir()
    (w.notes / "Daily").mkdir()
    w.server = firstrun.make_setup_server(w.home, now=lambda: CLOCK["now"], discover=lambda: [w.notes, userhome / "Other<b>"])
    w.port = w.server.server_address[1]
    w.code = w.server.new_code()
    threading.Thread(target=w.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield w
    w.server.shutdown()
    w.server.server_close()


def req(w, method, path, *, body=None, headers=None, host=None, origin=True):
    h = {"Host": host or f"127.0.0.1:{w.port}"}
    data = None
    if method == "POST":
        data = urllib.parse.urlencode(body or {}, doseq=True)
        h["Content-Type"] = "application/x-www-form-urlencoded"
        if origin is True:
            h["Origin"] = f"http://{h['Host']}"
        elif origin:
            h["Origin"] = origin
    h.update(headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", w.port, timeout=10)
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"))
    conn.close()
    return out


def start(w):
    """Open the link and press the button; returns the session cookie header."""
    status, headers, page = req(w, "POST", f"/setup/{w.code}")
    assert status == 303
    return {"Cookie": headers["Set-Cookie"].split(";")[0]}


def token_of(page):
    import re

    return re.search(r'name="token" value="([^"]+)"', page).group(1)


def submit(w, cookie, **fields):
    page = req(w, "GET", "/setup", headers=cookie)[2]
    body = {"token": token_of(page), "how": "found", "found": str(w.notes), "zone": "Europe/London", "home": str(w.home), **fields}
    return req(w, "POST", "/setup/run", body=body, headers=cookie)


# ------------------------------------------------------------------------------------------------ the server and its link


def test_the_setup_server_listens_only_on_loopback(world):
    assert world.server.server_address[0] == "127.0.0.1"
    assert "host" not in firstrun.make_setup_server.__code__.co_varnames[: firstrun.make_setup_server.__code__.co_argcount]
    status, _, _ = req(world, "GET", "/setup", host="laptop.example.com")
    assert status == 421  # a foreign Host name (DNS rebinding) is refused


def test_the_link_works_once_and_opening_it_spends_nothing(world):
    status, _, page = req(world, "GET", f"/setup/{world.code}")
    assert status == 200 and "Start setting up" in page and "<script" not in page
    assert req(world, "GET", f"/setup/{world.code}")[0] == 200  # a link preview did not use it up
    assert req(world, "GET", "/setup")[0] == 401  # no session yet
    cookie = start(world)
    assert req(world, "GET", "/setup", headers=cookie)[0] == 200
    assert req(world, "POST", f"/setup/{world.code}")[0] == 401  # spent
    assert req(world, "GET", f"/setup/{world.code}")[0] == 401
    assert "already used or has expired" in req(world, "GET", f"/setup/{world.code}")[2]


def test_a_wrong_or_expired_link_is_refused(world):
    assert req(world, "POST", "/setup/" + "a" * 32)[0] == 401
    assert req(world, "POST", "/setup/short")[0] == 401
    CLOCK["now"] = NOW + timedelta(minutes=11)
    assert req(world, "GET", f"/setup/{world.code}")[0] == 401
    assert req(world, "POST", f"/setup/{world.code}")[0] == 401


def test_pages_send_a_same_origin_referrer_policy_never_no_referrer(world):
    # Chrome sends `Origin: null` on form posts when the policy is no-referrer, which the server (rightly) refuses.
    _, headers, _ = req(world, "GET", "/nope")
    assert headers["Referrer-Policy"] == "same-origin"
    assert req(world, "POST", f"/setup/{world.code}", origin="null")[0] == 403


def test_the_link_needs_a_page_press_from_the_same_origin(world):
    assert req(world, "POST", f"/setup/{world.code}", origin="http://evil.example.com")[0] == 403
    assert req(world, "POST", f"/setup/{world.code}", origin=False)[0] == 403
    assert req(world, "GET", f"/setup/{world.code}")[0] == 200  # still open: nothing was spent


def test_the_form_needs_the_session_the_token_and_the_origin(world):
    cookie = start(world)
    page = req(world, "GET", "/setup", headers=cookie)[2]
    good = {"token": token_of(page), "how": "new", "zone": "UTC", "home": str(world.home)}
    assert req(world, "POST", "/setup/run", body=good)[0] == 401  # no session cookie
    assert req(world, "POST", "/setup/run", body={**good, "token": "nope"}, headers=cookie)[0] == 403
    assert req(world, "POST", "/setup/run", body=good, headers=cookie, origin="http://evil.example.com")[0] == 403
    assert not world.home.exists()


def test_the_form_lists_found_folders_escaped(world):
    page = req(world, "GET", "/setup", headers=start(world))[2]
    assert str(world.notes) in page and "Other&lt;b&gt;" in page and "Other<b>" not in page
    assert str(world.home) in page and 'name="zone" value="UTC"' in page
    assert "Make a new notes folder for me" in page


# ------------------------------------------------------------------------------------------------ making the home


def test_submitting_makes_the_home_as_init_does_and_pairs_the_browser(world, tmp_path):
    cookie = start(world)
    status, headers, _ = submit(world, cookie)
    assert status == 303 and headers["Location"] == "/setup" and world.server.handover == world.home
    device = headers["Set-Cookie"]
    assert device.startswith(pairing.COOKIE + "=") and "HttpOnly" in device and "SameSite=Strict" in device

    # the same call `midstory init` makes, into a second folder, gives the same files and the same config
    other, notes2 = tmp_path / "other-home", tmp_path / "notes2"
    (notes2 / "Daily").mkdir(parents=True)
    setup_actions.init_home(other, vault=notes2, managed=False, zone="Europe/London")

    def names(root):
        return {
            ("asks/open/ASK" if p.parent.name == "open" else p.relative_to(root).as_posix()) for p in root.rglob("*")
            if ".git" not in p.relative_to(root).parts and not p.name.startswith(("pairing-codes", "lookout-"))
        }

    assert names(world.home) == names(other)  # (a set: three asks, one per module, show as one name)
    swapped = (other / "config.toml").read_text().replace(str(notes2.resolve()), str(world.notes.resolve()))
    assert (world.home / "config.toml").read_text() == swapped
    assert sorted(p.name for p in (world.home / "asks" / "open").glob("*.json")) and len(list((world.home / "asks" / "open").glob("*.json"))) == len(list((other / "asks" / "open").glob("*.json")))
    opened = open_home(world.home)
    assert opened.config.zone == "Europe/London" and opened.config.notes_root == world.notes.resolve()
    assert (world.notes / ".midstory-writer").exists()

    token = device.split(";")[0].split("=", 1)[1]
    assert pairing.check_device(world.home, token)  # this browser is paired to the new home


def test_after_the_home_is_made_the_same_port_serves_the_normal_lookout_on_setup(world):
    cookie = start(world)
    _, headers, _ = submit(world, cookie, how="new", found="")
    device = {"Cookie": headers["Set-Cookie"].split(";")[0]}
    deadline = time.time() + 5
    while world.server.handover is None and time.time() < deadline:
        time.sleep(0.02)
    world.server.shutdown()  # (already stopping; returns once the loop has ended)
    home = open_home(world.home)
    ctx = LookoutContext(handlers=home.handlers, jobs=lambda: {}, writer=lambda: Writer(world.home), now=lambda: NOW)
    real = make_server(world.home, ctx, "127.0.0.1", world.port, (), sock=world.server.socket)
    threading.Thread(target=real.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        assert real.server_address[1] == world.port
        status, _, page = req(world, "GET", "/setup", headers=device)
        assert status == 200 and "What Midstory found" in page and "The home opens" in page
        assert req(world, "GET", "/setup", headers=cookie)[0] == 401  # the setup session means nothing to the Lookout
    finally:
        real.shutdown()
    assert (world.home / "notes" / "Daily").is_dir()  # "make a new notes folder" made a managed one


@pytest.mark.parametrize(
    "fields",
    [
        {"how": "typed", "typed": "/", "found": ""},
        {"how": "typed", "typed": "~", "found": ""},
        {"how": "typed", "typed": "missing-folder", "found": ""},
        {"how": "typed", "typed": "", "found": ""},
        {"how": "found", "found": ""},
        {"how": "bogus"},
        {"how": "new", "zone": "Not/AZone"},
        {"how": "new", "home": "/"},
        {"how": "new", "home": "~"},
        {"how": "new", "home": ""},
        {"how": "typed", "typed": "<script>alert(1)</script>", "found": ""},
    ],
)
def test_a_bad_form_is_refused_with_a_sentence_and_can_be_retried(world, fields):
    cookie = start(world)
    status, _, page = submit(world, cookie, **fields)
    assert status == 200 and 'class="notice error"' in page and "<script>alert" not in page
    assert not world.home.exists() and world.server.handover is None
    assert submit(world, cookie, how="new", found="")[0] == 303  # the session still works: retry with a good answer


def test_a_typed_notes_folder_inside_the_new_home_is_refused(world):
    cookie = start(world)
    (world.home / "inside").mkdir(parents=True)
    status, _, page = submit(world, cookie, how="typed", typed=str(world.home / "inside"), found="")
    assert 'class="notice error"' in page and "inside the Midstory home" in page


def test_a_home_that_already_exists_is_not_overwritten(world):
    world.home.mkdir()
    (world.home / "config.toml").write_text("schema = 'x'\n")
    status, _, page = submit(world, start(world))
    assert "There is already a Midstory home" in page and (world.home / "config.toml").read_text() == "schema = 'x'\n"


# ------------------------------------------------------------------------------------------------ finding notes folders


def test_discovery_is_bounded_and_never_follows_links(tmp_path):
    base = tmp_path / "h"
    (base / "a" / "b" / ".obsidian").mkdir(parents=True)  # depth 2: found
    (base / "a" / "b" / "c" / ".obsidian").mkdir(parents=True)  # depth 3: found
    (base / "a" / "b" / "c" / "d" / ".obsidian").mkdir(parents=True)  # depth 4: too deep
    (base / ".hidden" / "x" / ".obsidian").mkdir(parents=True)  # hidden folders are not searched
    (base / "Library" / "x" / ".obsidian").mkdir(parents=True)  # nor is Library
    outside = tmp_path / "elsewhere"
    (outside / ".obsidian").mkdir(parents=True)
    (outside / "deep" / ".obsidian").mkdir(parents=True)
    (base / "link").symlink_to(outside, target_is_directory=True)
    (base / "Notes").symlink_to(outside, target_is_directory=True)  # a linked ~/Notes is skipped too
    found = setup_actions.discover_notes_folders(base)
    assert found == [base / "a" / "b", base / "a" / "b" / "c"]


def test_discovery_adds_the_usual_folders(tmp_path):
    base = tmp_path / "h"
    (base / "Notes").mkdir(parents=True)
    (base / "Documents" / "Notes").mkdir(parents=True)
    (base / "Documents" / "Other").mkdir(parents=True)
    assert setup_actions.discover_notes_folders(base) == [base / "Documents" / "Notes", base / "Notes"]


def test_discovery_finds_obsidian_icloud_folders_on_a_mac(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    base = tmp_path / "h"
    vault = base / "Library" / "Mobile Documents" / "iCloud~md~obsidian" / "Documents" / "Vault One"
    vault.mkdir(parents=True)
    assert setup_actions.discover_notes_folders(base) == [vault]
    monkeypatch.setattr("sys.platform", "linux")
    assert setup_actions.discover_notes_folders(base) == []


def test_discovery_stops_when_the_time_is_up(tmp_path):
    base = tmp_path / "h"
    for i in range(5):
        (base / f"d{i}" / ".obsidian").mkdir(parents=True)
    ticks = itertools.count(0, 10)  # every look at the clock is 10 seconds later
    assert setup_actions.discover_notes_folders(base, seconds=3, clock=lambda: next(ticks)) == []


def test_check_folder_refusals(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    (tmp_path / "me").mkdir()
    ok = tmp_path / "fine"
    ok.mkdir()
    assert setup_actions.check_folder(ok) == ok.resolve()
    for bad in ("", "/", str(tmp_path / "me"), str(tmp_path / "nope"), "a\x00b"):
        with pytest.raises(Exception):
            setup_actions.check_folder(bad)
    with pytest.raises(Exception):
        setup_actions.check_folder(ok, keep_out=tmp_path)
    (tmp_path / "f").write_text("x")
    with pytest.raises(Exception):
        setup_actions.check_folder(tmp_path / "f")


# ------------------------------------------------------------------------------------------------ the commands


def test_setup_with_a_home_opens_the_lookout_instead(world, monkeypatch, capsys):
    (world.home).mkdir()
    (world.home / "config.toml").write_text("x")
    seen = []
    monkeypatch.setattr(background, "_lookout_open", lambda args: seen.append(args.home) or 0)
    assert main(["setup"]) == 0 and seen == [world.home] and "already a Midstory home" in capsys.readouterr().out


def test_lookout_open_without_a_home_starts_first_run(world, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(background, "_first_run", lambda home, port=0: seen.append(home) or 0)
    assert main(["lookout", "open"]) == 0 and seen == [world.home]
    assert "no Midstory home yet" in capsys.readouterr().out


def test_midstory_setup_end_to_end(world, monkeypatch, capsys):
    world.server.shutdown()
    world.server.server_close()
    urls, started, result = [], [], []
    monkeypatch.setattr(background, "_open_in_browser", lambda url: urls.append(url) or True)
    real_make = server_mod.make_server
    monkeypatch.setattr(server_mod, "make_server", lambda *a, **k: started.append(real_make(*a, **k)) or started[-1])
    monkeypatch.setattr(setup_actions, "discover_notes_folders", lambda: [world.notes])
    thread = threading.Thread(target=lambda: result.append(main(["setup"])), daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not urls and time.time() < deadline:
        time.sleep(0.02)
    link = urllib.parse.urlsplit(urls[0])
    assert link.hostname == "127.0.0.1" and link.path.startswith("/setup/")
    world.port = link.port
    world.code = link.path.rsplit("/", 1)[1]
    cookie = start(world)
    status, headers, _ = submit(world, cookie)
    assert status == 303
    deadline = time.time() + 10
    while not started and time.time() < deadline:
        time.sleep(0.02)
    device = {"Cookie": headers["Set-Cookie"].split(";")[0]}
    status, _, page = req(world, "GET", "/setup", headers=device)
    assert status == 200 and "What Midstory found" in page
    started[0].shutdown()
    thread.join(10)
    assert result == [0] and open_home(world.home).config.zone == "Europe/London"
    assert "This browser is paired" in capsys.readouterr().out


def test_setup_with_a_home_uses_the_configured_port_not_zero(world, monkeypatch, capsys):
    from midstory.cli import background as bg

    world.home.mkdir()
    (world.home / "config.toml").write_text(f"schema = 'midstory.config/1'\n[notes]\nroot = '{world.notes}'\n[lookout]\nport = 8123\n")
    opened = []
    monkeypatch.setattr(bg, "_open_in_browser", lambda url: opened.append(url) or True)
    monkeypatch.setattr(bg, "_lookout_is_up", lambda host, port: True)
    assert main(["setup"]) == 0
    assert opened and opened[0].startswith("http://127.0.0.1:8123/pair/")


def test_setup_app_prints_one_json_line_and_opens_no_browser(world, monkeypatch, capsys):
    world.server.shutdown()
    world.server.server_close()
    started, result, out = [], [], []
    monkeypatch.setattr(background, "_open_in_browser", lambda url: pytest.fail("the app shows the page itself"))
    real_make = server_mod.make_server
    monkeypatch.setattr(server_mod, "make_server", lambda *a, **k: started.append(real_make(*a, **k)) or started[-1])
    monkeypatch.setattr(setup_actions, "discover_notes_folders", lambda: [world.notes])
    thread = threading.Thread(target=lambda: result.append(main(["setup", "--app"])), daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not out and time.time() < deadline:
        text = capsys.readouterr().out
        if text:
            out.append(text)
        time.sleep(0.02)
    lines = "".join(out).splitlines()
    assert len(lines) == 1
    info = json.loads(lines[0])
    assert set(info) == {"link", "port"}
    link = urllib.parse.urlsplit(info["link"])
    assert link.hostname == "127.0.0.1" and link.port == info["port"] and link.path.startswith("/setup/")
    world.port = info["port"]
    world.code = link.path.rsplit("/", 1)[1]
    cookie = start(world)  # the link answers against the running server
    status, headers, _ = submit(world, cookie)
    assert status == 303
    deadline = time.time() + 10
    while not started and time.time() < deadline:
        time.sleep(0.02)
    started[0].shutdown()
    thread.join(10)
    assert result == [0]


def test_setup_app_with_a_home_prints_no_json_and_exits_1(world, capsys):
    world.home.mkdir()
    (world.home / "config.toml").write_text("x")
    assert main(["setup", "--app"]) == 1
    assert capsys.readouterr().out == ""


def test_the_first_run_page_gives_the_new_home_the_claude_md(world):
    from midstory.cli.session import plugin_dir

    cookie = start(world)
    assert submit(world, cookie)[0] == 303
    template = (plugin_dir() / "templates" / "home-CLAUDE.md").read_text(encoding="utf-8")
    assert (world.home / "CLAUDE.md").read_text(encoding="utf-8") == template


def test_the_setup_pages_browser_is_named_for_what_it_is_not_as_a_second_computer(world):
    cookie = start(world)
    submit(world, cookie)
    names = [d["name"] for d in pairing.list_devices(world.home)]
    assert len(names) == 1 and names[0].startswith("Midstory setup page")


def test_setup_device_names():
    from midstory.lookout.firstrun import setup_device_name

    mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
    assert setup_device_name(mac) == "Midstory setup page - Mac"
    assert setup_device_name("Mozilla/5.0 (X11; Linux x86_64) Firefox/120.0") == "Midstory setup page - Firefox on Linux"
    assert setup_device_name(None) == "Midstory setup page"
