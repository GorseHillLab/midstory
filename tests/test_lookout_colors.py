"""Card colours in the Lookout: the [▒] box, POST /colors, /colors.css, the Setup resets, and the app's own keys.
Invented data only; the only network is 127.0.0.1 on port 0."""

import json
import random
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from apply_env import NOON
from lookout_html import assert_no_inline_code
from test_lookout import env, origin, plant, raise_ask, req, token  # noqa: F401 - `env` is a fixture

from midstory import asks
from midstory.lookout import colors, pairing, server

CSP = server.CSP
FILE = "card-colors.json"


def post(e, fields, *, headers=None, **kw):
    return req(e, "POST", "/colors", body=fields, headers=origin(e) if headers is None else headers, **kw)


def form(e, key, do="roll", **more):
    return {"token": token(e), "key": key, "do": do, **more}


def saved(e):
    path = e.home / "state" / FILE
    return json.loads(path.read_text())["keys"] if path.exists() else {}


def css(e):
    status, headers, body = req(e, "GET", "/colors.css")
    assert status == 200
    return headers, body


def bar_text(page):
    return re.search(r'<h1 class="where"[^>]*>([^<]*)</h1>', page).group(1)


# ----------------------------------------------------------------------------------------------------- the box and the roll


def test_a_page_has_the_box_the_link_and_the_screens_class(env):
    page = req(env, "GET", "/today")[2]
    key = "page:today"
    assert page.index('href="/static/lookout.css"') < page.index('href="/colors.css"')
    assert f'<div class="crt {colors.class_name(key)}">' in page
    assert re.search(r'<span class="bar-slot"><form class="pal-form" method="post" action="/colors">.*?</form></span>', page)
    assert f'name="key" value="{key}"' in page and 'name="do" value="roll"' in page and "[▒]" in page
    assert key not in page.split('name="key"')[0]  # the raw key is only the form's value, never a class


def test_rolling_saves_colours_for_the_page_and_the_title_bar_names_the_byte(env):
    status, headers, _ = post(env, form(env, "page:today"))
    assert status == 303 and re.fullmatch(r"/today\?c=[0-9A-F]{2}", headers["Location"])
    scheme = saved(env)["page:today"]
    byte = headers["Location"][-2:]
    assert byte == f"{scheme['s'] * 16 + scheme['sf']:02X}"
    page = req(env, "GET", headers["Location"])[2]
    assert bar_text(page) == f"COLORS {byte}" and 'data-label="Today"' in page
    assert bar_text(req(env, "GET", "/today")[2]) == "Today"  # the word is for that one page view
    headers2, sheet = css(env)
    assert headers2["Content-Type"] == "text/css; charset=utf-8" and headers2["Cache-Control"] == "no-store"
    assert headers2["Content-Security-Policy"] == CSP
    assert f".{colors.class_name('page:today')}{{" in sheet and "page:today" not in sheet and sheet.count("{") == 1
    assert set(re.findall(r"#[0-9a-f]{6}", sheet)) <= set(colors.CGA)


def test_the_error_box_keeps_a_red_background_in_every_scheme(env):
    for _ in range(5):
        post(env, form(env, "page:status"))
        assert "--e-bg:#aa0000" in css(env)[1]


def test_a_card_s_colours_follow_its_source(env):
    first = raise_ask(env, title="One")
    second = raise_ask(env, title="Two")
    other = asks.raise_ask(env.home, module="notes.daily", title="Three", body="x", options=[asks.Option("yes", "Do it", True), asks.Option("no", "Not now")],
                           action=asks.Action(on="yes", do="set_setting", params={"key": "a", "value": "b"}), dedupe_key="z", now=NOON)
    pages = [req(env, "GET", f"/?n={i}")[2] for i in (1, 2, 3)]
    by_title = {t: next(p for p in pages if f"<h2>{t}</h2>" in p) for t in ("One", "Two", "Three")}  # find each card's page
    assert first and second and other
    cls = {t: re.search(r'class="crt (cc-[0-9a-f]{12})"', p).group(1) for t, p in by_title.items()}
    assert cls["One"] == cls["Two"] == colors.class_name("from:demo") != cls["Three"] == colors.class_name("from:notes.daily")
    status, headers, _ = post(env, form(env, "from:demo", n="2"))
    assert status == 303 and headers["Location"].startswith("/?n=2&c=")
    assert list(saved(env)) == ["from:demo"]
    sheet = css(env)[1]
    assert f".{cls['One']}{{" in sheet and cls["Three"] not in sheet and "demo" not in sheet


