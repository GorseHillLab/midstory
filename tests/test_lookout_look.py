"""The Lookout's organizer look: the title tab and the strip of four buttons, the quiet status line, More, the Waiting page's cards,
the owl, the colours and their contrast, the static files, and what a device that is not paired (or a first-run page) is never
shown. Invented data only; the only network is 127.0.0.1 on port 0."""

import dataclasses
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from apply_env import NOON
from lookout_html import assert_no_inline_code
from test_lookout import env, follow, origin, raise_ask, req, token  # noqa: F401 - `env` is a fixture
from test_lookout_api import app  # noqa: F401 - a fixture: an environment with a paired app
from test_lookout_firstrun import req as first_req
from test_lookout_firstrun import start, world  # noqa: F401 - `world` is a fixture
from test_lookout_pagecode import cookie_of, page_code, redeem

from midstory.agents import FAILURE_SENTENCES
from midstory.lookout import live, pairing, render, server

STATIC = Path(server.__file__).resolve().parent / "static"
PAGES = ("/", "/today", "/status", "/changes", "/jobs", "/sources", "/privacy", "/setup", "/more")
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)
LIVE_PARTS = ('class="strip"', 'class="status"', "/static/lookout.js", 'class="owl', 'aria-label="Pages"', 'class="clock"', "manifest")
FONTS = ("DotGothic16-Regular.woff2", "AtkinsonHyperlegible-Regular.woff2", "AtkinsonHyperlegible-Bold.woff2")


def job(failing=False, ok=False, reason=None):
    return SimpleNamespace(failing=failing, last_ok=datetime(2026, 12, 2, tzinfo=timezone.utc) if ok else None,
                           streak_status="failed" if failing else None, streak_reason=reason if failing else None)


def summary(jobs=(), asks=0, blockers=0):
    return SimpleNamespace(jobs=tuple(jobs), open_asks=asks, blockers=blockers)


@pytest.fixture
def calm(monkeypatch):
    """Whatever this computer has, the status line is judged on the home: `claude` found, and one job that has run well."""
    monkeypatch.setattr(live, "claude_found", lambda: True)
    real = live.status_items
    monkeypatch.setattr(live, "status_items", lambda summary, claude: (render.Status("Timer"),) + real(summary, claude)[1:])


def status_of(page):
    return re.search(r'<div class="status".*?</div>(?=<main)', page, re.S).group(0)


# --------------------------------------------------------------------------------------------- nothing inline, same CSP


@pytest.mark.parametrize("path", PAGES + ("/nope",))
def test_no_page_has_inline_code_and_the_csp_is_unchanged(env, path):
    raise_ask(env)
    status, headers, page = req(env, "GET", path)
    assert status in (200, 404)
    assert_no_inline_code(page, path)
    assert headers["Content-Security-Policy"] == CSP == server.CSP


def test_the_other_pages_have_no_inline_code_either(env):
    for path in ("/voice", "/note?item=nothing"):
        status, headers, page = req(env, "GET", path)
        assert_no_inline_code(page, path)
        assert headers["Content-Security-Policy"] == CSP


# --------------------------------------------------------------------------------------------- the chrome


def test_the_title_tab_names_the_page_with_the_clock_and_no_battery(env):
    page = req(env, "GET", "/today")[2]
    assert re.search(r'<header class="hd"><h1 class="tab">Today</h1><span class="clock"[^>]*>', page)
    assert "Wed 2 Dec" in page and "12:00" in page
    assert "attery" not in page  # the Lookout does not know a battery level
    assert page.index('class="hd"') < page.index('class="status"') < page.index("<main") < page.index('class="strip"')
    assert '<body class="org" data-theme="system">' in page


def test_one_element_of_markup_serves_the_phone_and_the_companion_window(env):
    page = req(env, "GET", "/")[2]
    assert page.count('<nav class="strip"') == 1 and page.count("<main") == 1
    css = (STATIC / "lookout.css").read_text()
    assert "@media (min-width:900px)" in css  # CSS alone makes the buttons a column on the left


def test_four_buttons_with_the_current_one_marked(env, calm):
    page = req(env, "GET", "/changes")[2]
    strip = re.search(r'<nav class="strip" aria-label="Pages">(.*?)</nav>', page, re.S).group(1)
    links = re.findall(r'<a href="([^"]+)"( aria-current="page")?>.*?</span>([A-Za-z]+)</a>', strip)
    assert [(h, label) for h, _, label in links] == [("/", "Waiting"), ("/today", "Today"), ("/changes", "Changes"), ("/more", "More")]
    assert [h for h, current, _ in links if current] == ["/changes"]
    assert page.count('aria-current="page"') == 1


@pytest.mark.parametrize("path", ["/more", "/status", "/jobs", "/sources", "/privacy", "/setup", "/voice"])
def test_more_is_current_while_a_page_listed_in_it_is_open(env, path):
    page = req(env, "GET", path)[2]
    assert re.findall(r'<a href="([^"]+)" aria-current="page">', page) == ["/more"]


