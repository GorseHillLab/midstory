"""Page codes: the paired iPhone app asks for a 60-second one-time code and redeems it in its own web view, which gets a session
cookie as a child of the app device. Invented data only; the only network is 127.0.0.1 on an ephemeral port."""

import http.client
import json
from datetime import timedelta

import pytest
from test_lookout import NOON, env, req  # noqa: F401
from test_lookout_api import app, call, error_of, mask, pair_app  # noqa: F401

from midstory.cli import main
from midstory.lookout import pairing

KEYS = {"schema", "code", "expires"}


def page_code(e, token=None):
    status, _, body = call(e, "POST", "/api/v1/page-code", {}, token=token or e.app_token)
    assert status == 200, body
    return body["code"]


def redeem(e, code, *, headers=None):
    """The app's own POST of a page code from its web view: no cookie, and no Origin or Referer."""
    return req(e, "POST", f"/pair/{code}", body=b"", headers={"Content-Type": "text/plain", **(headers or {})}, paired=False)


def children(e):
    return [d for d in pairing.list_devices(e.home) if d.get("parent")]


def cookie_of(response):
    return response[1]["Set-Cookie"].split(";")[0]


def at(e, when):
    object.__setattr__(e.server.ctx, "now", lambda: when)  # the context is frozen; the tests keep the clock


