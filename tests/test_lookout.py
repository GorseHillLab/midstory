"""The Lookout: pages, escaping, answering, checks and headers. Invented data only; the only network is 127.0.0.1 on port 0."""

import http.client
import json
import re
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest
from apply_env import NOON, POLICY, make_env, op, proposal, put
from lookout_html import HANDLER, INLINE_SCRIPT, assert_no_inline_code

from midstory import asks
from midstory.errors import Refused
from midstory.lookout import pairing, render
from midstory.lookout.server import LookoutContext, LookoutError, make_server
from midstory.writer import Writer

XSS = "<script>alert(1)</script>"
RUN = "20261202T121503Z-3f9a0c1e"
SHADOW = "20261201T080000Z-aaaaaaaa"
OPTS = (asks.Option("yes", "Do it", True), asks.Option("no", "Not now"))


class Env:
    pass


@pytest.fixture
def env(tmp_path):
    e = Env()
    e.notes, e.home, _ = make_env(tmp_path)
    e.writer = Writer(e.home, lock_timeout=0.5, clock=lambda: NOON)
    e.calls = []

    def handler(ask, action):
        e.calls.append(ask.id)
        if ask.title.startswith("Fail"):
            raise Refused("The notes changed, so nothing was done.")

    e.handlers = {"set_setting": handler}
    ctx = LookoutContext(handlers=lambda: e.handlers, jobs=lambda: {"notes.daily": "shadow"}, writer=lambda: e.writer, now=lambda: NOON)
    e.server = make_server(e.home, ctx, port=0)
    e.port = e.server.server_port
    e.cookie = pairing_cookie(e.home)
    t = threading.Thread(target=e.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    yield e
    e.server.shutdown()
    e.server.server_close()


def pairing_cookie(home):
    """Pair a device the way a person would (a code, then its link) and return the cookie header value."""
    token = pairing.use_code(home, pairing.new_code(home, NOON), "Test browser", NOON)
    return f"{pairing.COOKIE}={token}"


def req(e, method, path, *, body=None, headers=None, host=None, paired=True):
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{e.port}"}
    if paired:
        h["Cookie"] = e.cookie
    h.update(headers or {})
    data = None
    if body is not None:
        data = urllib.parse.urlencode(body) if isinstance(body, dict) else body
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"))
    conn.close()
    return out


def origin(e):
    return {"Origin": f"http://127.0.0.1:{e.port}"}


def follow(e, resp):
    status, headers, _ = resp
    assert status == 303
    return req(e, "GET", headers["Location"])


def token(e):
    page = req(e, "GET", "/changes")[2] + req(e, "GET", "/")[2]
    found = re.search(r'name="token" value="([^"]+)"', page)
    return found.group(1) if found else e.server.token


def raise_ask(e, title="Move the files?", **kw):
    e.n = getattr(e, "n", 0) + 1
    act = asks.Action(on="yes", do="set_setting", params={"key": "a", "value": "b"})
    return asks.raise_ask(e.home, module="demo", title=title, body="Body text.", options=list(OPTS), action=act,
                          dedupe_key=f"k{e.n}", now=NOON, **kw)


def plant(e, ask, **fields):
    """Rewrite fields of an open ask file directly: the kernel refuses angle brackets, but a damaged or hostile file must still be safe."""
    path = e.home / "asks" / "open" / f"{ask.id}.json"
    data = json.loads(path.read_text())
    data.update(fields)
    path.write_text(json.dumps(data))


# ----------------------------------------------------------------------------------------------- pages


def test_waiting_page_escapes_and_marks_recommended(env):
    plant(env, raise_ask(env), title=XSS, body=XSS)
    plant(env, asks.add_card(env.home, module="demo", title="Heads up", body="x", now=NOON), body=XSS, title=XSS + "card")
    status, headers, page = req(env, "GET", "/")
    assert status == 200
    assert XSS not in page and "&lt;script&gt;" in page
    assert "(suggested)" in page and "<textarea" in page and "1 of 2 &middot; from" in page
    card_page = req(env, "GET", "/?n=2")[2]  # one work order at a time
    assert XSS not in card_page and "Dismiss" in card_page and "2 of 2 &middot; from" in card_page


def test_blockers_come_first(env):
    raise_ask(env, title="Ordinary one")
    raise_ask(env, title="Blocking one", blocks=True)
    first, second = req(env, "GET", "/?n=1")[2], req(env, "GET", "/?n=2")[2]
    assert "<h2>Blocking one</h2>" in first and "<h2>Ordinary one</h2>" not in first and "A job is waiting on this." in first
    assert "<h2>Ordinary one</h2>" in second and "<h2>Blocking one</h2>" not in second


def test_today_renders_calendar_and_daily_note_safely(env):
    cal = env.home / "feeds" / "calendar"
    cal.mkdir(parents=True)
    (cal / "2026-12-02.md").write_text(f"# Wednesday\n- 09:00 Review {XSS} with **Pat Example**\n[Agenda](https://example.com/a)\n"
                                       "[bad](javascript:alert(1))\n<b>raw</b>\n")
    put(env.notes, "Daily/2026-12-02.md", f"## Plan\n- see [[Pat Example]] *soon*\n{XSS}\n")
    page = req(env, "GET", "/today")[2]
    assert XSS not in page and "<b>raw</b>" not in page and "javascript:alert(1)\">" not in page
    assert "&lt;script&gt;" in page and "<strong>Pat Example</strong>" in page
    assert 'href="https://example.com/a"' in page and "<em>soon</em>" in page and "Pat Example" in page
    assert "<li>" in page and "<h3>Plan</h3>" in page


def test_today_with_nothing(env):
    page = req(env, "GET", "/today")[2]
    assert "No calendar for today." in page and "No daily note for today." in page


def test_status_page(env):
    page = req(env, "GET", "/status")[2]
    assert "notes.daily" in page and '<pre class="list">' in page


def test_changes_page_lists_change_and_escapes_shadow_diff(env):
    put(env.notes, "Daily/a.md", "alpha\n")
    p = proposal(op("append", "Daily/a.md", "one"))
    env.writer.apply_approved(p, POLICY, env.writer.check(p, POLICY).plan_sha256)
    d = env.home / "runs" / SHADOW
    d.mkdir(parents=True)
    (d / "record.json").write_text(json.dumps({"schema": "midstory.run/1", "job": "demo.job", "status": "ok", "state": "shadow"}))
    diff = f"--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -1 +1,2 @@\n alpha\n+{XSS}\n-old\n"
    (d / "plan.json").write_text(json.dumps({"ops": [{"path_on_disk": "Daily/a.md", "diff": diff}]}))
    other = env.home / "runs" / "20261201T090000Z-bbbbbbbb"
    other.mkdir()
    (other / "record.json").write_text(json.dumps({"schema": "midstory.run/1", "job": "live.job", "status": "ok", "state": "live"}))
    page = req(env, "GET", "/changes")[2]
    assert "Undo" in page and "File notes" in page
    assert XSS not in page and f"<b>+</b>{render.esc(XSS)}" in page
    assert 'class="add"' in page and 'class="del"' in page and "Would have done" in page
    assert "demo.job" in page and "live.job" not in page


# ----------------------------------------------------------------------------------------------- answering


def test_answer_with_token_and_origin_runs_handler_once_and_closes(env):
    a = raise_ask(env)
    resp = req(env, "POST", f"/asks/{a.id}/answer", body={"option": "yes", "nonce": a.nonce, "token": token(env)}, headers=origin(env))
    assert "Done" in follow(env, resp)[2]
    assert env.calls == [a.id]
    assert asks.list_open(env.home, NOON) == []
    assert asks.get(env.home, a.id).answer.via == "lookout"
    # the same page cannot be used twice
    again = req(env, "POST", f"/asks/{a.id}/answer", body={"option": "yes", "nonce": a.nonce, "token": token(env)}, headers=origin(env))
    assert "nothing was changed" in follow(env, again)[2] and env.calls == [a.id]


def test_free_text_runs_no_handler(env):
    a = raise_ask(env)
    resp = req(env, "POST", f"/asks/{a.id}/answer", body={"text": "Let me think", "send": "text", "nonce": a.nonce, "token": token(env)},
               headers=origin(env))
    follow(env, resp)
    assert env.calls == [] and asks.get(env.home, a.id).answer.text == "Let me think"


def test_failing_handler_leaves_ask_open_and_shows_sentence(env):
    a = raise_ask(env, title="Fail this one")
    resp = req(env, "POST", f"/asks/{a.id}/answer", body={"option": "yes", "nonce": a.nonce, "token": token(env)}, headers=origin(env))
    page = follow(env, resp)[2]
    assert "The notes changed, so nothing was done." in page
    assert [x.id for x in asks.list_open(env.home, NOON)] == [a.id]


def test_wrong_nonce_changes_nothing(env):
    a = raise_ask(env)
    resp = req(env, "POST", f"/asks/{a.id}/answer", body={"option": "yes", "nonce": "wrong", "token": token(env)}, headers=origin(env))
    follow(env, resp)
    assert env.calls == [] and len(asks.list_open(env.home, NOON)) == 1


def test_dismiss_card(env):
    c = asks.add_card(env.home, module="demo", title="FYI", body="Hello", now=NOON)
    resp = req(env, "POST", f"/asks/{c.id}/dismiss", body={"token": token(env)}, headers=origin(env))
    assert "Dismissed" in follow(env, resp)[2]
    assert asks.list_open(env.home, NOON) == []


@pytest.mark.parametrize("which", ["bad_token", "no_token", "no_origin", "foreign_origin", "null_origin", "foreign_referer"])
def test_bad_post_checks_change_nothing(env, which):
    a = raise_ask(env)
    body = {"option": "yes", "nonce": a.nonce, "token": token(env)}
    headers = origin(env)
    if which == "bad_token":
        body["token"] = "x" * 43
    elif which == "no_token":
        del body["token"]
    elif which == "no_origin":
        headers = {}
    elif which == "foreign_origin":
        headers = {"Origin": "http://evil.example.com"}
    elif which == "null_origin":
        headers = {"Origin": "null"}
    elif which == "foreign_referer":
        headers = {"Referer": "http://evil.example.com/x"}
    status, _, _ = req(env, "POST", f"/asks/{a.id}/answer", body=body, headers=headers)
    assert status == 403
    assert env.calls == [] and len(asks.list_open(env.home, NOON)) == 1


def test_referer_alone_from_same_host_is_accepted(env):
    a = raise_ask(env)
    h = {"Referer": f"http://127.0.0.1:{env.port}/"}
    status, _, _ = req(env, "POST", f"/asks/{a.id}/answer", body={"option": "no", "nonce": a.nonce, "token": token(env)}, headers=h)
    assert status == 303


def test_foreign_host_refused_everywhere(env):
    a = raise_ask(env)
    assert req(env, "GET", "/", host="evil.example.com")[0] == 421
    assert req(env, "GET", "/", host=f"localhost:{env.port + 1}")[0] == 421
    status, _, _ = req(env, "POST", f"/asks/{a.id}/answer", host="evil.example.com",
                       body={"option": "yes", "nonce": a.nonce, "token": token(env)},
                       headers={"Origin": "http://evil.example.com"})
    assert status == 421 and env.calls == []


def test_allowed_host_and_localhost_work(env):
    assert req(env, "GET", "/", host=f"localhost:{env.port}")[0] == 200
    name = "your-computer.tailnet-name.ts.net"  # an invented tailnet name; allowed in .leakscan-allow
    env.server.hosts = env.server.hosts | {name}
    assert req(env, "GET", "/", host=name)[0] == 200


def test_body_limit_and_methods(env):
    assert req(env, "POST", "/asks/x/answer", body="a=" + "b" * 70_000, headers=origin(env))[0] == 413
    assert req(env, "PUT", "/")[0] == 405 and req(env, "DELETE", "/")[0] == 405
    assert req(env, "GET", "/nothing-here")[0] == 404
    status, _, page = req(env, "POST", "/asks/x/answer", body={"token": token(env)}, headers=origin(env))
    assert status == 404 and "Traceback" not in page


# ----------------------------------------------------------------------------------------------- undo


def test_undo_from_changes_and_bad_id(env):
    put(env.notes, "Daily/a.md", "alpha\n")
    p = proposal(op("append", "Daily/a.md", "one"))
    change = env.writer.apply_approved(p, POLICY, env.writer.check(p, POLICY).plan_sha256)
    assert (env.notes / "Daily/a.md").read_text() == "alpha\none\n"
    env.writer.storage._clock = lambda: NOON + timedelta(minutes=5)
    resp = req(env, "POST", f"/changes/{change.run_id}/undo", body={"token": token(env)}, headers=origin(env))
    assert "Undone" in follow(env, resp)[2]
    assert (env.notes / "Daily/a.md").read_text() == "alpha\n"
    bad = req(env, "POST", "/changes/..%2F..%2Fx/undo", body={"token": token(env)}, headers=origin(env))
    assert "not a valid run id" in follow(env, bad)[2]
    refused = req(env, "POST", "/changes/20260101T000000Z-deadbeef/undo", body={"token": token(env)}, headers=origin(env))
    assert follow(env, refused)[0] == 200


# ----------------------------------------------------------------------------------------------- headers, binding, manifest


def test_security_headers_on_every_response(env):
    a = raise_ask(env)
    responses = [
        req(env, "GET", p)
        for p in ("/", "/today", "/status", "/changes", "/static/lookout.css", "/manifest.webmanifest", "/icon-180.png", "/nope")
    ]
    responses.append(req(env, "GET", "/", host="evil.example.com"))
    responses.append(req(env, "POST", f"/asks/{a.id}/answer", body={"a": "b"}))
    responses.append(req(env, "PUT", "/"))
    for _status, h, _body in responses:
        assert "default-src 'self'" in h["Content-Security-Policy"] and "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert "form-action 'self'" in h["Content-Security-Policy"] and "base-uri 'none'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
        assert h["Referrer-Policy"] == "same-origin"
        assert h["Cache-Control"] == "no-store"


def test_no_inline_script_or_style_in_pages(env):
    raise_ask(env)
    for p in ("/", "/today", "/status", "/changes"):
        page = req(env, "GET", p)[2]
        assert not INLINE_SCRIPT.search(page) and "style=" not in page and "<style" not in page and not HANDLER.search(page)


def test_manifest_and_icon(env):
    status, headers, body = req(env, "GET", "/manifest.webmanifest")
    m = json.loads(body)
    assert m["name"] == "Midstory" and m["display"] == "standalone"
    assert 'rel="apple-touch-icon"' in req(env, "GET", "/")[2]
    for size in (180, 192, 512):
        raw = http.client.HTTPConnection("127.0.0.1", env.port)
        raw.request("GET", f"/icon-{size}.png", headers={"Host": f"127.0.0.1:{env.port}", "Cookie": env.cookie})
        data = raw.getresponse().read()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"




@pytest.mark.parametrize(
    "host",
    ["0.0.0.0", "192.168.1.20", "10.0.0.5", "8.8.8.8", "100.128.0.1", "example.com", "::", "fd7b::1"],
)
def test_non_tailscale_bind_refused(env, host):
    with pytest.raises(LookoutError) as exc:
        make_server(env.home, env.server.ctx, host=host, port=0)
    assert "lookout-on-your-phone" in str(exc.value)


def test_tailscale_address_passes_the_check_but_may_not_exist_here(env):
    from midstory.lookout.server import check_bind_address

    for ok in ("127.0.0.1", "::1", "100.64.0.1", "100.127.255.254", "fd7a:115c:a1e0::1"):
        check_bind_address(ok)


def test_markdown_unit():
    out = render.markdown("# T\n* a\n* b\n\n**bold** and *it* [[Note|alias]] [x](http://example.com) <i>x</i>")
    assert "<ul><li>a</li><li>b</li></ul>" in out and "<strong>bold</strong>" in out and "alias" in out
    assert "<i>" not in out and "http://example.com" in out and 'href="http://' not in out


# ----------------------------------------------------------------------------------------------- apply asks show their diff


def raise_apply(e, sha, run_id=RUN):
    act = asks.Action(on="yes", do="apply_proposal", params={"run_id": run_id, "plan_sha256": sha})
    return asks.raise_ask(e.home, module="demo", title="File 1 change?", body="One change.", options=list(OPTS), action=act,
                          dedupe_key="apply-1", now=NOON)


def write_plan(e, sha, diff, run_id=RUN):
    d = e.home / "runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    ops = [{"index": 0, "op": "append", "path": "Daily/a.md", "diff": diff}]
    (d / "plan.json").write_text(json.dumps({"plan_sha256": sha, "ops": ops, "refusals": []}))


def test_apply_ask_page_shows_its_escaped_diff(env):
    sha = "a" * 64
    raise_apply(env, sha)
    write_plan(env, sha, f"--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -1 +1,2 @@\n alpha\n+{XSS}\n-old\n")
    page = req(env, "GET", "/")[2]
    assert XSS not in page and f"<b>+</b>{render.esc(XSS)}" in page
    assert 'class="add"' in page and 'class="del"' in page and "Daily/a.md" in page
    assert "<details" not in page  # 20 lines or fewer: open as a black list
    assert "disabled" not in page


def test_a_longer_plan_is_collapsed(env):
    sha = "a" * 64
    raise_apply(env, sha)
    write_plan(env, sha, "--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -0,0 +1,30 @@\n" + "".join(f"+line {i}\n" for i in range(30)))
    page = req(env, "GET", "/")[2]
    assert '<details class="plan">' in page and "<b>+</b>line 29" in page


@pytest.mark.parametrize("how", ["missing", "other_hash"])
def test_apply_ask_without_matching_plan_shows_a_sentence_and_disables_yes(env, how):
    sha = "a" * 64
    raise_apply(env, sha)
    if how == "other_hash":
        write_plan(env, "b" * 64, "+sneaky\n")
    page = req(env, "GET", "/")[2]
    assert "could not be shown" in page and "sneaky" not in page
    assert '<button type="button" class="btn" disabled>Do it</button>' in page
    assert 'value="yes"' not in page and 'value="no"' in page



def test_manifest_meets_the_install_rules_and_every_page_links_it(env):
    raise_ask(env)
    m = json.loads(req(env, "GET", "/manifest.webmanifest")[2])
    for key in ("id", "name", "short_name", "start_url", "scope", "theme_color", "background_color"):
        assert isinstance(m[key], str) and m[key], key
    assert m["display"] == "standalone" and m["start_url"].startswith(m["scope"])
    icons = {(i["sizes"], i["purpose"]) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("192x192", "maskable"), ("512x512", "maskable")} <= icons
    assert all(i["type"] == "image/png" and i["src"].startswith("/icon-") for i in m["icons"])
    for path in ("/", "/today", "/status", "/changes"):
        page = req(env, "GET", path)[2]
        assert '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">' in page, path
        assert '<link rel="apple-touch-icon" href="/icon-180.png">' in page, path
    # the manifest and icons stay behind pairing
    for path in ("/manifest.webmanifest", "/icon-192.png", "/icon-512.png"):
        assert req(env, "GET", path, paired=False)[0] == 401


def test_long_diff_shows_notice_disables_yes_and_server_refuses_yes(env):
    sha = "c" * 64
    ask = raise_apply(env, sha)
    lines = "".join(f"+line {i}\n" for i in range(3099)) + "+LASTMARK\n"
    write_plan(env, sha, "--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -0,0 +1,3100 @@\n" + lines)
    page = req(env, "GET", "/")[2]
    assert "LASTMARK" not in page
    assert "more lines not shown" in page
    assert '<button type="button" class="btn" disabled>Do it</button>' in page and 'value="yes"' not in page
    req(env, "POST", f"/asks/{ask.id}/answer", headers=origin(env),
        body={"token": token(env), "nonce": ask.nonce, "option": "yes"})
    assert (env.home / "asks" / "open" / f"{ask.id}.json").exists()


def test_the_servers_bind_without_looking_up_the_hosts_name(tmp_path, monkeypatch):
    # http.server's own bind asks for the host's full name (socket.getfqdn), a reverse DNS lookup that kept GitHub's Mac
    # runner waiting past the bundle check's 30 seconds. Neither the Lookout nor the setup server may make it.
    import socket
    from http.server import BaseHTTPRequestHandler

    from midstory.lookout import firstrun
    from midstory.lookout.server import LoopbackHTTPServer, _Server

    def no_lookup(*_args, **_kwargs):
        raise AssertionError("socket.getfqdn was called")

    monkeypatch.setattr(socket, "getfqdn", no_lookup)
    plain = LoopbackHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        assert plain.server_name == "127.0.0.1" and plain.server_port == plain.server_address[1] > 0
    finally:
        plain.server_close()
    setup = firstrun.SetupServer(default_home=tmp_path / "home")
    setup.server_close()
    assert issubclass(_Server, LoopbackHTTPServer) and issubclass(firstrun.SetupServer, LoopbackHTTPServer)