def test_nothing_waiting_uses_the_waiting_pages_own_key(env):
    page = req(env, "GET", "/")[2]
    assert colors.class_name("page:waiting") in page and 'name="key" value="page:waiting"' in page


def test_a_damaged_asks_module_never_reaches_a_class_or_a_form_and_falls_back_to_the_page(env):
    hostile = 'x"><script>alert(1)</script>'
    for module in (hostile, "a}body{display:none}", "", "../../x"):
        plant(env, raise_ask(env, title=f"Card {len(module)}"), module=module)
    for n in (1, 2, 3, 4):
        status, _, page = req(env, "GET", f"/?n={n}")
        assert status == 200
        assert "<script>alert" not in page and "display:none" not in page and "../../x" not in page
        assert f'<div class="crt {colors.class_name("page:waiting")}">' in page and 'name="key" value="page:waiting"' in page


def test_the_generated_rules_set_exactly_the_role_variables_the_stylesheet_defines(env):
    base = (Path(server.__file__).parent / "static" / "lookout.css").read_text()
    block = re.search(r"\.crt \{(.*?)background:var\(--s-bg\)", base, re.S).group(1)
    defined = set(re.findall(r"--([a-z]+(?:-[a-z]+)?):", block))
    post(env, form(env, "page:today"))
    rule = css(env)[1].split("{", 1)[1]
    generated = set(re.findall(r"--([a-z]+(?:-[a-z]+)?):", rule))
    assert generated == defined and {"s-bg", "e-bg", "sh", "tsh", "in-fg", "l-add"} <= defined


def test_reset_puts_standard_colours_back(env):
    post(env, form(env, "page:today"))
    post(env, form(env, "page:status"))
    status, headers, _ = post(env, form(env, "page:today", "reset"))
    assert status == 303 and headers["Location"] == "/today?c=STD"
    assert list(saved(env)) == ["page:status"]
    assert bar_text(req(env, "GET", headers["Location"])[2]) == "STANDARD COLORS"
    status, headers, _ = post(env, {"token": token(env), "do": "reset-all", "back": "setup"})
    assert status == 303 and headers["Location"] == "/setup?c=STD" and saved(env) == {}


def test_the_setup_page_lists_every_coded_source_and_page_with_a_reset_each(env):
    assert "No source or page has colors" in req(env, "GET", "/setup")[2]
    raise_ask(env)
    post(env, form(env, "from:demo"))
    post(env, form(env, "page:jobs"))
    page = req(env, "GET", "/setup")[2]
    assert "Cards from demo" in page and "The jobs page" in page and "Reset all" in page
    assert page.count('name="do" value="reset"') == 2 and page.count('name="do" value="reset-all"') == 1
    assert page.count('name="back" value="setup"') == 3
    # a Reset button works from that page and comes back to it
    status, headers, _ = post(env, {"token": token(env), "key": "page:jobs", "do": "reset", "back": "setup"})
    assert status == 303 and headers["Location"] == "/setup?c=STD" and list(saved(env)) == ["from:demo"]


# ---------------------------------------------------------------------------------------------------------- refusals


def test_a_missing_or_wrong_token_is_refused(env):
    for fields in (
        {"key": "page:today", "do": "roll"},
        {"token": "wrong", "key": "page:today", "do": "roll"},
        {"token": "", "key": "page:today", "do": "roll"},
    ):
        assert post(env, fields)[0] == 403
    assert saved(env) == {}