def test_an_error_page_lights_no_button(env):
    assert 'aria-current="page"' not in req(env, "GET", "/nope")[2]


def test_waitings_button_and_tab_carry_its_count_while_anything_waits(env, calm):
    assert 'class="cnt"' not in req(env, "GET", "/")[2] and 'class="tabn"' not in req(env, "GET", "/")[2]
    raise_ask(env)
    raise_ask(env, title="Second")
    page = req(env, "GET", "/today")[2]
    assert '<a href="/"><span class="ic">' in page and '<span class="cnt">2</span></span>Waiting</a>' in page
    assert 'class="tabn"' not in page  # the tab carries it only on Waiting itself
    assert '<h1 class="tab">Waiting <span class="tabn">2</span></h1>' in req(env, "GET", "/")[2]


def test_the_page_buttons_are_the_only_thing_fixed(env):
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    assert css.count("position:fixed") == 1 and "position: fixed" not in css and "sticky" not in css
    rule = re.search(r"\.strip \{([^}]*)\}", css).group(1)
    assert "position:fixed" in rule and "env(safe-area-inset-bottom" in rule  # padded for the home indicator
    assert "light-dark(" not in css  # the apps' web views are Safari 17.0


def test_theme_colour_follows_the_screens_of_classic_and_night(env):
    page = req(env, "GET", "/")[2]
    assert f'content="{render.THEME_LIGHT}" media="(prefers-color-scheme: light)"' in page
    assert f'content="{render.THEME_DARK}" media="(prefers-color-scheme: dark)"' in page
    themes = parse_themes()
    assert render.THEME_LIGHT.lower() == themes["classic"]["--screen"].lower()
    assert render.THEME_DARK.lower() == themes["night"]["--screen"].lower()


def test_the_web_manifest_follows_the_light_screen(env):
    manifest = req(env, "GET", "/manifest.webmanifest")[2]
    assert f'"theme_color": "{render.THEME_LIGHT}"' in manifest and f'"background_color": "{render.THEME_LIGHT}"' in manifest


# --------------------------------------------------------------------------------------------- More


def test_more_lists_its_pages_and_voice_only_when_it_is_on(env, monkeypatch):
    from midstory import config as config_mod

    page = req(env, "GET", "/more")[2]
    assert re.findall(r'<a class="row lnk" href="([^"]+)"', page) == ["/status", "/jobs", "/sources", "/privacy", "/setup"]
    assert "/app/record" not in page and "/app/settings" not in page
    real = config_mod.load
    monkeypatch.setattr(config_mod, "load", lambda home: dataclasses.replace(real(home), voice_enabled=True))
    page = req(env, "GET", "/more")[2]
    assert re.findall(r'<a class="row lnk" href="([^"]+)"', page)[-2:] == ["/setup", "/voice"]


def test_record_and_settings_show_only_in_an_apps_own_web_view(app):  # noqa: F811
    ordinary = req(app, "GET", "/more")[2]
    assert "/app/" not in ordinary
    inside = req(app, "GET", "/more", paired=False, headers={"Cookie": cookie_of(redeem(app, page_code(app)))})
    assert inside[0] == 200
    links = re.findall(r'<a class="row lnk" href="([^"]+)"', inside[2])
    assert links[:2] == ["/app/record", "/app/settings"] and links[2:4] == ["/status", "/jobs"]
    for path in ("/app/record", "/app/settings"):  # the app catches these; the Lookout itself has nothing there
        assert req(app, "GET", path)[0] == 404


def test_more_is_behind_the_same_gate_as_the_other_pages(env):
    status, _, page = req(env, "GET", "/more", paired=False)
    assert status == 401 and "Status" not in page and "/status" not in page


# --------------------------------------------------------------------------------------------- the status line


def test_the_status_line_is_one_quiet_line_while_all_is_well(env, calm):
    line = status_of(req(env, "GET", "/status")[2])
    assert line.count("<div") == 2 and '<div class="s-ok">Timer · Lookout · Claude</div>' in line  # the group and the one line
    assert "blk" not in line and "Waiting" not in line  # asks waiting are not a lamp


def test_waiting_asks_are_not_in_the_status_line(env, calm):
    raise_ask(env)
    assert "blk" not in status_of(req(env, "GET", "/today")[2])


def test_the_item_that_needs_a_look_becomes_a_block_in_words(env, calm, monkeypatch):
    monkeypatch.setattr(live, "claude_found", lambda: False)
    line = status_of(req(env, "GET", "/today")[2])
    assert '<div class="blk"><span><b>Claude not found</b></span><a href="/status">Status' in line
    assert '<div class="s-ok">Timer · Lookout</div>' in line


