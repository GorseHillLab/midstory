"""The Lookout's setup pages (Setup, Sources, Privacy, Jobs): who may use them, that every button calls the shared function,
and that no secret ever comes back out. Invented data only; the only network is the test's own 127.0.0.1 server."""

import http.client
import json
import re
import stat
import threading
import urllib.parse
from types import SimpleNamespace

import pytest
from lookout_html import assert_no_inline_code
from runner_env import NOW, Env

from midstory import asks, jobstate, overrides, scheduler, setup_actions
from midstory.cli import common
from midstory.cli import setup as cli_setup
from midstory.feeds import audio as audio_feed
from midstory.feeds import calendar as calendar_feed
from midstory.lookout import pages_setup, pairing
from midstory.lookout import server as server_mod
from midstory.lookout.server import LookoutContext, make_server
from midstory.writer import Writer

LINK = "https://calendar.example.com/private/abc123secret/basic.ics"
TOPIC = "https://ntfy.example.com/pat-example-topic-xyz"
TAILNET = "laptop.example.com"
JOB = "meeting-notes.daily"
REMOTE = "192.0.2.77"  # a documentation-only address: never this computer


class Lk:
    pass


@pytest.fixture
def lk(tmp_path, monkeypatch):
    userhome = tmp_path / "userhome"
    userhome.mkdir()
    monkeypatch.setenv("HOME", str(userhome))
    bare = tmp_path / "bin"
    bare.mkdir()
    monkeypatch.setenv("PATH", str(bare))  # no claude, no whisper, nothing on this machine
    e = Lk()
    e.env = Env(tmp_path)
    e.home = e.env.home
    e.tmp = tmp_path
    e.userhome = userhome
    e.calls = []
    monkeypatch.setattr(scheduler, "resolve_backend", lambda *a, **k: "launchd")
    monkeypatch.setattr(scheduler, "install", lambda backend, **kw: e.calls.append(("install", backend, kw)) or ["a-unit-file"])
    monkeypatch.setattr(scheduler, "uninstall", lambda backend, **kw: e.calls.append(("uninstall", backend, kw)) or ["a-unit-file"])
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: [])
    monkeypatch.setattr(scheduler, "prove_command", lambda *a, **k: None)  # no real subprocess inside a request
    monkeypatch.setattr(calendar_feed, "refresh", lambda home, now=None, **k: e.calls.append(("refresh", now)) or [])
    opened = common.open_home(e.home)
    ctx = LookoutContext(
        handlers=opened.handlers, jobs=lambda: {JOB: jobstate.get_state(e.home, JOB)}, writer=lambda: Writer(e.home), now=lambda: NOW
    )
    scheduler.write_runtime_stamp(e.home)  # already stamped when the server starts, so installing from a page does not stop it
    e.server = make_server(e.home, ctx, port=0, allowed_hosts=(TAILNET,))
    e.port = e.server.server_port
    token = pairing.use_code(e.home, pairing.new_code(e.home, NOW), "Test browser", NOW)
    e.cookie = f"{pairing.COOKIE}={token}"
    threading.Thread(target=e.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield e
    e.server.shutdown()
    e.server.server_close()


def req(e, method, path, *, body=None, headers=None, host=None, paired=True, origin=True, token=True):
    host = host or f"127.0.0.1:{e.port}"
    h = {"Host": host}
    if paired:
        h["Cookie"] = e.cookie
    data = None
    if method == "POST":
        fields = dict(body or {})
        if token:
            fields.setdefault("token", e.server.token)
        data = urllib.parse.urlencode(fields, doseq=True)
        h["Content-Type"] = "application/x-www-form-urlencoded"
        if origin is True:
            h["Origin"] = ("https://" if host == TAILNET else "http://") + host
        elif origin:
            h["Origin"] = origin
    h.update(headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=10)
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"))
    conn.close()
    return out


def post(e, path, body=None, **kw):
    """POST, follow the redirect, and return (status of the POST, headers of the POST, the page it lands on)."""
    status, headers, text = req(e, "POST", path, body=body, **kw)
    if status == 303:
        host = kw.get("host")
        return status, headers, req(e, "GET", headers["Location"], host=host)[2]
    return status, headers, text


def from_phone(monkeypatch):
    monkeypatch.setattr(server_mod._Handler, "_client_ip", lambda self: REMOTE)


PAGES = ["/setup", "/sources", "/privacy", "/jobs"]
POSTS = {
    "/setup/timers/install": {}, "/setup/timers/remove": {}, "/setup/demo": {}, "/setup/claude-check": {},
    "/sources/calendar/add": {"link": LINK}, "/sources/calendar/refresh": {}, "/sources/calendar/remove": {},
    "/sources/transcripts/set": {"path": "x", "app": "generic"}, "/sources/transcripts/sync": {},
    "/sources/audio/set": {"path": "x"}, "/sources/audio/run": {},
    "/sources/voice/set": {"enabled": "1"},
    "/sources/notify/set": {"topic": TOPIC}, "/sources/notify/remove": {},
    "/privacy/save": {"kind": "notes", "dest": "claude"}, "/jobs/state": {"job": JOB, "state": "live"},
}


def untouched(e):
    """Nothing a setup action changes exists yet."""
    sources = e.home / "state" / "sources.json"
    return (
        not e.calls
        and not sources.exists()
        and not (e.home / "secrets").exists()
        and not (e.home / "state" / "overrides.json").exists()
        and not list((e.home / "asks" / "open").glob("*.json"))
        and jobstate.get_state(e.home, JOB) == "shadow"
    )


# ------------------------------------------------------------------------------------------------ the gate


def test_every_setup_route_is_covered_by_these_tests():
    assert set(POSTS) == set(pages_setup.ACTIONS)
    assert set(PAGES) == set(pages_setup.PAGES)


@pytest.mark.parametrize("path", PAGES)
def test_unpaired_device_gets_nothing(lk, path):
    status, _, page = req(lk, "GET", path, paired=False)
    assert status == 401 and "isn't paired" in page and "<form" not in page and "Sources" not in page.replace("Not paired", "")


@pytest.mark.parametrize("path", sorted(POSTS))
def test_unpaired_post_is_refused_and_changes_nothing(lk, path):
    assert req(lk, "POST", path, body=POSTS[path], paired=False)[0] == 401
    assert untouched(lk)


@pytest.mark.parametrize("path", PAGES)
def test_each_page_renders_with_tabs_and_forms_on_this_computer(lk, path):
    status, headers, page = req(lk, "GET", path)
    assert status == 200 and "script-src 'self'" in headers["Content-Security-Policy"]
    assert_no_inline_code(page, path)
    assert all(f'href="{p}"' in req(lk, "GET", "/more")[2] for p in ["/jobs", "/sources", "/privacy", "/setup"])  # on More
    assert "Change this on your computer" not in page
    assert 'name="token"' in page and 'method="post"' in page


@pytest.mark.parametrize("path", PAGES)
def test_from_a_phone_the_pages_are_read_only(lk, monkeypatch, path):
    from_phone(monkeypatch)
    status, _, page = req(lk, "GET", path)
    assert status == 200 and "Change this on your computer" in page and "except the theme" in page
    page = without_theme_form(page)
    assert 'method="post"' not in page and 'name="token"' not in page


def without_theme_form(page):
    """The theme picker is a display preference a phone may use; every other form is local-only."""
    return re.sub(r'<form[^>]*action="/theme".*?</form>', "", page, flags=re.S)


@pytest.mark.parametrize("path", PAGES)
def test_with_a_tailscale_host_the_pages_are_read_only(lk, path):
    status, _, page = req(lk, "GET", path, host=TAILNET)
    assert status == 200 and "Change this on your computer" in page and 'method="post"' not in without_theme_form(page)


@pytest.mark.parametrize("how", ["phone", "tailscale", "forwarded"])
@pytest.mark.parametrize("path", sorted(POSTS))
def test_a_change_not_from_this_computer_is_refused(lk, monkeypatch, how, path):
    kw = {}
    if how == "phone":
        from_phone(monkeypatch)  # a remote client address with a loopback Host
    elif how == "tailscale":
        kw["host"] = TAILNET  # a loopback client (a proxy on this computer) with a Tailscale Host
    else:
        kw["headers"] = {"X-Forwarded-For": REMOTE}  # a proxy in front says who really asked
    status, _, page = req(lk, "POST", path, body=POSTS[path], **kw)
    assert status == 403 and "Change this on your computer" in page
    assert untouched(lk)


@pytest.mark.parametrize("path", sorted(POSTS))
def test_a_change_without_the_token_or_with_a_foreign_origin_is_refused(lk, path):
    assert req(lk, "POST", path, body=POSTS[path], token=False)[0] == 403
    assert req(lk, "POST", path, body={**POSTS[path], "token": "wrong"})[0] == 403
    assert req(lk, "POST", path, body=POSTS[path], origin="http://evil.example.com")[0] == 403
    assert req(lk, "POST", path, body=POSTS[path], origin=False)[0] == 403
    assert untouched(lk)


def test_answering_an_ask_is_still_allowed_from_a_phone(lk, monkeypatch):
    ask = asks.raise_ask(lk.home, module="demo", title="Keep going?", body="B", options=[asks.Option("yes", "Yes", True), asks.Option("no", "No")],
                         action=None, dedupe_key="k1", now=NOW)
    from_phone(monkeypatch)
    status, headers, _ = req(lk, "POST", f"/asks/{ask.id}/answer", body={"option": "no", "nonce": ask.nonce})
    assert status == 303 and asks.get(lk.home, ask.id) is None or asks.get(lk.home, ask.id).answer is not None


# ------------------------------------------------------------------------------------------------ jobs


def open_asks(e):
    return [json.loads(p.read_text()) for p in sorted((e.home / "asks" / "open").glob("*.json"))]


@pytest.mark.parametrize("state", ["ask", "live", "shadow"])
def test_job_buttons_only_raise_the_same_ask_the_command_raises(lk, monkeypatch, state):
    def boom(*a, **k):
        raise AssertionError("a page must never set a job's state itself")

    monkeypatch.setattr(jobstate, "set_state", boom)
    status, headers, page = req(lk, "POST", "/jobs/state", body={"job": JOB, "state": state})
    assert status == 303 and headers["Location"].startswith("/?m=")  # to the Waiting page, to be answered
    waiting = req(lk, "GET", headers["Location"])[2]
    assert "A question is waiting" in waiting
    [ask] = open_asks(lk)
    assert ask["action"]["do"] == "set_job_state" and ask["action"]["state"] == state
    assert ask["action"]["job"] == JOB and ask["action"]["on"] == "yes"
    assert jobstate.get_state(lk.home, JOB) == "shadow"
    # the CLI raises an ask with the same dedupe key: the page and the command share one code path
    opened = common.open_home(lk.home)
    again = setup_actions.request_job_state(opened, JOB, state, NOW)
    assert again.id == ask["id"]


def test_the_raised_ask_moves_the_job_only_when_answered(lk):
    req(lk, "POST", "/jobs/state", body={"job": JOB, "state": "ask"})
    [ask] = open_asks(lk)
    assert jobstate.get_state(lk.home, JOB) == "shadow"
    status, _, _ = req(lk, "POST", f"/asks/{ask['id']}/answer", body={"option": "yes", "nonce": ask["nonce"]})
    assert status == 303 and jobstate.get_state(lk.home, JOB) == "ask"


def test_job_buttons_refuse_bad_input(lk):
    for body in ({"job": "nobody.nothing", "state": "live"}, {"job": JOB, "state": "bogus"}, {"job": "<script>x</script>", "state": "ask"}):
        status, headers, page = post(lk, "/jobs/state", body)
        assert status == 303 and 'class="notice error"' in page and "<script>x" not in page
    assert open_asks(lk) == []


def test_the_jobs_page_shows_state_schedule_next_run_and_last_result(lk):
    page = req(lk, "GET", "/jobs")[2]
    assert "meeting-notes" in page and "shadow" in page and "Next:" in page and "Last result: not yet" in page
    assert page.count('name="state"') == 2 * page.count('<section class="card">') and "Ask before each change" in page and "Let it file changes" in page
    assert "disabled" not in page  # no dashed button for the state a job is in
    assert page.count("Back to shadow") < page.count('<section class="card">')  # a job in shadow has none
    assert '<div class="btns state-btns">' in page and "Next: " in page


# ------------------------------------------------------------------------------------------------ sources: secrets


def every_page(e):
    out = []
    for path in ["/", "/today", "/status", "/changes", *PAGES]:
        status, headers, page = req(e, "GET", path)
        assert status == 200, path
        out.append(page)
    return "\n".join(out)


def test_a_calendar_link_is_write_only(lk):
    status, headers, page = post(lk, "/sources/calendar/add", {"link": LINK})
    assert status == 303 and "Saved. You now have 1 calendar link." in page
    assert "abc123secret" not in headers["Location"] and "abc123secret" not in page
    assert "1 calendar link saved" in req(lk, "GET", "/sources")[2]
    secret_file = lk.home / "secrets" / "calendar.urls"
    assert LINK in secret_file.read_text() and stat.S_IMODE(secret_file.stat().st_mode) == 0o600
    everything = every_page(lk)
    assert "abc123secret" not in everything and "calendar.example.com" not in everything
    assert 'type="password"' in req(lk, "GET", "/sources")[2]


def test_calendar_refresh_remove_and_last_refreshed(lk):
    post(lk, "/sources/calendar/add", {"link": LINK})
    assert "last refreshed" not in req(lk, "GET", "/sources")[2]
    _, _, page = post(lk, "/sources/calendar/refresh")
    assert "The calendar is up to date." in page and lk.calls[0][0] == "refresh"
    assert "1 calendar link saved, last refreshed 2026-12-02 12:00" in req(lk, "GET", "/sources")[2]
    assert "Remove all" in req(lk, "GET", "/sources")[2]
    _, _, page = post(lk, "/sources/calendar/remove")
    assert "Every saved calendar link is removed." in page
    assert not (lk.home / "secrets" / "calendar.urls").exists()
    assert "No calendar link saved yet" in req(lk, "GET", "/sources")[2]


def test_a_problem_message_never_carries_the_link(lk, monkeypatch):
    post(lk, "/sources/calendar/add", {"link": LINK})
    monkeypatch.setattr(calendar_feed, "refresh", lambda home, now=None, **k: [f"calendar link 1 could not be fetched: {LINK} said no."])
    status, headers, page = post(lk, "/sources/calendar/refresh")
    assert "abc123secret" not in page and "abc123secret" not in headers["Location"] and "[private link]" in page


def test_a_refused_link_is_not_echoed(lk):
    bad = "ftp://calendar.example.com/private/abc123secret/basic.ics"
    status, headers, page = post(lk, "/sources/calendar/add", {"link": bad})
    assert 'class="notice error"' in page and "must be one address starting with https://" in page
    assert "abc123secret" not in page and "abc123secret" not in headers["Location"]
    assert not (lk.home / "secrets" / "calendar.urls").exists()


def test_the_ntfy_topic_is_write_only(lk):
    status, headers, page = post(lk, "/sources/notify/set", {"topic": TOPIC})
    assert "Saved." in page and "pat-example-topic" not in page and "pat-example-topic" not in headers["Location"]
    assert "A topic is saved." in req(lk, "GET", "/sources")[2]
    assert "pat-example-topic" not in every_page(lk)
    _, _, page = post(lk, "/sources/notify/set", {"topic": "http://ntfy.example.com/pat-example-topic-xyz"})
    assert 'class="notice error"' in page and "pat-example-topic" not in page
    _, _, page = post(lk, "/sources/notify/remove")
    assert "The topic is removed." in page and not (lk.home / "secrets" / "ntfy.url").exists()
    assert "No topic saved yet." in req(lk, "GET", "/sources")[2]


def test_sources_buttons_call_the_shared_functions(lk, monkeypatch):
    seen = []
    for name in ("calendar_add", "calendar_refresh", "calendar_remove_all", "transcripts_set_folder", "transcripts_sync",
                 "audio_set_folder", "audio_run", "notify_set", "notify_remove"):
        real = getattr(setup_actions, name)
        monkeypatch.setattr(setup_actions, name, lambda *a, _n=name, _r=real, **k: (seen.append(_n), _r(*a, **k))[1])
    folder = lk.tmp / "talks"
    folder.mkdir()
    monkeypatch.setattr(audio_feed, "run", lambda *a, **k: SimpleNamespace(lines=["a.m4a: done"], notes=[]))
    for path, body in (
        ("/sources/calendar/add", {"link": LINK}), ("/sources/calendar/refresh", {}), ("/sources/calendar/remove", {}),
        ("/sources/transcripts/set", {"path": str(folder), "app": "generic"}), ("/sources/transcripts/sync", {}),
        ("/sources/audio/set", {"path": str(folder)}), ("/sources/audio/run", {}),
        ("/sources/notify/set", {"topic": TOPIC}), ("/sources/notify/remove", {}),
    ):
        assert req(lk, "POST", path, body=body)[0] == 303
    assert seen == ["calendar_add", "calendar_refresh", "calendar_remove_all", "transcripts_set_folder", "transcripts_sync",
                    "audio_set_folder", "audio_run", "notify_set", "notify_remove"]


# ------------------------------------------------------------------------------------------------ sources: folders


def test_transcripts_folder_is_saved_synced_and_shown_escaped(lk):
    folder = lk.tmp / "meeting<i>exports"
    folder.mkdir()
    (folder / "standup.md").write_text("# Standup\nPat Example said hello.\n")
    status, _, page = post(lk, "/sources/transcripts/set", {"path": str(folder), "app": "lokalbot"})
    assert "The transcripts folder is set" in page
    sources = json.loads((lk.home / "state" / "sources.json").read_text())
    assert sources["transcripts_folder"] == str(folder.resolve()) and sources["transcripts_app"] == "lokalbot"
    shown = req(lk, "GET", "/sources")[2]
    assert "meeting&lt;i&gt;exports" in shown and "meeting<i>exports" not in shown and "LokalBot" in shown
    assert 'value="lokalbot" selected' in shown
    assert "LokalBot, recommended (free, open source and private)" in shown
    _, _, page = post(lk, "/sources/transcripts/sync")
    assert page.count("Transcripts: ") == 1 and "skipped" in page


def test_the_audio_folder_and_engine_are_shown(lk):
    folder = lk.tmp / "recordings"
    folder.mkdir()
    page = post(lk, "/sources/audio/set", {"path": str(folder)})[2]
    assert "The audio folder is set" in page
    shown = req(lk, "GET", "/sources")[2]
    assert str(folder.resolve()) in shown and "Transcribe now" in shown
    assert "Speech-to-text" in shown or "speech-to-text" in shown.lower()  # a sentence about the engine, found or not


@pytest.mark.parametrize("route", ["/sources/transcripts/set", "/sources/audio/set"])
def test_bad_folder_paths_are_refused(lk, route):
    inside = lk.home / "feeds"
    inside.mkdir(exist_ok=True)
    a_file = lk.tmp / "a-file.txt"
    a_file.write_text("x")
    cases = [str(lk.tmp / "missing"), str(a_file), "/", str(lk.userhome), "~", str(inside), str(lk.home), "", "bad\x00path", "<script>alert(1)</script>"]
    for path in cases:
        status, headers, page = post(lk, route, {"path": path, "app": "generic"})
        assert status == 303 and 'class="notice error"' in page, path
        assert "<script>alert" not in page
    assert not (lk.home / "state" / "sources.json").exists()


# ------------------------------------------------------------------------------------------------ privacy


def test_privacy_page_shows_the_report_and_each_kind(lk):
    page = req(lk, "GET", "/privacy")[2]
    assert "Midstory privacy report" in page and "meeting transcripts" in page and "Where each kind of data may go" in page
    assert page.count('name="dest"') >= 8 and 'value="claude" checked' in page


def test_privacy_save_raises_the_privacy_question_and_writes_nothing(lk, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a page must never write a privacy override itself")

    monkeypatch.setattr(overrides, "set_override", boom)
    status, headers, _ = req(lk, "POST", "/privacy/save", body={"kind": "transcripts", "dest": ["local"]})
    assert status == 303 and headers["Location"].startswith("/?m=")
    assert "A question is waiting" in req(lk, "GET", headers["Location"])[2]
    [ask] = open_asks(lk)
    assert ask["action"]["do"] == "set_setting" and ask["action"]["setting"] == "privacy"
    assert ask["action"]["kinds"] == ["transcripts"] and ask["action"]["destinations"] == ["local"]
    assert ask["action"]["file"] == {"transcripts": ["claude"]}  # what config.toml says now
    assert common.open_home(lk.home).config.allowed_destinations("transcripts") == ("claude",)


def test_answering_the_privacy_question_changes_the_setting(lk):
    req(lk, "POST", "/privacy/save", body={"kind": "transcripts", "dest": ["local"]})
    [ask] = open_asks(lk)
    status, _, _ = req(lk, "POST", f"/asks/{ask['id']}/answer", body={"option": "yes", "nonce": ask["nonce"]})
    assert status == 303
    cfg = common.open_home(lk.home).config
    assert cfg.allowed_destinations("transcripts") == ("local",) and "privacy.transcripts" in cfg.overridden
    assert "Changed by you" in req(lk, "GET", "/privacy")[2]
    # nothing: the kind goes nowhere
    req(lk, "POST", "/privacy/save", body={"kind": "transcripts"})
    [ask] = open_asks(lk)
    req(lk, "POST", f"/asks/{ask['id']}/answer", body={"option": "yes", "nonce": ask["nonce"]})
    assert common.open_home(lk.home).config.allowed_destinations("transcripts") == ()


def test_the_privacy_question_is_refused_when_config_toml_changed_meanwhile(lk):
    req(lk, "POST", "/privacy/save", body={"kind": "transcripts", "dest": ["local"]})
    [ask] = open_asks(lk)
    config = lk.home / "config.toml"
    config.write_text(config.read_text().replace("transcripts = ['claude']", "transcripts = []"))
    req(lk, "POST", f"/asks/{ask['id']}/answer", body={"option": "yes", "nonce": ask["nonce"]})
    assert common.open_home(lk.home).config.allowed_destinations("transcripts") == ()
    assert "privacy.transcripts" not in common.open_home(lk.home).config.overridden


def test_privacy_save_refuses_unknown_kinds_and_places(lk):
    for body in ({"kind": "secrets_of_state", "dest": ["claude"]}, {"kind": "../x", "dest": ["claude"]}, {"kind": "", "dest": ["claude"]}):
        _, _, page = post(lk, "/privacy/save", body)
        assert 'class="notice error"' in page
    assert open_asks(lk) == []
    req(lk, "POST", "/privacy/save", body={"kind": "notes", "dest": ["claude", "the-moon"]})
    [ask] = open_asks(lk)
    assert ask["action"]["destinations"] == ["claude"]  # the unknown place was dropped
    assert "the-moon" not in json.dumps(ask)


# ------------------------------------------------------------------------------------------------ setup page


def test_setup_page_lists_doctor_lines_and_fixes(lk, monkeypatch):
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: ["The ticker for this home is not loaded; run `midstory schedule install`."])
    for m in common.open_home(lk.home).modules.values():
        pass
    page = req(lk, "GET", "/setup")[2]
    assert "The home opens" in page and "note:" in page
    assert "Install the timers and the Lookout service" in page and "Try the demo" in page
    assert "makes one tiny real call" in page and "one call" in page
    assert "claude" in page.lower()  # no claude on PATH here: a problem line, never a real call


def test_setup_page_asks_for_problem_sentences_without_file_paths(lk, monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: seen.append(k.get("paths")) or [])
    req(lk, "GET", "/setup")
    assert seen == [False]


def test_install_and_remove_the_timers_use_the_shared_functions(lk, monkeypatch):
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: ["The ticker for this home is not loaded; run `midstory schedule install`."])
    _, _, page = post(lk, "/setup/timers/install")
    assert "The timers are installed" in page and "http://127.0.0.1:8765/" in page  # this test's server is on another port
    kind, backend, kw = lk.calls[0]
    expected = common.scheduler_args(lk.home, "launchd")
    assert kind == "install" and backend == "auto" and kw["lookout"] is True and kw["home"] == expected["home"]
    assert kw["unit_dir"] == expected["unit_dir"] and kw["command"] == expected["command"]
    _, _, page = post(lk, "/setup/timers/remove")
    assert "are removed" in page and lk.calls[1][0] == "uninstall"
    assert kw["defer_lookout"] is True and lk.calls[1][2]["defer_lookout"] is True  # the Lookout is stopped after the answer


