"""The Lookout's console look: the page keys and annunciators, the Waiting page's work orders, the owl, the static files, and what a
device that is not paired (or a first-run page) is never shown. Invented data only; the only network is 127.0.0.1 on port 0."""

import dataclasses
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from apply_env import NOON
from lookout_html import assert_no_inline_code
from test_lookout import env, follow, origin, raise_ask, req, token  # noqa: F401 - `env` is a fixture
from test_lookout_firstrun import req as first_req
from test_lookout_firstrun import start, world  # noqa: F401 - `world` is a fixture

from midstory.lookout import live, render, server

STATIC = Path(server.__file__).resolve().parent / "static"
PAGES = ("/", "/today", "/status", "/changes", "/jobs", "/sources", "/privacy", "/setup")
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)
LIVE_PARTS = ('class="ann"', "PAGE SELECT", 'class="key', "/static/lookout.js", 'id="owl"', "annunciator")


@pytest.fixture
def calm(monkeypatch):
    monkeypatch.setattr(live, "claude_found", lambda: True)  # whatever this computer has, the lamps are judged on the home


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


def test_the_page_keys_come_before_the_screen_and_nothing_is_fixed(env):
    page = req(env, "GET", "/today")[2]
    assert page.index('class="panel top"') < page.index('class="panel bank') < page.index('class="crt ')
    assert page.index("PAGE SELECT") < page.index('class="crt ')
    assert "nav class=\"tabs\"" not in page
    css = (STATIC / "lookout.css").read_text()
    assert "position:fixed" not in css.replace(" ", "") and "position: fixed" not in css
    assert "light-dark(" not in css  # the apps' web views are Safari 17.0


def test_one_key_per_page_with_the_current_one_marked_and_lit(env, calm):
    page = req(env, "GET", "/status")[2]
    keys = re.findall(r'<a class="key([^"]*)" href="([^"]+)"( aria-current="page")?>', page)
    assert [k[1] for k in keys] == ["/", "/today", "/status", "/changes", "/jobs", "/sources", "/privacy", "/setup"]
    assert 'class="panel bank n8"' in page
    current = [k for k in keys if k[2]]
    assert len(current) == 1 and current[0][1] == "/status" and "lit-white" in current[0][0]
    assert all("lit-amber" not in k[0] for k in keys)  # nothing waits: Waiting is not lit


def test_waiting_key_is_amber_with_its_count_while_anything_waits(env, calm):
    raise_ask(env)
    raise_ask(env, title="Second")
    page = req(env, "GET", "/today")[2]
    assert re.search(r'<a class="key lit-amber" href="/">WAITING<small>2</small></a>', page)
    assert 'href="/today" aria-current="page"' in page


def test_the_voice_notes_page_makes_nine_keys(env, calm, monkeypatch):
    from midstory import config as config_mod

    assert 'href="/voice"' not in req(env, "GET", "/")[2]
    real = config_mod.load
    monkeypatch.setattr(config_mod, "load", lambda home: dataclasses.replace(real(home), voice_enabled=True))
    page = req(env, "GET", "/")[2]
    assert 'class="panel bank n9"' in page and len(re.findall(r'<a class="key', page)) == 9
    assert page.index('href="/today"') < page.index('href="/voice"') < page.index('href="/status"')


def test_the_title_bar_names_the_page_and_the_time(env):
    page = req(env, "GET", "/today")[2]
    assert '<h1 class="where">Today</h1>' in page and "MIDSTORY" in page
    assert "WED 02-DEC" in page and "12:00" in page
    assert 'class="bar-slot"' in page  # kept free at the left for the card colours


def test_theme_colour_follows_the_panel(env):
    page = req(env, "GET", "/")[2]
    assert render.THEME_LIGHT in page and render.THEME_DARK in page


# --------------------------------------------------------------------------------------------- annunciators


def test_the_annunciators_are_unlit_when_all_is_well(env, calm):
    page = req(env, "GET", "/status")[2]
    wins = re.findall(r'<div class="win ([a-z]+)"><span class="lg">([A-Z]+)</span><small>([^<]+)</small>', page)
    assert [w[1] for w in wins] == ["TIMER", "LOOKOUT", "CLAUDE", "ASKS"]
    assert all(w[0] == "off" for w in wins)
    assert dict((w[1], w[2]) for w in wins)["LOOKOUT"] == "ONLINE" and dict((w[1], w[2]) for w in wins)["ASKS"] == "NONE"
    assert "green" not in page and "win ok" not in page