def test_a_blocking_ask_adds_a_fourth_item_only_while_one_blocks(env, calm):
    raise_ask(env, title="Ordinary")
    assert "waiting on you</b>" not in req(env, "GET", "/today")[2].split("<main")[0]
    raise_ask(env, title="Blocking", blocks=True)
    assert '<div class="blk"><span><b>A job is waiting on you</b></span><a href="/">' in status_of(req(env, "GET", "/today")[2])
    raise_ask(env, title="Blocking too", blocks=True)
    assert "2 jobs are waiting on you" in status_of(req(env, "GET", "/today")[2])


def test_status_item_rules():
    def items(*a, **k):
        return [(i.name, i.state, i.words) for i in live.status_items(*a, **k)]

    assert items(summary([job(ok=True)]), True) == [("Timer", "ok", ""), ("Lookout", "ok", ""), ("Claude", "ok", "")]
    assert items(summary([job()]), True)[0] == ("Timer", "unknown", "--")  # never ran: not known, so not claimed
    assert items(summary([job(failing=True, ok=True)]), True)[0] == ("Timer", "bad", "Timer failing")
    assert items(None, True)[0] == ("Timer", "unknown", "--")
    assert items(summary(), False)[2] == ("Claude", "bad", "Claude not found")


def test_a_job_failing_for_claudes_reason_names_claude_not_the_timer():
    def items(*a, **k):
        return [(i.name, i.state, i.words) for i in live.status_items(*a, **k)]

    signed_out = job(failing=True, ok=True, reason=FAILURE_SENTENCES["not_signed_in"])
    limit = job(failing=True, ok=True, reason=FAILURE_SENTENCES["usage_limit"])
    other = job(failing=True, ok=True, reason="The agent run failed, so nothing was proposed.")
    assert items(summary([signed_out, signed_out]), True) == [
        ("Timer", "ok", ""), ("Lookout", "ok", ""), ("Claude", "bad", "Claude signed out")]
    assert items(summary([limit]), True)[::2] == [("Timer", "ok", ""), ("Claude", "bad", "Claude at its limit")]
    # a failure Midstory can't name is still the timer's, and Claude is named too when its reason is known
    assert items(summary([signed_out, other]), True)[::2] == [("Timer", "bad", "Timer failing"), ("Claude", "bad", "Claude signed out")]
    assert items(summary([other]), True)[2] == ("Claude", "ok", "")
    # no `claude` on the PATH wins over what the last runs said
    assert items(summary([signed_out]), False)[2] == ("Claude", "bad", "Claude not found")