def test_the_demo_runs_in_a_temp_folder_and_shows_its_text(lk):
    before = sorted(p.name for p in lk.env.notes.rglob("*"))
    status, headers, page = post(lk, "/setup/demo")
    assert status == 303 and "Midstory demo: invented notes" in page and "back exactly as they were" in page
    assert "<pre" in page and sorted(p.name for p in lk.env.notes.rglob("*")) == before


def test_claude_check_says_it_calls_and_runs_only_when_pressed(lk, monkeypatch):
    called = []

    def fake(live, cached=False):
        called.append(live)
        return [(True, "The Claude sign-in works (a one-word test call answered).")] if live else [(True, "Checked only when asked.")]

    monkeypatch.setattr(cli_setup, "_check_claude", fake)
    page = req(lk, "GET", "/setup")[2]
    assert "The Claude sign-in works" not in page and called == [False]  # the page itself never goes live
    called.clear()
    _, _, page = post(lk, "/setup/claude-check")
    assert called[0] is True and "The Claude sign-in works" in page  # (the page that follows the redirect checks without a call)


def test_setup_page_never_makes_a_live_call(lk, monkeypatch):
    called = []
    real = cli_setup._check_claude
    monkeypatch.setattr(cli_setup, "_check_claude", lambda live, cached=False: called.append((live, cached)) or real(live, cached))
    req(lk, "GET", "/setup")
    assert called == [(False, True)]  # never live; the version and help lines come from the ten-minute cache