def test_a_waiting_ask_lights_asks_amber_and_a_blocker_lights_it_red(env, calm):
    raise_ask(env)
    page = req(env, "GET", "/status")[2]
    assert '<div class="win amber"><span class="lg">ASKS</span><small>1 WAITING</small>' in page
    raise_ask(env, title="Blocking", blocks=True)
    page = req(env, "GET", "/status")[2]
    assert '<div class="win red"><span class="lg">ASKS</span><small>1 BLOCKING</small>' in page


def test_lamp_rules():
    def job(failing=False, ok=False):
        return SimpleNamespace(failing=failing, last_ok=datetime(2026, 12, 2, tzinfo=timezone.utc) if ok else None)

    def summary(jobs=(), asks=0, blockers=0):
        return SimpleNamespace(jobs=tuple(jobs), open_asks=asks, blockers=blockers)

    assert live.lamps(summary([job(ok=True)]), True)[0] == ("TIMER", "RUNNING", "off")
    assert live.lamps(summary([job()]), True)[0] == ("TIMER", "--", "off")  # never ran: not known, so not lit and not claimed
    assert live.lamps(summary([job(failing=True, ok=True)]), True)[0] == ("TIMER", "FAILING", "red")
    assert live.lamps(None, True)[0] == ("TIMER", "--", "off") and live.lamps(None, True)[3] == ("ASKS", "--", "off")
    assert live.lamps(summary(), False)[2] == ("CLAUDE", "NOT FOUND", "red")
    assert live.lamps(summary(), True)[2][2] == "off"


