"""The Lookout's "Add a note" page. Invented data; the only network is 127.0.0.1 on port 0."""

import http.client
import re
import threading
import urllib.parse

import pytest
from lookout_html import INLINE_SCRIPT, assert_no_inline_code
from runner_env import NOW, Env

from midstory import itemnotes, jobstate
from midstory.cli import common
from midstory.lookout import pairing
from midstory.lookout import server as server_mod
from midstory.lookout.server import LookoutContext, make_server
from midstory.writer import Writer

PHONE_HOST = "laptop.example.com"
REMOTE = "192.0.2.77"  # a documentation-only address: never this computer
XSS = "<script>alert(1)</script>"
OPEN = "Commitments/Open.md"
DAILY = "Daily/2026-12-02.md"
AGENDA = "- Send the agenda to Sam Sample"
DAILY_TEXT = f"# 2026-12-02\n\n{AGENDA}\n- Plan the review\n\n```text\n- not an item\n```\n"


class Lk:
    pass


@pytest.fixture
def lk(tmp_path):
    e = Lk()
    e.env = Env(tmp_path)
    e.home, e.notes = e.env.home, e.env.notes
    (e.notes / DAILY).write_text(DAILY_TEXT)
    opened = common.open_home(e.home)
    ctx = LookoutContext(
        handlers=opened.handlers, jobs=lambda: {"meeting-notes.daily": jobstate.get_state(e.home, "meeting-notes.daily")},
        writer=lambda: Writer(e.home, lock_timeout=0.3), now=lambda: NOW,
    )
    e.server = make_server(e.home, ctx, port=0, allowed_hosts=(PHONE_HOST,))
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
        data = urllib.parse.urlencode(fields)
        h["Content-Type"] = "application/x-www-form-urlencoded"
        if origin is True:
            h["Origin"] = "http://" + host
        elif origin:
            h["Origin"] = origin
    h.update(headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=10)
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"))
    conn.close()
    return out


def ident(e, path, start):
    note = Writer(e.home).storage.read(path)
    return next(i.id for i in itemnotes.list_items(path, note.text) if i.text.startswith(start))


def follow(e, resp, **kw):
    status, headers, _ = resp
    assert status == 303
    return req(e, "GET", headers["Location"], **kw)[2]


def test_today_shows_a_link_on_each_item_of_commitments_and_the_daily_note(lk):
    (lk.notes / DAILY).write_text(DAILY_TEXT.replace("Plan the review", f"Plan {XSS} review"))
    page = req(lk, "GET", "/today")[2]
    assert "<span>Commitments</span>" in page and "Pat Example" in page
    links = re.findall(r'href="(/note\?item=[^"]+)"', page)
    assert len(links) == 4 + 2  # four commitments, two daily lines; not the line inside the code block
    assert urllib.parse.quote(ident(lk, DAILY, AGENDA), safe="") in page
    assert XSS not in page and "me: Jordan Test" not in page  # escaped; the front matter is not shown
    assert 'class="add-note"' in page and "Add a note" in page


def test_the_note_page_shows_the_item_escaped_with_one_textarea_and_both_buttons(lk):
    ident_cmt = ident(lk, OPEN, "- [ ] [[Pat Example]]")
    status, headers, page = req(lk, "GET", "/note?item=" + urllib.parse.quote(ident_cmt, safe=""))
    assert status == 200 and page.count("<textarea") == 1 and not INLINE_SCRIPT.search(page)
    assert "Add as detail" in page and "Ask to reword" in page and "send the Q3 numbers" in page
    assert 'name="token"' in page and f'value="{ident_cmt}"' in page
    assert headers["Content-Security-Policy"].count("script-src 'self'") == 1
    (lk.notes / DAILY).write_text(DAILY_TEXT.replace("Plan the review", f"Plan {XSS} review"))
    daily = req(lk, "GET", "/note?item=" + urllib.parse.quote(ident(lk, DAILY, "- Plan"), safe=""))[2]
    assert XSS not in daily and "&lt;script&gt;" in daily and "Ask to reword" not in daily