def test_install_when_everything_is_current_does_not_restart_the_running_lookout(lk):
    _, _, page = post(lk, "/setup/timers/install")  # scheduler.check says no problems
    assert "already installed and current" in page and lk.calls == []


def test_the_jobs_page_shows_a_schedule_override(lk):
    (lk.home / "schedule.toml").write_text('schema = "midstory.schedule/1"\n[jobs."meeting-notes.daily"]\nschedule = "07:45"\n')
    page = req(lk, "GET", "/jobs")[2]
    assert "Runs every day at 7:45." in page


# ------------------------------------------------------------------------------------------------ the voice notes switch


def test_the_sources_page_has_a_voice_switch_with_the_plain_wording_and_no_link_while_voice_is_off(lk):
    page = req(lk, "GET", "/sources")[2]
    assert "Voice notes are off." in page and "Turn voice notes on" in page
    assert "Commitments note" in page and "today's daily note" in page and "Privacy page" in page
    assert "voice_notes" not in page and "the kind" not in page and "what you said stays in your notes" in page
    assert 'href="/voice"' not in page


def test_the_switch_writes_the_setting_without_rewriting_config_toml_and_the_link_appears(lk):
    from midstory import config as config_mod

    before = (lk.home / "config.toml").read_text()
    _, _, page = post(lk, "/sources/voice/set", {"enabled": "1"})
    assert "Voice notes are on." in page and "Turn voice notes off" in page
    assert config_mod.load(lk.home).voice_enabled is True and (lk.home / "config.toml").read_text() == before
    assert 'href="/voice"' in req(lk, "GET", "/more")[2]  # listed on More
    assert req(lk, "GET", "/voice")[0] == 200
    _, _, page = post(lk, "/sources/voice/set", {"enabled": "0"})
    assert "Voice notes are off." in page and 'href="/voice"' not in page
    assert config_mod.load(lk.home).voice_enabled is False