def test_a_foreign_or_missing_origin_is_refused(env):
    for headers in ({"Origin": "http://evil.example"}, {"Origin": f"http://127.0.0.1:{env.port + 1}"}, {}, {"Referer": "http://evil.example/x"}):
        assert post(env, form(env, "page:today"), headers=headers)[0] == 403
    assert saved(env) == {}


@pytest.mark.parametrize(
    "key",
    ["from:x}body{display:none}", "from:a</style>", "page:../../x", "page:nope", "", "from:", "page:today\n", "from:a b", "from:<script>alert(1)</script>",
     "from:" + "a" * 61, "javascript:alert(1)", "page:Today"],
)
def test_a_hostile_or_bad_key_is_refused_and_nothing_is_written_or_reflected(env, key):
    before = css(env)[1]
    for do in ("roll", "reset"):
        status, headers, body = post(env, form(env, key, do))
        assert status == 400 and "Location" not in headers
        assert key.strip() == "" or key not in body
        assert "<script>" not in body
    assert saved(env) == {} and not (env.home / "state" / FILE).exists()
    assert css(env)[1] == before


def test_a_bad_do_is_refused(env):
    for do in ("", "delete", "ROLL", "roll\n"):
        assert post(env, form(env, "page:today", do))[0] == 400
    assert saved(env) == {}


def test_an_unpaired_request_cannot_post_or_fetch_the_style_sheet(env):
    status, _, body = req(env, "GET", "/colors.css", paired=False)
    assert status == 401 and "{" not in body
    status, _, _ = req(env, "POST", "/colors", body=form(env, "page:today"), headers=origin(env), paired=False)
    assert status == 401 and saved(env) == {}


def test_a_get_of_colors_is_not_a_route(env):
    assert req(env, "GET", "/colors")[0] == 404


def test_the_way_back_is_always_a_fixed_local_page(env):
    for back in ("//evil.example", "https://evil.example/", "/status", "..", "javascript:alert(1)", "today ", "http://127.0.0.1/", "SETUP"):
        status, headers, _ = post(env, form(env, "page:today", back=back, next="//evil.example", url="https://evil.example", redirect="//x"))
        loc = headers["Location"]
        assert status == 303 and loc.startswith("/") and not loc.startswith("//") and "evil" not in loc
        assert re.fullmatch(r"/today\?c=[0-9A-F]{2}", loc), loc
    for n in ("abc", "-1", "99999", "1;2", "//x", "1 ", "٣"):
        loc = post(env, form(env, "from:demo", n=n))[1]["Location"]
        assert re.fullmatch(r"/(\?c=[0-9A-F]{2}|\?n=[0-9]{1,4}&c=[0-9A-F]{2})", loc), loc
    for name, path in colors.PAGES.items():
        loc = post(env, form(env, f"page:{name}"))[1]["Location"]
        assert loc.startswith(path) and not loc.startswith("//")
    # reset-all checks no key: a made-up page key, or any other junk, still goes back to a fixed page, never an error
    for key in ("page:bogus", "page:", "page:__class__", "from:../x", "x" * 300):
        status, headers, _ = post(env, {"token": token(env), "do": "reset-all", "key": key})
        assert status == 303 and headers["Location"] == "/?c=STD", key


def test_the_200_key_cap_refuses_a_new_key_but_a_known_one_still_rolls(env):
    rng = random.Random(11)
    path = env.home / "state"
    path.mkdir(exist_ok=True)
    (path / FILE).write_text(json.dumps({"schema": 1, "keys": {f"from:m{i}": colors.roll(rng) for i in range(200)}}))
    status, headers, _ = post(env, form(env, "from:brand-new"))
    assert status == 303 and "m=" in headers["Location"] and "c=" not in headers["Location"]
    assert "from:brand-new" not in saved(env) and len(saved(env)) == 200
    shown = req(env, "GET", headers["Location"])[2]
    assert "Too many sources and pages" in shown
    old = saved(env)["from:m3"]
    status, headers, _ = post(env, form(env, "from:m3"))
    assert "c=" in headers["Location"] and len(saved(env)) == 200 and saved(env)["from:m3"] != old
    assert post(env, form(env, "from:m4", "reset"))[0] == 303 and len(saved(env)) == 199
    assert post(env, form(env, "from:brand-new"))[1]["Location"].count("c=") == 1