def test_a_page_still_draws_when_the_status_cannot_be_read(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(live.status_mod, "summary", boom)
    status, _, page = req(env, "GET", "/today")
    assert status == 200 and "Timer --" in page and 'class="cnt"' not in page  # not known: shown as "--", never a guess
    monkeypatch.setattr(live, "build", boom)  # even when all of it fails
    status, _, page = req(env, "GET", "/today")
    assert status == 200 and "Timer -- · Lookout -- · Claude --" in page


# --------------------------------------------------------------------------------------------- the owl


def test_the_owl_has_three_states(env, calm):
    asleep = req(env, "GET", "/")[2]
    assert '<svg class="owl asleep xl"' in asleep and "All clear. The lookout is napping." in asleep and "zZ" not in asleep
    raise_ask(env)
    awake = req(env, "GET", "/")[2]
    assert 'class="owl awake' in awake and "napping" not in awake and 'class="owl asleep' not in awake


def test_the_owl_is_drawn_in_cells_decorative_and_nothing_else(env, calm):
    raise_ask(env)
    page = req(env, "GET", "/")[2]
    for svg in re.findall(r"<svg class=\"owl.*?</svg>", page):
        assert 'aria-hidden="true"' in svg and "<path" in svg and "<button" not in svg
    assert "Hoo" not in page and "<button" not in page.split("<svg")[0]
    css = (STATIC / "lookout.css").read_text()
    assert "@keyframes" not in css and "animation" not in css  # no blink


def test_the_owl_is_happy_on_the_page_right_after_an_answer(env, calm):
    ask = raise_ask(env)
    resp = req(env, "POST", f"/asks/{ask.id}/answer", headers=origin(env),
               body={"token": token(env), "nonce": ask.nonce, "option": "no"})
    after = follow(env, resp)[2]
    assert 'class="owl happy' in after and "Your answer was recorded" in after
    assert 'class="owl asleep' in req(env, "GET", "/")[2]


# --------------------------------------------------------------------------------------------- Waiting: one card at a time


def test_cards_one_at_a_time_clamped_with_prev_and_next(env):
    for i in range(3):
        raise_ask(env, title=f"Order {i}")
    seen = {}
    for n in ("1", "2", "3", "0", "-4", "99", "abc", ""):
        status, _, page = req(env, "GET", f"/?n={n}")
        assert status == 200
        seen[n] = re.search(r"(\d) of 3 &middot; from", page).group(1)
    assert seen == {"1": "1", "2": "2", "3": "3", "0": "1", "-4": "1", "99": "3", "abc": "1", "": "1"}
    page = req(env, "GET", "/?n=2")[2]
    assert 'rel="prev" href="/?n=1"' in page and 'rel="next" href="/?n=3"' in page
    first, last = req(env, "GET", "/?n=1")[2], req(env, "GET", "/?n=3")[2]
    assert 'rel="prev" href="/?n=3"' in first and 'rel="next" href="/?n=2"' in first  # it wraps round
    assert 'rel="next" href="/?n=1"' in last


def test_the_next_card_shows_dimmed_under_the_open_one(env):
    raise_ask(env, title="First card")
    raise_ask(env, title="Second card")
    titles = [re.search(r"<h2>([^<]+)</h2>", req(env, "GET", f"/?n={n}")[2]).group(1) for n in (1, 2)]
    page = req(env, "GET", "/?n=1")[2]
    assert re.search(rf'<a class="card next" href="/\?n=2">.*?2 of 2 &middot; {titles[1]}</span>', page, re.S)
    assert "opacity:.85" in (STATIC / "lookout.css").read_text()


def test_one_card_has_no_prev_or_next_and_no_next_card(env):
    raise_ask(env)
    page = req(env, "GET", "/")[2]
    assert "1 of 1 &middot; from" in page and 'rel="prev"' not in page and 'rel="next"' not in page and 'class="card next"' not in page


def test_waitings_list_has_a_row_for_each_card_linking_to_it_with_the_open_one_marked(env):
    for title in ("Alpha card", "Beta card", "Gamma card"):
        raise_ask(env, title=title)
    titles = [re.search(r"<h2>([^<]+)</h2>", req(env, "GET", f"/?n={n}")[2]).group(1) for n in (1, 2, 3)]
    assert sorted(titles) == ["Alpha card", "Beta card", "Gamma card"]
    page = req(env, "GET", "/?n=2")[2]
    rows = re.findall(r'<a class="item( on)?" href="(/\?n=\d)"( aria-current="true")?>.*?<span class="t">([^<]+)</span>', page)
    assert [(r[1], r[3]) for r in rows] == [(f"/?n={i}", t) for i, t in enumerate(titles, 1)]  # one row per card, in the cards' order
    assert [bool(r[0]) for r in rows] == [False, True, False] and [bool(r[2]) for r in rows] == [False, True, False]
    assert "3 waiting on you" in page and page.count("demo &middot; 12:00</span>") == 3  # source and the time it was raised, in the Lookout's zone
    css = (STATIC / "lookout.css").read_text()
    assert re.search(r"\.wlist \{ display:none; \}", css)  # a phone has Prev and Next instead; the list is for the window


def test_with_nothing_waiting_the_sleeping_owl_sits_alone(env):
    page = req(env, "GET", "/")[2]
    assert 'class="wlist"' not in page and 'class="nap"' in page and "See Today" in page


def test_after_an_answer_the_redirect_lands_on_the_first_still_waiting(env):
    asks_ = [raise_ask(env, title=f"Order {i}") for i in range(3)]
    shown = req(env, "GET", "/?n=3")[2]
    assert "3 of 3 &middot; from" in shown
    last = [a for a in asks_ if f'action="/asks/{a.id}/answer"' in shown][0]
    resp = req(env, "POST", f"/asks/{last.id}/answer", headers=origin(env),
               body={"token": token(env), "nonce": last.nonce, "option": "no"})
    assert resp[0] == 303 and resp[1]["Location"].startswith("/?m=") and "n=" not in resp[1]["Location"]
    after = follow(env, resp)[2]
    assert "1 of 2 &middot; from" in after and "Your answer was recorded" in after


def test_a_card_shows_its_parts(env):
    raise_ask(env, title="Blocking one", blocks=True)
    page = req(env, "GET", "/")[2]
    assert "A job is waiting on this." in page and "Body text." in page
    assert 'class="bang"' not in page and 'class="chk"' not in page  # no decorative box or "!" (the maintainer's choice, 12-04)
    assert 'class="btn on">Do it<span class="sr"> (suggested)</span></button>' in page  # the suggested option is the filled one
    assert 'class="btn">Not now</button>' in page
    assert re.search(r'<label for="t-[^"]+">Or write a reply</label><textarea', page) and 'name="nonce"' in page
    assert 'name="token"' in page and "<u>" not in page


def test_a_diff_is_monochrome_a_bold_plus_and_a_struck_minus(env):
    from test_lookout import raise_apply, write_plan

    sha = "a" * 64
    raise_apply(env, sha)
    write_plan(env, sha, "--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -1 +1,2 @@\n alpha\n+new line\n-old line\n")
    page = req(env, "GET", "/")[2]
    assert '<span class="add"><b>+</b>new line</span>' in page
    assert '<span class="del"><b>−</b><s>old line</s></span>' in page  # the sign is not struck, the text is
    css = (STATIC / "lookout.css").read_text()
    assert "text-decoration:line-through" in css and "font-weight:700" in css


# --------------------------------------------------------------------------------------------- static files


@pytest.mark.parametrize(
    "path,ctype",
    [("/static/lookout.css", "text/css"), ("/static/lookout.js", "text/javascript")]
    + [(f"/static/fonts/{name}", "font/woff2") for name in FONTS],
)
def test_static_files_are_served_with_their_types(env, path, ctype):
    status, headers, _ = req(env, "GET", path)
    assert status == 200 and headers["Content-Type"].startswith(ctype)
    assert headers["Content-Security-Policy"] == CSP and headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    ["/static/fonts/OFL-DotGothic16.txt", "/static/fonts/README.md", "/static/fonts/", "/static/", "/static/lookout.py", "/static/nope.css",
     "/static/fonts/../lookout.css", "/static/fonts/%2e%2e/render.py", "/static/..%2frender.py", "/static/fonts/DotGothic16-Regular.woff2/x",
     "/static//lookout.css", "/static/LOOKOUT.JS", "/static/fonts/VT323-Regular.woff2", "/static/fonts/ArchivoNarrow-Variable.woff2"],
)
def test_any_other_static_name_is_404(env, path):
    assert req(env, "GET", path)[0] == 404