def test_the_switch_changes_no_privacy_setting_and_a_phone_cannot_use_it(lk, monkeypatch):
    from midstory import config as config_mod

    kinds_before = dict(config_mod.load(lk.home).privacy)
    post(lk, "/sources/voice/set", {"enabled": "1"})
    assert dict(config_mod.load(lk.home).privacy) == kinds_before  # the person's own yes on Privacy is still needed
    (lk.home / "state" / "overrides.json").unlink()
    from_phone(monkeypatch)
    status, _, page = req(lk, "POST", "/sources/voice/set", body={"enabled": "1"})
    assert status == 403 and "Change this on your computer" in page
    assert not (lk.home / "state" / "overrides.json").exists() and config_mod.load(lk.home).voice_enabled is False


def test_setup_shows_install_once_and_remove_only_when_something_is_installed(lk, monkeypatch):
    nothing = ["The ticker for this home has no line for this home; run `midstory schedule install`.", "The Lookout service is missing; run `midstory schedule install`."]
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: nothing)
    page = req(lk, "GET", "/setup")[2]
    assert page.count("Install the timers and the Lookout service") == 1
    assert "Remove the timers and the Lookout service" not in page
    monkeypatch.setattr(scheduler, "check", lambda *a, **k: [])
    page = req(lk, "GET", "/setup")[2]
    assert page.count("Install the timers and the Lookout service") == 1 and "Remove the timers and the Lookout service" in page


