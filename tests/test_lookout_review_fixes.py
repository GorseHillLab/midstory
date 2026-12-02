"""Small safety fixes: a damaged colours file, too many query fields, local-only redirects, and a note's links.
Invented data only; the only network is 127.0.0.1 on port 0."""

import json
import os
import re
import threading

import pytest
from test_lookout import env, origin, raise_ask, req, token  # noqa: F401 - `env` is a fixture

from midstory.lookout import colors, render

FILE = "card-colors.json"


def _post(e, fields):
    return req(e, "POST", "/colors", body=fields, headers=origin(e))


def _damage(kind, path):
    path.parent.mkdir(exist_ok=True)
    if kind == "nested":
        path.write_text("[" * 200_000)
    elif kind == "oversized":
        path.write_text(json.dumps({"schema": 1, "keys": {}, "pad": "x" * 300_000}))
    elif kind == "symlink":
        target = path.parent / "elsewhere.json"
        target.write_text(json.dumps({"schema": 1, "keys": {}}))
        path.symlink_to(target)
    elif kind == "directory":
        path.mkdir()
    elif kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("no os.mkfifo here")
        os.mkfifo(path)


@pytest.mark.parametrize("kind", ["nested", "oversized", "symlink", "directory", "fifo"])
def test_a_damaged_colours_file_gives_standard_colours_never_an_error_or_a_hang(env, kind):
    path = env.home / "state" / FILE
    _damage(kind, path)
    result = []
    worker = threading.Thread(target=lambda: result.append(colors.load(env.home)), daemon=True)
    worker.start()
    worker.join(5)
    assert result == [{}], "load hung or failed"
    for page in ("/colors.css", "/setup", "/today"):
        assert req(env, "GET", page)[0] == 200, page
    status, headers, _ = _post(env, {"token": token(env), "do": "reset-all", "back": "setup"})
    if kind == "directory":  # a folder cannot be replaced by a file; the page still answers, it does not break
        assert status == 303
        return
    assert status == 303 and headers["Location"] == "/setup?c=STD"
    assert not path.is_symlink() and json.loads(path.read_text()) == {"schema": 1, "keys": {}}


def test_too_many_query_fields_is_a_plain_400(env):
    status, _, body = req(env, "GET", "/today?a=1&b=2&c=3&d=4&e=5&f=6")
    assert status == 400 and "That address has too many parts." in body and "Traceback" not in body


def test_every_redirect_from_a_post_route_is_a_local_path(env):
    ask = raise_ask(env)
    tok = token(env)
    crafted = ["//evil.example", "https://evil.example/", "/\\evil.example", "javascript:alert(1)", "../x", ""]
    posts = []
    for junk in crafted:
        extra = {"back": junk, "next": junk, "url": junk, "redirect": junk, "n": junk, "key": junk, "text": junk}
        posts += [
            (f"/asks/{ask.id}/answer", {"option": "yes", "nonce": ask.nonce, "token": tok, **extra}),
            (f"/asks/{ask.id}/answer", {"option": junk, "nonce": junk, "token": tok}),
            (f"/asks/{ask.id}/dismiss", {"token": tok, **extra}),
            ("/changes/20260101-000000-abcdef/undo", {"token": tok, **extra}),
            ("/changes/../undo", {"token": tok}),
            ("/note", {"token": tok, "item": junk, "note": junk, **extra}),
            ("/colors", {"token": tok, "do": "roll", "key": "page:today", **extra}),
            ("/colors", {"token": tok, "do": "reset-all", **extra}),
            ("/setup/demo", {"token": tok, **extra}),
            ("/sources/calendar/add", {"token": tok, "link": junk, **extra}),
            ("/privacy/save", {"token": tok, **extra}),
            ("/jobs/state", {"token": tok, "job": junk, "state": junk, **extra}),
        ]
    seen = 0
    for path, form in posts:
        status, headers, _ = req(env, "POST", path, body=form, headers=origin(env))
        if status == 303:
            seen += 1
            loc = headers["Location"]
            assert loc.startswith("/") and not loc.startswith("//") and "\\" not in loc and "evil" not in loc.split("?")[0], (path, loc)
    assert seen > 20


@pytest.mark.parametrize("text", ["[x](https:app/record)", "[x](https:/x)", "[x](https:///x)", "[x](https://)", "[x](http://a.example)"])
def test_a_link_without_a_host_stays_plain_text(text):
    assert "<a " not in render.inline_md(text)


def test_a_link_to_another_site_still_links():
    out = render.inline_md("[x](https://example.com/a?b=1)")
    assert re.search(r'<a href="https://example.com/a\?b=1" rel="noreferrer noopener">x</a>', out)
    assert "<a " in render.inline_md("[x](https://a)")


# ------------------------------------------------------------------------------------------- a link shows the site it goes to


@pytest.mark.parametrize(
    "text, site",
    [
        ("[Join the call](https://meet.example.com/t?id=1)", "meet.example.com"),
        ("[Join the call](https://MEET.Example.com/x)", "meet.example.com"),
        ("[Agenda](https://docs.example.org:8443/a)", "docs.example.org:8443"),
        ("[Bank](https://bank.example.com@login.example.net/)", "login.example.net"),  # never the user name a link carries
        ("[Shop](https://bücher.example/)", "xn--bcher-kva.example"),  # a look-alike letter shows in its ASCII form
    ],
)
def test_a_link_shows_the_site_it_goes_to_after_its_words(text, site):
    out = render.inline_md(text)
    assert out.endswith(f'</a><span class="site"> ({site})</span>'), out
    assert "bank.example.com" not in out.split("</a>")[1]


def test_a_link_whose_words_already_name_its_site_shows_it_once():
    out = render.inline_md("[meet.example.com](https://meet.example.com/x)")
    assert 'class="site"' not in out and out.count("meet.example.com") == 2  # the href and the words


def test_the_site_is_escaped_and_a_bad_port_shows_no_site():
    assert 'class="site"' not in render.inline_md("[x](https://a.example:99999/)")
    out = render.inline_md("[x](https://a.example/&lt;)")
    assert "<span class=\"site\"> (a.example)</span>" in out


def test_the_today_page_shows_a_calendar_links_site():
    page = render.markdown("- 09:00 Planning, [Join](https://meet.example.com/abc)")
    assert '<span class="site"> (meet.example.com)</span>' in page