def test_the_retired_console_fonts_are_gone():
    assert sorted(p.name for p in (STATIC / "fonts").glob("*.woff2")) == sorted(FONTS)
    assert sorted(render.STATIC) == sorted(["/static/lookout.css", "/static/lookout.js"] + [f"/static/fonts/{n}" for n in FONTS])


def test_the_css_names_only_the_shipped_fonts_and_loads_nothing_from_the_web():
    css = (STATIC / "lookout.css").read_text()
    urls = re.findall(r"url\(([^)]+)\)", css)
    assert sorted(u.strip("\"'") for u in urls) == sorted(f"/static/fonts/{n}" for n in FONTS)
    assert "http://" not in css and "https://" not in css and "@import" not in css


def test_the_script_has_no_network_storage_or_sound():
    js = (STATIC / "lookout.js").read_text()
    for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "localStorage", "sessionStorage", "document.cookie", "Audio", "eval(", "import("):
        assert banned not in js, banned
    assert "Hoo" not in js and "pal" not in js  # the owl no longer talks and the colour box is gone
    assert 'F([1-4])' in js and "PageUp" in js and "PageDown" in js


def test_the_page_pulls_in_no_colour_box_or_colour_sheet(env):
    page = req(env, "GET", "/setup")[2]
    assert "/colors" not in page and "▒" not in page and "Card colors" not in page and "card colors" not in page


# --------------------------------------------------------------------------------------------- the colours


THEMES = ("classic", "backlight", "paper", "night", "amber")
ROLES = ("--ink", "--ink-2", "--screen", "--strip", "--strip-ink", "--strip-on", "--grid", "--tint")


def _declared(body):
    return dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body))


def parse_themes():
    """The role values of each theme, from the style sheet's one rule per theme."""
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    out = {}
    for name in THEMES:
        rules = [body for sel, body in re.findall(r"(?m)^([^@{}\n]+)\{([^{}]*)\}", css) if f"[data-theme={name}]" in sel]
        assert len(rules) == 1, name
        out[name] = _declared(rules[0])
    return out


def parse_system_dark():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    found = re.search(r"@media \(prefers-color-scheme: dark\) \{\s*\.org\[data-theme=system\] \{([^}]*)\}\s*\}", css)
    assert found, "no dark-mode block for Match the system"
    return _declared(found.group(1))


def rgba(value):
    value = value.strip()
    if value.startswith("#"):
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    nums = [float(x) for x in re.fullmatch(r"rgba\(([^)]*)\)", value).group(1).split(",")]
    return (nums[0], nums[1], nums[2], nums[3])


def over(top, back):
    """A colour with alpha a over an opaque background b is colour x a + b x (1 - a), per channel."""
    a = top[3]
    return tuple(top[i] * a + back[i] * (1 - a) for i in range(3)) + (1.0,)


def luminance(c):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])