def test_a_page_still_draws_when_the_status_cannot_be_read(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(live.status_mod, "summary", boom)
    status, _, page = req(env, "GET", "/today")
    assert status == 200 and page.count("<small>--</small>") == 2  # TIMER and ASKS are not known: unlit, never a guess
    assert 'class="win amber"' not in page


# --------------------------------------------------------------------------------------------- the owl


def test_the_owl_has_three_states(env, calm):
    asleep = req(env, "GET", "/")[2]
    assert 'class="owl asleep"' in asleep and "All clear. The lookout is napping." in asleep and "zZ" in asleep
    assert '>-</span>,<span class="eye">-</span>)' in asleep
    raise_ask(env)
    awake = req(env, "GET", "/")[2]
    assert 'class="owl awake"' in awake and "napping" not in awake and '<span class="eyes">' in awake
    assert 'aria-hidden="true"' in awake and 'aria-label="The lookout.' in awake


def test_the_owl_is_happy_on_the_page_right_after_an_answer(env, calm):
    ask = raise_ask(env)
    resp = req(env, "POST", f"/asks/{ask.id}/answer", headers=origin(env),
               body={"token": token(env), "nonce": ask.nonce, "option": "no"})
    after = follow(env, resp)[2]
    assert 'class="owl happy"' in after and '<span class="eye">^</span>,<span class="eye">^</span>' in after
    assert "Your answer was recorded" in after and 'class="owl asleep"' in req(env, "GET", "/")[2]


def test_the_blink_stops_for_reduced_motion():
    css = (STATIC / "lookout.css").read_text()
    reduced = css[css.index("prefers-reduced-motion"):]
    assert "animation:none" in reduced


# --------------------------------------------------------------------------------------------- work orders


def test_work_orders_one_at_a_time_clamped_with_prev_and_next(env):
    for i in range(3):
        raise_ask(env, title=f"Order {i}")
    seen = {}
    for n in ("1", "2", "3", "0", "-4", "99", "abc", ""):
        status, _, page = req(env, "GET", f"/?n={n}")
        assert status == 200
        seen[n] = re.search(r"Work order (\d) of 3", page).group(1)
    assert seen == {"1": "1", "2": "2", "3": "3", "0": "1", "-4": "1", "99": "3", "abc": "1", "": "1"}
    page = req(env, "GET", "/?n=2")[2]
    assert 'rel="prev" href="/?n=1"' in page and 'rel="next" href="/?n=3"' in page
    first, last = req(env, "GET", "/?n=1")[2], req(env, "GET", "/?n=3")[2]
    assert 'rel="prev" href="/?n=3"' in first and 'rel="next" href="/?n=2"' in first  # it wraps round
    assert 'rel="next" href="/?n=1"' in last


def test_one_order_has_no_prev_or_next(env):
    raise_ask(env)
    page = req(env, "GET", "/")[2]
    assert "Work order 1 of 1" in page and 'rel="prev"' not in page and 'rel="next"' not in page


def test_after_an_answer_the_redirect_lands_on_the_first_still_waiting(env):
    asks_ = [raise_ask(env, title=f"Order {i}") for i in range(3)]
    shown = req(env, "GET", "/?n=3")[2]
    assert "Work order 3 of 3" in shown
    last = [a for a in asks_ if f"/asks/{a.id}/" in shown][0]
    resp = req(env, "POST", f"/asks/{last.id}/answer", headers=origin(env),
               body={"token": token(env), "nonce": last.nonce, "option": "no"})
    assert resp[0] == 303 and resp[1]["Location"].startswith("/?m=") and "n=" not in resp[1]["Location"]
    after = follow(env, resp)[2]
    assert "Work order 1 of 2" in after and "Your answer was recorded" in after


def test_a_work_order_shows_its_parts(env):
    raise_ask(env, title="Blocking one", blocks=True)
    page = req(env, "GET", "/")[2]
    assert "A job is waiting on this." in page and "Body text." in page
    assert '<span><u>D</u>o it</span><span class="sr"> (suggested)</span>' in page  # recommended: first letter marked
    assert 'class="tv def"' in page and 'placeholder="Or write a reply_"' in page and 'name="nonce"' in page
    assert 'name="token"' in page and "<textarea" in page


# --------------------------------------------------------------------------------------------- static files


@pytest.mark.parametrize(
    "path,ctype",
    [("/static/lookout.css", "text/css"), ("/static/lookout.js", "text/javascript"),
     ("/static/fonts/VT323-Regular.woff2", "font/woff2"), ("/static/fonts/ArchivoNarrow-Variable.woff2", "font/woff2")],
)
def test_static_files_are_served_with_their_types(env, path, ctype):
    status, headers, _ = req(env, "GET", path)
    assert status == 200 and headers["Content-Type"].startswith(ctype)
    assert headers["Content-Security-Policy"] == CSP and headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    ["/static/fonts/OFL-VT323.txt", "/static/fonts/README.md", "/static/fonts/", "/static/", "/static/lookout.py", "/static/nope.css",
     "/static/fonts/../lookout.css", "/static/fonts/%2e%2e/render.py", "/static/..%2frender.py", "/static/fonts/VT323-Regular.woff2/x",
     "/static//lookout.css", "/static/LOOKOUT.JS"],
)
def test_any_other_static_name_is_404(env, path):
    assert req(env, "GET", path)[0] == 404


def test_the_css_names_only_the_shipped_fonts_and_loads_nothing_from_the_web(env):
    css = (STATIC / "lookout.css").read_text()
    urls = re.findall(r"url\(([^)]+)\)", css)
    assert sorted(u.strip("\"'") for u in urls) == ["/static/fonts/ArchivoNarrow-Variable.woff2", "/static/fonts/VT323-Regular.woff2"]
    assert "http://" not in css and "https://" not in css and "@import" not in css
    assert "font-weight:100 900" in css and 'Menlo,"DejaVu Sans Mono",monospace' in css and '"Arial Narrow"' in css


def test_the_script_has_no_network_storage_or_sound():
    js = (STATIC / "lookout.js").read_text()
    for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "localStorage", "sessionStorage", "document.cookie", "Audio", "eval(", "import("):
        assert banned not in js, banned


# --------------------------------------------------------------------------------------------- nothing before pairing