def test_an_app_token_gets_a_page_code(app):  # noqa: F811
    status, _, body = call(app, "POST", "/api/v1/page-code", {}, token=app.app_token)
    assert status == 200 and set(body) == KEYS and body["schema"] == "midstory.api.page-code/1"
    assert len(body["code"]) >= 32 and body["expires"] == (NOON + timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_browser_cookie_is_refused(app):  # noqa: F811
    assert error_of(call(app, "POST", "/api/v1/page-code", {}, cookie=app.cookie)) == 401


def test_a_forgotten_app_device_is_refused(app):  # noqa: F811
    (device,) = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"]
    pairing.forget(app.home, device["id"])
    assert error_of(call(app, "POST", "/api/v1/page-code", {}, token=app.app_token)) == 401


def test_a_token_that_is_not_an_app_device_is_refused(app):  # noqa: F811
    token = pairing.use_code(app.home, pairing.new_code(app.home, NOON), "Example browser", NOON)
    assert error_of(call(app, "POST", "/api/v1/page-code", {}, token=token)) == 401
    assert error_of(call(app, "POST", "/api/v1/page-code", {}, token="not-a-token-0123456789")) == 401
    assert error_of(call(app, "POST", "/api/v1/page-code", {})) == 401


def test_a_page_code_needs_post_and_no_origin(app):  # noqa: F811
    assert error_of(call(app, "GET", "/api/v1/page-code", token=app.app_token)) == 405
    result = call(app, "POST", "/api/v1/page-code", {}, token=app.app_token, headers={"Origin": f"http://127.0.0.1:{app.port}"})
    assert error_of(result) == 403


def test_a_new_code_replaces_the_old_one(app):  # noqa: F811
    first, second = page_code(app), page_code(app)
    assert redeem(app, first)[0] == 401
    assert redeem(app, second)[0] == 303


def test_a_code_works_once(app):  # noqa: F811
    code = page_code(app)
    assert redeem(app, code)[0] == 303
    assert redeem(app, code)[0] == 401


def test_a_code_does_not_work_after_60_seconds(app):  # noqa: F811
    code = page_code(app)
    at(app, NOON + timedelta(seconds=61))
    assert redeem(app, code)[0] == 401
    assert children(app) == []
    fresh = page_code(app)  # made at the later time, it works at that time
    assert redeem(app, fresh)[0] == 303


def test_a_code_still_works_just_inside_60_seconds(app):  # noqa: F811
    code = page_code(app)
    at(app, NOON + timedelta(seconds=59))
    assert redeem(app, code)[0] == 303


def test_redeeming_makes_a_child_of_the_app_device(app):  # noqa: F811
    code = page_code(app)
    status, headers, _ = redeem(app, code)
    assert status == 303 and headers["Location"] == "/"
    (parent,) = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"]
    (child,) = children(app)
    assert child["kind"] == "browser" and child["parent"] == parent["id"] and child["name"] == "Example phone pages"
    assert req(app, "GET", "/", paired=False, headers={"Cookie": cookie_of((status, headers, "")), })[0] == 200


def test_a_second_redemption_replaces_the_first_child(app):  # noqa: F811
    first = cookie_of(redeem(app, page_code(app)))
    (old,) = children(app)
    second = cookie_of(redeem(app, page_code(app)))
    (new,) = children(app)
    assert new["id"] != old["id"]
    assert req(app, "GET", "/", paired=False, headers={"Cookie": first})[0] == 401
    assert req(app, "GET", "/", paired=False, headers={"Cookie": second})[0] == 200


def test_forgetting_the_parent_forgets_the_child(app):  # noqa: F811
    cookie = cookie_of(redeem(app, page_code(app)))
    other = pair_app(app, name="Other phone")
    (parent,) = [d for d in pairing.list_devices(app.home) if d["name"] == "Example phone"]
    pairing.forget(app.home, parent["id"])
    assert children(app) == []
    assert req(app, "GET", "/", paired=False, headers={"Cookie": cookie})[0] == 401
    assert call(app, "GET", "/api/v1/hello", token=other)[0] == 200  # the other app is untouched
    assert req(app, "GET", "/")[0] == 200  # so is the ordinary browser


def test_a_child_of_another_app_survives_when_a_different_parent_goes(app):  # noqa: F811
    other = pair_app(app, name="Other phone")
    mine = cookie_of(redeem(app, page_code(app)))
    theirs = cookie_of(redeem(app, page_code(app, other)))
    assert len(children(app)) == 2
    (parent,) = [d for d in pairing.list_devices(app.home) if d["name"] == "Other phone"]
    pairing.forget(app.home, parent["id"])
    assert req(app, "GET", "/", paired=False, headers={"Cookie": theirs})[0] == 401
    assert req(app, "GET", "/", paired=False, headers={"Cookie": mine})[0] == 200


def test_a_parent_forgotten_before_redemption_leaves_the_code_useless(app):  # noqa: F811
    code = page_code(app)
    (parent,) = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"]
    pairing.forget(app.home, parent["id"])
    assert redeem(app, code)[0] == 401
    assert children(app) == []


def test_the_child_cookie_is_a_session_cookie_that_the_api_refuses(app):  # noqa: F811
    response = redeem(app, page_code(app))
    header = response[1]["Set-Cookie"]
    assert "Max-Age" not in header and "Expires" not in header
    for part in ("HttpOnly", "SameSite=Strict", "Path=/"):
        assert part in header
    cookie = cookie_of(response)
    assert error_of(call(app, "GET", "/api/v1/hello", cookie=cookie)) == 401
    assert error_of(call(app, "POST", "/api/v1/page-code", {}, cookie=cookie)) == 401  # a child cannot mint a code
    assert req(app, "GET", "/", paired=False, headers={"Cookie": cookie})[0] == 200


def test_an_ordinary_browser_pairing_still_has_a_max_age(app):  # noqa: F811
    code = pairing.new_code(app.home, NOON)
    response = req(app, "POST", f"/pair/{code}", body=b"", headers={"Origin": f"http://127.0.0.1:{app.port}"}, paired=False)
    assert response[0] == 303 and "Max-Age=" in response[1]["Set-Cookie"]
    assert children(app) == []


def test_the_child_does_not_count_toward_the_device_cap(app, monkeypatch):  # noqa: F811
    cap = len(pairing.list_devices(app.home))  # the browser and the app already paired
    monkeypatch.setattr(pairing, "_MAX_DEVICES", cap)
    cookie = cookie_of(redeem(app, page_code(app)))  # a child at the cap: still made
    assert len(children(app)) == 1 and req(app, "GET", "/", paired=False, headers={"Cookie": cookie})[0] == 200
    with pytest.raises(pairing.PairingError):  # ... and it is not what filled the cap
        pairing.use_code(app.home, pairing.new_code(app.home, NOON), "one too many", NOON)
    pairing.forget(app.home, [d for d in pairing.list_devices(app.home) if d["kind"] == "browser" and not d.get("parent")][0]["id"])
    assert pairing.use_code(app.home, pairing.new_code(app.home, NOON), "fits now", NOON)  # one slot freed, the child didn't take it


def test_an_ordinary_code_still_needs_the_button(app):  # noqa: F811
    code = pairing.new_code(app.home, NOON)
    assert redeem(app, code)[0] == 401  # no Origin: the page-code path takes no ordinary code
    assert pairing.code_is_open(app.home, code, NOON)  # and it was not spent
    assert req(app, "POST", f"/pair/{code}", body=b"", headers={"Origin": "https://example.com"}, paired=False)[0] == 403
    assert req(app, "GET", f"/pair/{code}", paired=False)[0] == 200  # the link only shows the button
    assert children(app) == []


def test_a_page_code_is_no_ordinary_code(app):  # noqa: F811
    code = page_code(app)
    assert not pairing.code_is_open(app.home, code, NOON)
    assert req(app, "GET", f"/pair/{code}", paired=False)[0] == 401  # a link preview shows nothing and spends nothing
    assert pairing.use_code(app.home, code, "Example browser", NOON) is None
    assert pairing.use_code(app.home, code, "Example app", NOON, kind="app") is None
    status, _, body = call(app, "POST", "/api/v1/pair", {"code": code, "kind": "app", "name": "Intruder"})
    assert status == 401
    assert redeem(app, code)[0] == 303  # none of that spent it


def test_a_page_code_from_another_site_is_refused_and_not_spent(app):  # noqa: F811
    code = page_code(app)
    for origin in ("https://example.com", "null", f"http://127.0.0.1:{app.port + 1}"):
        assert req(app, "POST", f"/pair/{code}", body=b"", headers={"Origin": origin}, paired=False)[0] == 403
    assert req(app, "POST", f"/pair/{code}", body=b"", headers={"Referer": "https://example.com/x"}, paired=False)[0] == 403
    assert redeem(app, code)[0] == 303


WEBKIT_APP_POST = {"Origin": "null", "Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"}  # what WKWebView sends for load(POST)


def test_a_page_code_redeems_with_the_headers_webkit_sends(app):  # noqa: F811
    code = page_code(app)
    response = redeem(app, code, headers=WEBKIT_APP_POST)
    assert response[0] == 303 and response[1]["Location"] == "/"
    assert cookie_of(response).startswith(f"{pairing.COOKIE}=")
    assert len(children(app)) == 1


def test_a_null_origin_from_a_page_is_refused_and_not_spent(app):  # noqa: F811
    code = page_code(app)
    for site in ("cross-site", "same-site", "same-origin", ""):
        headers = {"Origin": "null", **({"Sec-Fetch-Site": site} if site else {})}
        assert redeem(app, code, headers=headers)[0] == 403, site
    with_referer = {**WEBKIT_APP_POST, "Referer": "https://example.com/x"}
    assert redeem(app, code, headers=with_referer)[0] == 403
    assert children(app) == []
    assert redeem(app, code, headers=WEBKIT_APP_POST)[0] == 303  # none of that spent it


def test_an_ordinary_code_is_not_redeemed_by_the_app_path_even_with_webkit_headers(app):  # noqa: F811
    code = pairing.new_code(app.home, NOON)
    assert redeem(app, code, headers=WEBKIT_APP_POST)[0] == 401
    assert pairing.code_is_open(app.home, code, NOON)
    assert children(app) == []


def test_a_page_code_is_stored_only_as_a_hash(app):  # noqa: F811
    code = page_code(app)
    cookie = cookie_of(redeem(app, code))
    for path in app.home.rglob("*"):
        if path.is_file():
            text = path.read_text(errors="replace")
            assert code not in text and cookie.split("=", 1)[1] not in text, path


def test_the_devices_list_shows_a_child_under_its_parent(app, capsys):  # noqa: F811
    redeem(app, page_code(app))
    assert main(["lookout", "devices", "--home", str(app.home)]) == 0
    lines = capsys.readouterr().out.splitlines()
    (parent,) = [i for i, line in enumerate(lines) if "Example phone" in line and not line.startswith(" ")]
    assert lines[parent + 1].startswith("    ") and "Example phone pages" in lines[parent + 1]
    assert main(["lookout", "devices", "--json", "--home", str(app.home)]) == 0
    listed = json.loads(capsys.readouterr().out)
    (child,) = [d for d in listed if d.get("parent")]
    assert child["parent"] == listed[[d["id"] for d in listed].index(child["parent"])]["id"]


def test_forget_on_the_command_line_takes_the_child_with_it(app, capsys):  # noqa: F811
    redeem(app, page_code(app))
    (parent,) = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"]
    assert main(["lookout", "forget", parent["id"], "--home", str(app.home)]) == 0
    assert children(app) == []


def test_the_page_code_json_matches_the_golden_file(app, golden):  # noqa: F811
    status, _, body = call(app, "POST", "/api/v1/page-code", {}, token=app.app_token)
    assert status == 200
    golden("api/page-code.json", mask(body, code=body["code"]))


def test_an_answer_made_in_the_phones_web_view_is_recorded_with_the_phone_as_its_source(app):  # noqa: F811
    from test_lookout import origin, raise_ask, token

    from midstory import asks

    cookie = cookie_of(redeem(app, page_code(app)))
    ask = raise_ask(app)
    status, _, _ = req(app, "POST", f"/asks/{ask.id}/answer",
                       body={"option": "yes", "nonce": ask.nonce, "token": token(app)}, headers={**origin(app), "Cookie": cookie})
    assert status == 303
    assert asks.get(app.home, ask.id).answer.via == "app-iphone"
    # a plain browser keeps the plain label
    plain = raise_ask(app)
    req(app, "POST", f"/asks/{plain.id}/answer", body={"option": "yes", "nonce": plain.nonce, "token": token(app)}, headers=origin(app))
    assert asks.get(app.home, plain.id).answer.via == "lookout"


@pytest.mark.parametrize("route, fn", [("/note", "post"), ("/check", "check")])
def test_notes_and_ticks_made_in_the_phones_web_view_carry_the_phone_as_their_source(app, monkeypatch, route, fn):  # noqa: F811
    from test_lookout import origin, token

    from midstory.lookout import pages_notes

    seen = []
    monkeypatch.setattr(pages_notes, fn, lambda *a, via="lookout", **k: seen.append(via) or ("x", "ok", ""))
    cookie = cookie_of(redeem(app, page_code(app)))
    req(app, "POST", route, body={"item": "x", "token": token(app)}, headers={**origin(app), "Cookie": cookie})
    req(app, "POST", route, body={"item": "x", "token": token(app)}, headers=origin(app))  # a plain browser
    assert seen == ["app-iphone", "lookout"]