def ratio(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def pairs(theme):
    """The nine pairs of look.md's contrast rule: (name, text, background), each blended over the theme's screen."""
    v = {k: rgba(theme[k]) for k in ROLES}
    screen = v["--screen"]
    card = over(v["--tint"], screen)
    dimmed = over(v["--ink"][:3] + (0.85,), screen)
    return [
        ("ink on screen", v["--ink"], screen),
        ("screen on ink", screen, v["--ink"]),
        ("quiet ink on screen", v["--ink-2"], screen),
        ("ink on card", v["--ink"], card),
        ("quiet ink on card", v["--ink-2"], card),
        ("the dimmed second card", dimmed, screen),
        ("strip labels on the strip", v["--strip-ink"], v["--strip"]),
        ("the current button on the strip", v["--strip-on"], v["--strip"]),
        ("strip on the count badge", v["--strip"], v["--strip-on"]),
    ]


@pytest.mark.parametrize("name", THEMES)
def test_every_pair_in_every_theme_is_readable(name):
    theme = parse_themes()[name]
    assert set(ROLES) <= set(theme)
    for pair, text, back in pairs(theme):
        assert ratio(text, back) >= 4.5, f"{name}: {pair} is {ratio(text, back):.2f}"


def test_the_lowest_figures_match_the_rules_page():
    lowest = {name: min(ratio(t, b) for _, t, b in pairs(theme)) for name, theme in parse_themes().items()}
    assert {k: round(v, 2) for k, v in lowest.items()} == {"classic": 6.28, "backlight": 6.96, "paper": 7.82, "night": 5.88, "amber": 5.64}


def test_match_the_system_is_classic_in_light_and_night_in_dark():
    themes = parse_themes()
    dark = parse_system_dark()
    for role in ROLES:
        assert dark[role] == themes["night"][role], role  # the dark block equals Night, variable for variable
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    assert re.search(r"(?m)^\.org,\[data-theme=classic\] \{", css)  # the root's own colours are Classic's


def test_no_colour_is_written_outside_the_theme_rules():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    rest = re.sub(r"(?m)^(?:\.org|\[data-theme=\w+\])[^{}\n]*\{[^{}]*--ink:[^{}]*\}", "", css)
    rest = re.sub(r"  \.org\[data-theme=system\] \{[^}]*\}", "", rest)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", rest)  # every other rule uses the role variables


def test_the_page_root_carries_the_theme_and_every_page_shows_match_the_system(env):
    for path in ("/", "/today", "/more", "/setup", "/nope"):
        assert '<body class="org" data-theme="system">' in req(env, "GET", path)[2], path


# --------------------------------------------------------------------------------------------- nothing before pairing


LOOK_FILES = [("/static/lookout.css", "text/css")] + [(f"/static/fonts/{n}", "font/woff2") for n in FONTS]
BEHIND_PAIRING = ("/", "/today", "/status", "/jobs", "/more", "/static/lookout.js", "/manifest.webmanifest", "/icon-180.png",
                  "/icon-192.png", "/icon-512.png")


def test_an_unpaired_request_sees_no_live_state_and_cannot_fetch_the_script_manifest_or_icons(env, calm):
    raise_ask(env, title="Private question")
    for path in BEHIND_PAIRING:
        status, headers, page = req(env, "GET", path, paired=False)
        assert status == 401, path
        assert "Private question" not in page and "<script" not in page, path
        assert not any(part in page for part in LIVE_PARTS), path
        assert "javascript" not in headers.get("Content-Type", "") and "image/png" not in headers.get("Content-Type", "")
        assert 'href="/static/lookout.css"' in page and "data-bare" in page and 'class="tab"' in page, path


@pytest.mark.parametrize("path,ctype", LOOK_FILES)
def test_an_unpaired_device_may_load_the_style_sheet_and_fonts(env, path, ctype):
    status, headers, body = req(env, "GET", path, paired=False)
    assert status == 200 and headers["Content-Type"].startswith(ctype)
    assert headers["Content-Security-Policy"] == CSP and headers["X-Content-Type-Options"] == "nosniff"
    assert req(env, "GET", path)[2] == body  # the same fixed file a paired device gets
    assert req(env, "GET", path, host="evil.example", paired=False)[0] == 421  # a wrong Host is still refused first
    assert req(env, "POST", path, paired=False)[0] == 401  # only a read
    assert req(env, "HEAD", path, paired=False)[0] == 401  # GET only, as on the paired path


def test_the_pair_page_and_the_not_paired_page_have_the_look_with_bare_chrome(env, calm):
    code = pairing.new_code(env.home, NOON)
    status, headers, page = req(env, "GET", f"/pair/{code}", paired=False)
    assert status == 200 and 'href="/static/lookout.css"' in page and '<body class="org" data-theme="system" data-bare>' in page
    assert '<h1 class="tab">Pair this device</h1>' in page and not any(part in page for part in LIVE_PARTS)
    assert page.count("<button") == 1 and page.count("<form") == 1
    assert f'<form method="post" action="/pair/{code}"><button type="submit" class="recommended">Pair this device</button></form>' in page
    assert_no_inline_code(page) and headers["Content-Security-Policy"] == CSP
    status, _, page = req(env, "GET", "/", paired=False)
    assert status == 401 and '<h1 class="tab">Not paired</h1>' in page and "This device isn't paired" in page
    assert "midstory lookout pair" in page and "<form" not in page and not any(part in page for part in LIVE_PARTS)
    assert "waiting on you" not in page and "Waiting" not in page
    assert_no_inline_code(page)


def test_an_error_page_for_a_device_that_is_not_paired_has_bare_chrome(env, calm):
    raise_ask(env)
    status, _, page = req(env, "GET", "/", host="evil.example", paired=False)  # a wrong Host is refused before any pairing check
    assert status == 421 and "Private" not in page
    assert not any(part in page for part in LIVE_PARTS) and "waiting on you" not in page
    assert 'class="hd"' in page and "data-bare" in page  # the screen and the title tab only
    paired_error = req(env, "GET", "/nope")[2]  # a paired device's error page does have the live parts
    assert 'class="strip"' in paired_error and 'class="status"' in paired_error


def test_a_reused_thread_never_carries_live_state_to_an_unpaired_request(env):
    render.set_live(lambda: render.Live(waiting=9))
    try:
        assert render.layout("x", "", "").count('class="strip"') == 1
        render.set_live(None)
        assert 'class="strip"' not in render.layout("x", "", "")
    finally:
        render.set_live(None)


def test_first_run_pages_have_the_look_with_bare_chrome(world):
    status, headers, page = first_req(world, "GET", f"/setup/{world.code}")
    assert status == 200 and "/static/lookout.css" in page and 'class="tab"' in page
    assert not any(part in page for part in LIVE_PARTS) and "Waiting" not in page
    assert_no_inline_code(page)
    cookie = start(world)
    status, headers, page = first_req(world, "GET", "/setup", headers=cookie)
    assert status == 200 and '<body class="org" data-theme="system" data-bare>' in page and not any(part in page for part in LIVE_PARTS)
    assert_no_inline_code(page) and headers["Content-Security-Policy"] == CSP


@pytest.mark.parametrize(
    "path,ctype",
    [("/static/lookout.css", "text/css"), ("/static/lookout.js", "text/javascript")] + [(f"/static/fonts/{n}", "font/woff2") for n in FONTS],
)
def test_first_run_serves_the_same_static_files_and_no_others(world, path, ctype):
    status, headers, _ = first_req(world, "GET", path)
    assert status == 200 and headers["Content-Type"].startswith(ctype)
    assert first_req(world, "GET", "/static/fonts/OFL-DotGothic16.txt")[0] == 404
    assert first_req(world, "GET", "/static/..%2frender.py")[0] == 404


def test_first_run_form_has_two_boxes_then_the_button_outside_them(world):
    cookie = start(world)
    _, _, page = first_req(world, "GET", "/setup", headers=cookie)
    assert page.count('<section class="card">') == 2
    assert page.count("</section>") >= 2
    assert re.search(r'</section><button type="submit" class="recommended">Set up Midstory</button>', page)


# --------------------------------------------------------------------------------------------- type
def _rules(css):
    return re.findall(r"(?m)^\s*([^@{}\n/][^{}\n]*)\{([^{}]*)\}", css)


def test_the_pixel_font_is_only_for_the_two_big_titles():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    users = [sel.strip() for sel, body in _rules(css) if "var(--dot)" in body and not body.lstrip().startswith("--dot")]
    assert users == [".org .card.open > h2, .org h2.big"]  # the open question's title and the empty state's headline
    assert len(re.findall(r"var\(--dot\)", css)) == 1


def test_the_big_titles_are_24px_on_a_phone_and_32px_in_a_wide_window():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    assert re.search(r"\.org \.card\.open > h2, \.org h2\.big \{ font:400 24px/", css)
    wide = css[css.index("@media (min-width:900px)"):]
    assert re.search(r"\.wmain > \.card\.open > h2 \{ font-size:32px;", wide)
    assert re.search(r"\.org h2\.big \{ font-size:32px;", wide)


def test_tab_clock_headings_buttons_and_badges_are_atkinson_bold():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "lookout.css").read_text(), flags=re.S)
    bold = r'font:700 (\d+)px/[\d.]+(?:px)? "Atkinson Hyperlegible"'
    for sel in (r"\.tab", r"\.clock", r"\.org h2, \.org h3, \.org h4", r"\.dlg \.dt", r"\.notice\.error::before",
                r"\.org button, \.org \.btn", r"\.cnt"):
        m = re.search(sel + r" \{[^}]*" + bold, css)
        assert m, sel
        assert int(m.group(1)) >= 13