def test_privacy_card_titles_start_with_a_capital(lk):
    page = req(lk, "GET", "/privacy")[2]
    titles = re.findall(r"<h3>([^<]+)</h3>", page)
    assert titles and all(t[0].isupper() for t in titles)


# ------------------------------------------------------------------------------------------ plainer words and times


def test_the_ntfy_card_says_what_ntfy_is_before_the_field(lk):
    page = req(lk, "GET", "/sources")[2]
    assert page.index("ntfy is a free app that shows Midstory") < page.index('id="nt-topic"')


def test_the_audio_card_says_a_missing_model_in_plain_words_and_the_command_line_keeps_the_sentence(lk, monkeypatch):
    from midstory.feeds import audio as audio_feed

    monkeypatch.setattr(audio_feed, "find_engine", lambda settings=None: (None, audio_feed.NEEDS_MODEL))
    page = req(lk, "GET", "/sources")[2]
    assert "has no speech model yet" in page and "MIDSTORY_WHISPER_MODEL" not in page
    assert "MIDSTORY_WHISPER_MODEL" in audio_feed.NEEDS_MODEL and "whisper_model in [audio]" in audio_feed.NEEDS_MODEL


def _at(text: str):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("America/New_York"))


def test_schedule_words_say_a_schedule_as_a_person_would():
    from midstory.lookout.pages_setup import schedule_words

    now = _at("2026-12-03 23:12")
    assert schedule_words("07:45", _at("2026-12-04 07:45"), now) == ("every day at 7:45", "tomorrow at 7:45")
    assert schedule_words("weekly mon 08:00", _at("2026-12-07 08:00"), now) == ("Mondays at 8:00", "Monday 7 December at 8:00")
    assert schedule_words("hourly", _at("2026-12-03 23:30"), _at("2026-12-03 23:12")) == ("every hour", "today at 23:30")
    assert schedule_words("18:00", _at("2026-12-03 18:00"), _at("2026-12-03 09:00")) == ("every day at 18:00", "today at 18:00")
    assert schedule_words("every fortnight", None, now) == ("every fortnight", "unknown")


def test_schedule_words_name_the_zone_once_only_when_asked():
    from midstory.lookout.pages_setup import schedule_words

    assert schedule_words("07:45", _at("2026-12-04 07:45"), _at("2026-12-03 23:12"), "America/New_York")[1] == "tomorrow at 7:45 (America/New_York)"


def test_lokalbot_is_listed_first_as_recommended_and_plain_files_stays_the_default(lk):
    shown = req(lk, "GET", "/sources")[2]
    select = shown[shown.index('<select id="tr-app"'):]
    select = select[:select.index("</select>")]
    assert select.index('value="lokalbot"') < select.index('value="generic"')
    assert "LokalBot, recommended (free, open source and private)" in select
    assert 'value="generic" selected' in select and 'value="lokalbot" selected' not in select
