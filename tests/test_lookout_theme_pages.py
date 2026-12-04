"""The chosen theme on the Lookout's pages, the picker in Setup, and the retired card colours.
Invented data only; the only network is 127.0.0.1 on port 0."""

import re
from pathlib import Path

import pytest
from lookout_html import assert_no_inline_code
from test_lookout import env, origin, req, token  # noqa: F401 - `env` is a fixture

from midstory.lookout import server, theme

PAIRED_PAGES = ("/", "/today", "/setup", "/more")
STATIC = Path(server.__file__).parent / "static"


def post(e, fields):
    return req(e, "POST", "/theme", body=fields, headers=origin(e))


def root_theme(page):
    return re.search(r'<body class="org" data-theme="([a-z]+)"', page).group(1)


@pytest.mark.parametrize("name", theme.THEMES)
def test_each_saved_theme_is_on_every_paired_page(env, name):
    theme.save(env.home, name)
    for page in PAIRED_PAGES:
        status, _, html = req(env, "GET", page)
        assert status == 200 and root_theme(html) == name, page


def test_an_unreadable_theme_file_gives_system_and_the_page_still_draws(env):
    (env.home / "state").mkdir(exist_ok=True)
    (env.home / "state" / "theme.json").mkdir()  # not a regular file
    for page in PAIRED_PAGES:
        status, _, html = req(env, "GET", page)
        assert status == 200 and root_theme(html) == "system", page


def test_a_failing_theme_read_never_loses_a_page(env, monkeypatch):
    def boom(home):
        raise RuntimeError("nope")

    monkeypatch.setattr(theme, "load", boom)
    status, _, html = req(env, "GET", "/setup")
    assert status == 200 and root_theme(html) == "system" and "<h2>Theme</h2>" in html


def test_bare_pages_say_system_whatever_is_saved(env):
    theme.save(env.home, "amber")
    status, _, html = req(env, "GET", "/", host="evil.example", paired=False)  # refused before pairing: a bare error page
    assert status == 421 and root_theme(html) == "system" and "data-bare" in html and "amber" not in html
    status, _, html = req(env, "GET", "/more", paired=False)  # the not-paired page is bare too
    assert status == 401 and root_theme(html) == "system" and "data-bare" in html and "amber" not in html


def test_the_picker_lists_six_choices_in_order_with_the_saved_one_checked(env):
    theme.save(env.home, "paper")
    html = req(env, "GET", "/setup")[2]
    form = re.search(r'<form class="card themes" method="post" action="/theme">(.*?)</form>', html, flags=re.S).group(1)
    assert f'name="token" value="{token(env)}"' in form
    radios = re.findall(r'<input type="radio" name="theme" value="([a-z]+)"( checked)?>', form)
    assert [r[0] for r in radios] == list(theme.THEMES) and [r[0] for r in radios if r[1]] == ["paper"]
    assert re.findall(r"<span>([^<]+)</span>", form) == [theme.LABELS[n] for n in theme.THEMES]
    assert html.index("<h2>Theme</h2>") < html.index("What Midstory found")
    assert 'data-theme="amber" aria-hidden' in form and " style=" not in form


def test_a_paired_phone_sees_the_picker_and_can_post_it_but_not_the_rest_of_setup(env, monkeypatch):
    monkeypatch.setattr(server._Handler, "_client_ip", lambda self: "192.0.2.77")
    html = req(env, "GET", "/setup")[2]
    assert 'action="/theme"' in html and "except the theme" in html
    assert html.count('method="post"') == 1 and "/setup/timers/install" not in html
    assert post(env, {"token": token(env), "theme": "night"})[0] == 303 and theme.load(env.home) == "night"
    assert req(env, "POST", "/setup/demo", body={"token": token(env)}, headers=origin(env))[0] == 403


def test_the_themed_pages_have_no_inline_code_and_the_same_csp(env):
    theme.save(env.home, "backlight")
    for page in PAIRED_PAGES:
        status, headers, html = req(env, "GET", page)
        assert_no_inline_code(html, page)
        assert headers["Content-Security-Policy"] == server.CSP


def test_the_script_only_previews_a_theme_and_the_picker_keeps_its_save_button(env):
    js = (STATIC / "lookout.js").read_text()
    assert 'name === "theme"' in js and 'setAttribute("data-theme"' in js and 'getAttribute("action") === "/theme"' in js
    assert ".submit(" not in js and "requestSubmit" not in js
    assert '<button type="submit">Save</button>' in req(env, "GET", "/setup")[2]
    for banned in ("fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "document.cookie", "Audio"):
        assert banned not in js


def test_the_script_steps_through_the_themes_with_the_arrow_keys_itself():
    # Safari on a Mac doesn't focus a clicked radio button, so the browser's own arrow keys can't be relied on: the script
    # focuses the chosen theme and moves the choice itself, wrapping at the ends, and previews it without saving.
    js = (STATIC / "lookout.js").read_text()
    assert "radio.focus()" in js and "next.focus()" in js
    for key in ("ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"):
        assert key in js
    assert "% radios.length" in js and "next.checked = true" in js and "e.preventDefault()" in js


def test_every_theme_has_a_rule_and_system_follows_the_device_setting():
    css = (STATIC / "lookout.css").read_text()
    for name in theme.THEMES:
        if name != "system":
            assert f"[data-theme={name}]" in css, name
    assert re.search(r"@media \(prefers-color-scheme: dark\)\s*\{\s*\.org\[data-theme=system\]", css)


# ------------------------------------------------------------------------------------------ the card colours are gone


@pytest.mark.parametrize("url", ["/colors", "/colors.css"])
def test_the_colour_routes_are_404_for_a_paired_request(env, url):
    assert req(env, "GET", url)[0] == 404
    assert req(env, "POST", url, body={"token": token(env), "do": "reset-all"}, headers=origin(env))[0] == 404


def test_an_old_card_colours_file_is_left_alone_and_ignored(env):
    old = env.home / "state" / "card-colors.json"
    old.parent.mkdir(exist_ok=True)
    old.write_text('{"schema": 1, "keys": {}}')
    before = (old.read_bytes(), old.stat().st_mtime_ns)
    for page in PAIRED_PAGES + ("/colors.css",):
        req(env, "GET", page)
    assert (old.read_bytes(), old.stat().st_mtime_ns) == before