# --------------------------------------------------------------------------------------------- UI pass fixes (12-03)


def test_status_jobs_have_a_narrow_block_beside_the_table():
    from midstory.lookout import render

    h = SimpleNamespace(job="commitments.daily", state="shadow", never_run=True, last_status=None, consecutive_failures=0)
    page = render.status_page("All quiet.", [h])
    assert '<div class="list jtable"><table>' in page  # the table stays for a wide screen
    assert '<div class="jb"><strong>commitments.daily</strong><span>shadow</span><span>Last run: not yet</span>' in page
    css = (STATIC / "lookout.css").read_text()
    assert "@media (max-width:600px) { .jtable { display:none; } .jblocks { display:block; } }" in css


def test_trim_note_leaves_out_the_first_heading_and_empty_headings():
    from midstory.lookout.render import trim_note

    daily = "# 2026-12-02\n\n## Brief\n\n## Meetings\n- Standup with Pat Example\n\n## Notes\n\n### Later\n"
    assert trim_note(daily) == "## Meetings\n- Standup with Pat Example"
    assert trim_note("# Open commitments\n\n- [ ] Send the draft to Pat Example\n") == "- [ ] Send the draft to Pat Example"
    assert trim_note("## Kept\ntext\n### Sub\n\n## Next\nmore") == "## Kept\ntext\n\n## Next\nmore"