def test_a_tampered_file_never_makes_an_error_page(env):
    state = env.home / "state"
    state.mkdir(exist_ok=True)
    good = colors.roll(random.Random(12))
    for text in ("not json", "[]", "\x00", json.dumps({"keys": {"from:a": dict(good, sf=99), "from:x}": good}}), "x" * 400_000):
        (state / FILE).write_text(text)
        for path in ("/", "/today", "/setup", "/colors.css"):
            status, _, body = req(env, "GET", path)
            assert status == 200, (path, text[:20])
        assert "{" not in css(env)[1]
    (state / FILE).write_text("not json")
    assert post(env, form(env, "page:today"))[0] == 303 and list(saved(env)) == ["page:today"]  # a roll repairs it


def test_a_phone_paired_request_can_roll_and_reset(env, monkeypatch):
    monkeypatch.setattr(server._Handler, "_client_ip", lambda self: "192.0.2.77")  # a documentation-only address: not this computer
    page = req(env, "GET", "/setup")[2]
    assert "Change this on your computer" in page and 'action="/colors"' in page  # the colour forms are the only forms
    assert post(env, form(env, "page:today"))[0] == 303 and "page:today" in saved(env)
    assert post(env, form(env, "page:today", "reset"))[0] == 303 and saved(env) == {}


def test_the_csp_is_unchanged_and_no_page_has_an_inline_style(env):
    raise_ask(env)
    post(env, form(env, "from:demo"))
    post(env, form(env, "page:setup"))
    for path in ("/", "/today", "/setup", "/colors.css", "/status?c=4E", "/setup?c=STD"):
        status, headers, page = req(env, "GET", path)
        assert status == 200 and headers["Content-Security-Policy"] == CSP
        if path != "/colors.css":
            assert_no_inline_code(page, path)
    status, headers, _ = post(env, form(env, "bad"))
    assert headers["Content-Security-Policy"] == CSP


def test_the_title_bar_word_is_only_ever_two_hex_digits_or_std(env):
    for word in ("<b>x</b>", "4e", "ZZ", "4E4E", "STD "):
        page = req(env, "GET", "/today?c=" + quote(word))[2]
        # The page holds a random token and hex class names, which can contain "4e" or "ZZ" by chance, so look at the page
        # without those: what is left must not carry the word.
        rest = re.sub(r'cc-[0-9a-f]{12}|name="token" value="[^"]*"', "", page)
        assert bar_text(page) == "Today" and word not in rest
    assert bar_text(req(env, "GET", "/today?c=STD")[2]) == "STANDARD COLORS"