def test_a_detail_is_added_and_can_be_undone_from_the_changes_page(lk):
    before = lk.env.snapshot()
    target = ident(lk, DAILY, AGENDA)
    resp = req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "also bring the Q3 numbers"})
    page = follow(lk, resp)
    assert "Added under that line" in page
    assert f"{AGENDA}\n  - also bring the Q3 numbers\n" in (lk.notes / DAILY).read_text()
    changes = req(lk, "GET", "/changes")[2]
    run_id = re.search(r'/changes/([0-9TZ]+-[0-9a-f]{8})/undo', changes).group(1)
    assert req(lk, "POST", f"/changes/{run_id}/undo")[0] == 303
    assert lk.env.snapshot() == before


def test_a_reword_is_kept_as_a_request_and_changes_no_note(lk):
    before = lk.env.snapshot()
    target = ident(lk, OPEN, "- [ ] [[Pat Example]]")
    page = follow(lk, req(lk, "POST", "/note", body={"item": target, "kind": "reword", "text": "say send the budget to Pat by Friday"}))
    assert "Kept." in page
    assert lk.env.snapshot() == before
    assert [r.text for r in itemnotes.open_requests(lk.home)] == ["say send the budget to Pat by Friday"]


def test_a_reword_of_a_daily_line_is_refused_by_the_server(lk):
    page = follow(lk, req(lk, "POST", "/note", body={"item": ident(lk, DAILY, AGENDA), "kind": "reword", "text": "x"}))
    assert "Only lines in your Commitments" in page and itemnotes.open_requests(lk.home) == []


def test_a_refusal_comes_back_to_the_form_in_plain_words_and_changes_nothing(lk):
    before = lk.env.snapshot()
    target = ident(lk, DAILY, AGENDA)
    page = follow(lk, req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "```js"}))
    assert "code block" in page and "<textarea" in page
    assert lk.env.snapshot() == before


def test_a_stale_item_is_refused_and_a_missing_one_is_a_plain_404(lk):
    target = ident(lk, DAILY, AGENDA)
    (lk.notes / DAILY).write_text(DAILY_TEXT.replace("agenda", "new agenda"))
    before = lk.env.snapshot()
    page = follow(lk, req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "late"}))
    assert "no longer in the note" in page
    assert lk.env.snapshot() == before
    assert req(lk, "GET", "/note?item=" + urllib.parse.quote(target, safe=""))[0] == 404
    for bad in ("", "nonsense", "People/Pat Example.md@0123abcd"):
        assert req(lk, "GET", "/note?item=" + urllib.parse.quote(bad, safe=""))[0] == 404


def test_a_very_long_note_is_refused(lk):
    before = lk.env.snapshot()
    target = ident(lk, DAILY, AGENDA)
    page = follow(lk, req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "x" * 2001}))
    assert "2000" in page and lk.env.snapshot() == before
    page = follow(lk, req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "x" * 2000}))
    assert "Added under that line" in page


def test_unpaired_devices_are_refused_on_both_the_page_and_the_post(lk):
    target = ident(lk, DAILY, AGENDA)
    before = lk.env.snapshot()
    assert req(lk, "GET", "/note?item=" + urllib.parse.quote(target, safe=""), paired=False)[0] == 401
    assert req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "x"}, paired=False)[0] == 401
    assert lk.env.snapshot() == before


def test_a_missing_token_or_a_foreign_origin_is_refused(lk):
    target = ident(lk, DAILY, AGENDA)
    before = lk.env.snapshot()
    body = {"item": target, "kind": "detail", "text": "x"}
    assert req(lk, "POST", "/note", body=body, token=False)[0] == 403
    assert req(lk, "POST", "/note", body={**body, "token": "wrong"}, token=False)[0] == 403
    assert req(lk, "POST", "/note", body=body, origin="http://evil.example.net")[0] == 403
    assert req(lk, "POST", "/note", body=body, origin=False)[0] == 403
    assert req(lk, "POST", "/note", body=body, host="evil.example.net")[0] == 421
    assert lk.env.snapshot() == before


def test_a_phone_can_add_a_note_but_still_cannot_change_setup(lk, monkeypatch):
    monkeypatch.setattr(server_mod._Handler, "_client_ip", lambda self: REMOTE)
    target = ident(lk, DAILY, AGENDA)
    resp = req(lk, "POST", "/note", body={"item": target, "kind": "detail", "text": "from my phone"}, host=PHONE_HOST)
    assert resp[0] == 303
    assert "Added under that line" in follow(lk, resp, host=PHONE_HOST)
    assert "  - from my phone\n" in (lk.notes / DAILY).read_text()
    assert req(lk, "POST", "/setup/timers/install", host=PHONE_HOST)[0] == 403