def test_waiting_says_the_module_name_and_changes_explains_shadow(env):
    from midstory.lookout import render

    ask = raise_ask(env)
    page = render.asks_page([ask], "t", None, names={"demo": "Demo notes"})
    assert "from Demo notes" in page and '<span class="s">Demo notes' in page
    assert "from demo<" in render.asks_page([ask], "t", None)  # no match: the id
    assert render._from_name("kernel", {}) == "Midstory"
    assert "Jobs in shadow show here after their first run." in render.changes_page([], [], "t", None, shadow_jobs=2)
    assert "No jobs are running in shadow." in render.changes_page([], [], "t", None)


# ------------------------------------------------------------------ Changes in the home's zone; the clock keeps time


def _change(kind="change", files=1):
    return SimpleNamespace(
        kind=kind, summary="Filed a note", at=datetime(2026, 12, 4, 3, 44, tzinfo=timezone.utc), module="morning-brief",
        files=["Daily/a.md"] * files, pruned=False, run_id="20261204T034400Z-aaaaaaaa",
    )


def test_changes_say_the_time_in_the_homes_zone_the_module_name_and_one_file_or_two():
    render.set_live(lambda: render.Live(zone="America/New_York"))
    try:
        page = render.changes_page([_change(), _change("undo", 2)], [], "t", None, names={"morning-brief": "Morning brief"})
        plain = render.changes_page([_change()], [], "t", None)
    finally:
        render.set_live(None)
    assert "Changed 2026-12-03 22:44 by Morning brief, 1 file<" in page
    assert "Undone 2026-12-03 22:44 by Morning brief, 2 files<" in page
    assert "file(s)" not in page and "03:44" not in page
    assert "by morning-brief" in plain  # no name known: the id


def test_the_clock_carries_its_zone_only_when_it_shows_the_real_time():
    for ticking in (True, False):
        render.set_live(lambda: render.Live(day="Wed 2 Dec", clock="8:35", zone="America/New_York", ticking=ticking))
        try:
            page = render.layout("Today", "/today", "<p>x</p>")
        finally:
            render.set_live(None)
        has = '<span class="clock" data-zone="America/New_York">' in page
        assert has == ticking, ticking  # a demo's fixed time (the video, the README pictures) is left as served
    assert "connect-src" not in server.CSP and "unsafe" not in server.CSP


def test_live_ticks_on_the_real_clock_and_not_on_a_fixed_one(tmp_path):
    from datetime import timedelta

    from midstory.lookout import live as live_mod

    real = SimpleNamespace(now=lambda: datetime.now(timezone.utc), jobs=lambda: {})
    fixed = SimpleNamespace(now=lambda: datetime.now(timezone.utc) - timedelta(days=2), jobs=lambda: {})
    assert live_mod.build(tmp_path, real).ticking is True
    assert live_mod.build(tmp_path, fixed).ticking is False


def test_the_script_formats_the_clock_as_the_server_does():
    import json
    import shutil
    import subprocess
    from zoneinfo import ZoneInfo

    node = shutil.which("node")
    if not node:
        pytest.skip("no node to run the page script")
    cases = [("2026-12-04T03:44:00+00:00", "America/New_York"), ("2026-12-03T05:05:00+00:00", "Europe/Berlin"),
             ("2026-12-03T00:00:00+00:00", "Pacific/Auckland"), ("2026-07-15T23:59:00+00:00", "America/Los_Angeles"),
             ("2026-12-03T12:00:00+00:00", "UTC"), ("2026-09-08T09:05:00+00:00", "Europe/London")]  # en-GB says "Sept"
    script = (
        "const m = {exports: {}}; const doc = {addEventListener() {}, querySelector() { return null; }};"
        "new Function('module', 'document', require('fs').readFileSync(process.argv[1], 'utf8'))(m, doc);"
        "const out = JSON.parse(process.argv[2]).map(([t, z]) => m.exports.clockParts(new Date(t), z));"
        "console.log(JSON.stringify(out));"
    )
    done = subprocess.run([node, "-e", script, str(STATIC / "lookout.js"), json.dumps(cases)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    for (when, zone), got in zip(cases, json.loads(done.stdout)):
        now = datetime.fromisoformat(when).astimezone(ZoneInfo(zone))  # the expressions live.build uses
        assert got == {"day": f"{now:%a} {now.day} {now:%b}", "clock": f"{now.hour}:{now.minute:02d}"}, (when, zone, got)


def test_the_jobs_state_buttons_line_up_in_their_row():
    # `.card form + form` gives a second form a top margin; in the row of state buttons that put the second button lower
    css = (STATIC / "lookout.css").read_text()
    assert ".card .state-btns form + form" in css