def test_the_script_holds_to_reset_and_still_has_no_network_or_storage():
    js = (Path(server.__file__).parent / "static" / "lookout.js").read_text()
    assert '"pal"' in js and "700" in js and '"reset"' in js and "pointercancel" in js and "pointerleave" in js
    for banned in ("fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "document.cookie", "innerHTML"):
        assert banned not in js


# --------------------------------------------------------------------------------------------- the app's own keys


def app_cookie(e):
    """An app device, then its web view's page-code child: the cookie of the browser an app's web view uses."""
    app_token = pairing.use_code(e.home, pairing.new_code(e.home, NOON, kind="app"), "Example phone", NOON, kind="app")
    assert app_token
    device = next(d for d in pairing.list_devices(e.home) if d["kind"] == "app")
    code, _ = pairing.new_page_code(e.home, device["id"], NOON)
    session = pairing.use_page_code(e.home, code, NOON)
    assert session
    return f"{pairing.COOKIE}={session}"


def test_only_an_apps_web_view_sees_record_and_settings(env):
    ordinary = req(env, "GET", "/")[2]
    assert "/app/record" not in ordinary and "/app/settings" not in ordinary and "RECORD" not in ordinary
    view = req(env, "GET", "/", headers={"Cookie": app_cookie(env)})[2]
    assert re.search(r'<header class="panel top">.*<nav class="appkeys"[^>]*><a class="key" href="/app/record">RECORD</a>'
                     r'<a class="key" href="/app/settings">SETTINGS</a></nav></header>', view, re.S)
    assert len(re.findall(r'<a class="key', view)) == 8 + 2
    assert "class=\"panel bank n8\"" in view  # the page keys are unchanged
    for path in ("/today", "/setup", "/nothing-here"):
        assert "/app/record" in req(env, "GET", path, headers={"Cookie": app_cookie(env)})[2]
        assert "/app/record" not in req(env, "GET", path)[2]


def test_the_app_paths_answer_404_to_everyone(env):
    for path in ("/app/record", "/app/settings"):
        assert req(env, "GET", path)[0] == 404
        assert req(env, "GET", path, headers={"Cookie": app_cookie(env)})[0] == 404
        assert req(env, "GET", path, paired=False)[0] == 401


def test_a_web_view_can_roll_colours_too(env):
    cookie = app_cookie(env)
    status, headers, _ = req(env, "GET", "/")
    page = req(env, "GET", "/", headers={"Cookie": cookie})[2]
    tok = re.search(r'name="token" value="([^"]+)"', page).group(1)
    status, headers, _ = req(env, "POST", "/colors", body={"token": tok, "key": "page:waiting", "do": "roll"},
                             headers={**origin(env), "Cookie": cookie})
    assert status == 303 and "page:waiting" in saved(env)


# ------------------------------------------------------------------------------------------------------------ ?ask=


def titled(page):
    found = re.search(r"<h2>([^<]*)</h2>", page)
    return found.group(1) if found else None


def test_ask_opens_that_work_order_on_waiting(env):
    one = raise_ask(env, title="First one")
    two = raise_ask(env, title="Second one")
    three = raise_ask(env, title="Third one")
    shown = {a.id: titled(req(env, "GET", f"/?ask={a.id}")[2]) for a in (one, two, three)}
    assert sorted(shown.values()) == ["First one", "Second one", "Third one"]
    first = titled(req(env, "GET", "/")[2])
    assert first == titled(req(env, "GET", "/?n=1")[2])
    order = {titled(req(env, "GET", f"/?n={i}")[2]): i for i in (1, 2, 3)}
    for a in (one, two, three):
        assert f"Work order {order[shown[a.id]]} of 3" in req(env, "GET", f"/?ask={a.id}")[2]


def test_ask_that_is_not_a_work_order_still_waiting_shows_the_first(env):
    raise_ask(env, title="First one")
    two = raise_ask(env, title="Second one")
    first = titled(req(env, "GET", "/")[2])
    bad = ("nope", "../../etc/passwd", "", "<script>", "20261202T121503Z-3f9a0c1e", "ask-" + "0" * 40, "%00")
    for wanted in bad:
        status, _, page = req(env, "GET", "/?ask=" + wanted.replace("<", "%3C"))
        assert status == 200 and titled(page) == first and "Work order 1 of 2" in page
        assert wanted not in page or wanted == ""
    status, _, page = req(env, "GET", f"/?ask={two.id}&n=1")
    assert status == 200 and titled(page) == titled(req(env, "GET", f"/?ask={two.id}")[2])


def test_ask_wins_over_n_and_a_closed_one_shows_the_first(env):
    one = raise_ask(env, title="First one")
    raise_ask(env, title="Second one")
    asks.answer(env.home, one.id, option="no", nonce=one.nonce, via="lookout", handlers=env.handlers, now=NOON)
    status, _, page = req(env, "GET", f"/?ask={one.id}&n=2")
    assert status == 200 and "Work order 1 of 1" in page and titled(page) == "Second one"