def test_an_unpaired_request_sees_no_live_state_and_cannot_fetch_the_files(env, calm):
    raise_ask(env, title="Private question")
    for path in ("/", "/today", "/status", "/jobs", "/static/lookout.css", "/static/lookout.js",
                 "/static/fonts/VT323-Regular.woff2", "/static/fonts/ArchivoNarrow-Variable.woff2", "/manifest.webmanifest"):
        status, headers, page = req(env, "GET", path, paired=False)
        assert status == 401, path
        assert "Private question" not in page and "stylesheet" not in page and "<script" not in page, path
        assert not any(part in page for part in LIVE_PARTS), path
        assert "woff2" not in headers.get("Content-Type", "") and "javascript" not in headers.get("Content-Type", "")


def test_an_error_page_for_a_device_that_is_not_paired_has_bare_chrome(env, calm):
    raise_ask(env)
    status, _, page = req(env, "GET", "/", host="evil.example", paired=False)  # a wrong Host is refused before any pairing check
    assert status == 421 and "Private" not in page
    assert not any(part in page for part in LIVE_PARTS) and "WAITING" not in page and "ASKS" not in page
    assert "MIDSTORY LOOKOUT" in page  # the plate only
    paired_error = req(env, "GET", "/nope")[2]  # a paired device's error page does have the live parts
    assert 'class="ann"' in paired_error


def test_a_reused_thread_never_carries_live_state_to_an_unpaired_request(env):
    render.set_live(lambda: render.Live(waiting=9))
    try:
        assert render.layout("x", "", "").count("PAGE SELECT") == 1
        render.set_live(None)
        assert "PAGE SELECT" not in render.layout("x", "", "")
    finally:
        render.set_live(None)


def test_first_run_pages_have_the_look_with_bare_chrome(world):
    status, headers, page = first_req(world, "GET", f"/setup/{world.code}")
    assert status == 200 and '/static/lookout.css' in page and "MIDSTORY LOOKOUT" in page
    assert not any(part in page for part in LIVE_PARTS) and "WAITING" not in page and "manifest" not in page
    assert_no_inline_code(page)
    cookie = start(world)
    status, headers, page = first_req(world, "GET", "/setup", headers=cookie)
    assert status == 200 and 'class="crt"' in page and not any(part in page for part in LIVE_PARTS)
    assert_no_inline_code(page) and headers["Content-Security-Policy"] == CSP


@pytest.mark.parametrize(
    "path,ctype",
    [("/static/lookout.css", "text/css"), ("/static/lookout.js", "text/javascript"),
     ("/static/fonts/VT323-Regular.woff2", "font/woff2"), ("/static/fonts/ArchivoNarrow-Variable.woff2", "font/woff2")],
)
def test_first_run_serves_the_same_static_files_and_no_others(world, path, ctype):
    status, headers, _ = first_req(world, "GET", path)
    assert status == 200 and headers["Content-Type"].startswith(ctype)
    assert first_req(world, "GET", "/static/fonts/OFL-VT323.txt")[0] == 404
    assert first_req(world, "GET", "/static/..%2frender.py")[0] == 404


def _bottom_margin_em(rule: str) -> float:
    value = re.search(r"margin(?:-bottom)?:([^;]*);", rule).group(1).split()
    bottom = value[2] if len(value) >= 3 else value[0]
    return float(bottom.removesuffix("em")) if bottom.endswith("em") else 0.0


def test_dialogs_and_cards_leave_room_for_their_shadow():
    """A .dlg/.card is position:relative, so it paints over a plain button after it. Its bottom margin must be at least the
    shadow's downward reach, on wide and narrow screens, or the next box or button sits under the shadow."""
    css = (STATIC / "lookout.css").read_text()
    wide = re.search(r"^\.dlg, \.card \{[^}]*\}", css, re.M).group(0)
    narrow = re.search(r"@media \(max-width:560px\) \{[^\n]*?(\.dlg, \.card \{[^}]*\})", css).group(1)
    for rule in (wide, narrow):
        reach = float(re.search(r"box-shadow:[\d.]+ch ([\d.]+)em", rule).group(1))
        assert _bottom_margin_em(rule) >= reach, rule


def test_first_run_form_has_two_boxes_then_the_button_outside_them(world):
    cookie = start(world)
    _, _, page = first_req(world, "GET", "/setup", headers=cookie)
    assert page.count('<section class="card">') == 2
    assert page.count("</section>") >= 2
    assert re.search(r'</section><button type="submit" class="recommended">Set up Midstory</button>', page)
