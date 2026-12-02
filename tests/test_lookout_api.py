"""The Lookout's JSON API for native apps: pairing, proof, the checks table, asks, undo, bodies and logs.
Invented data only; the only network is 127.0.0.1 on an ephemeral port."""

import http.client
import inspect
import json
import logging
from datetime import timedelta
from pathlib import Path

import pytest
from apply_env import POLICY, op, proposal, put
from test_lookout import NOON, RUN, asks, env, raise_apply, raise_ask  # noqa: F401

from midstory import voice
from midstory.ids import new_id
from midstory.lookout import api, pairing
from midstory.lookout import server as lookout_server

PAIRED_KEYS = {"schema", "token", "device_id", "kernel", "api"}


def call(e, method, path, body=None, *, token=None, cookie=None, headers=None, host=None, ctype="application/json", raw=None):
    """One API request. Returns (status, headers, parsed JSON). `body` is encoded as JSON unless `raw` bytes are given."""
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{e.port}"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if cookie:
        h["Cookie"] = cookie
    data = raw
    if body is not None and raw is None:
        data = json.dumps(body).encode("utf-8")
    if data is not None and ctype:
        h["Content-Type"] = ctype
    h.update(headers or {})
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read().decode("utf-8", "replace")
    out = (r.status, dict(r.getheaders()), json.loads(text) if text else None)
    conn.close()
    return out


def pair_app(e, platform="iphone", name="Example phone"):
    """Pair an app device the way the app does and return its token."""
    code = pairing.new_code(e.home, NOON, kind="app")
    status, _, body = call(e, "POST", "/api/v1/pair", {"code": code, "name": name, "platform": platform, "app_version": "1.0"})
    assert status == 200, body
    return body["token"]


@pytest.fixture
def app(env):  # noqa: F811
    env.app_token = pair_app(env)
    return env


def error_of(result):
    status, _, body = result
    assert set(body) == {"error"} and isinstance(body["error"], str) and body["error"].endswith(".")
    return status


# ------------------------------------------------------------------ pairing through the API


def test_the_right_code_gives_a_token_that_works(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON, kind="app")
    status, _, body = call(env, "POST", "/api/v1/pair", {"code": code, "name": "Example phone", "platform": "iphone", "app_version": "1.0"})
    assert status == 200 and set(body) == PAIRED_KEYS
    assert body["schema"] == "midstory.api.paired/1" and body["api"] == 1 and len(body["token"]) >= 40
    (device,) = [d for d in pairing.list_devices(env.home) if d["kind"] == "app"]
    assert device["id"] == body["device_id"] and device["platform"] == "iphone" and device["name"] == "Example phone"
    status, _, hello = call(env, "GET", "/api/v1/hello", token=body["token"])
    assert status == 200 and hello["device_id"] == body["device_id"] and hello["name"] == "Example phone"
    assert hello["schema"] == "midstory.api.hello/1" and hello["api"] == 1


def test_a_used_code_is_refused(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON, kind="app")
    assert call(env, "POST", "/api/v1/pair", {"code": code})[0] == 200
    assert error_of(call(env, "POST", "/api/v1/pair", {"code": code})) == 401


def test_an_expired_code_is_refused(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON - timedelta(minutes=30))
    assert error_of(call(env, "POST", "/api/v1/pair", {"code": code})) == 401
    assert not [d for d in pairing.list_devices(env.home) if d["kind"] == "app"]


@pytest.mark.parametrize("code", ["x" * 30, "short", "../../etc/passwd", ""])
def test_a_wrong_code_is_refused(env, code):  # noqa: F811
    pairing.new_code(env.home, NOON)
    assert call(env, "POST", "/api/v1/pair", {"code": code})[0] in (400, 401)
    assert not [d for d in pairing.list_devices(env.home) if d["kind"] == "app"]


def test_a_pairing_body_that_is_not_json_gets_415(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON)
    form = f"code={code}".encode()
    assert error_of(call(env, "POST", "/api/v1/pair", raw=form, ctype="application/x-www-form-urlencoded")) == 415
    assert error_of(call(env, "POST", "/api/v1/pair", raw=form, ctype="")) == 415
    assert pairing.code_is_open(env.home, code, NOON)  # nothing was spent


def test_any_origin_header_gets_403_and_spends_nothing(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON)
    for origin in (f"http://127.0.0.1:{env.port}", "https://example.com", "null"):
        assert error_of(call(env, "POST", "/api/v1/pair", {"code": code}, headers={"Origin": origin})) == 403
    assert pairing.code_is_open(env.home, code, NOON)


def test_a_cookie_alone_on_an_api_route_gets_401(app):
    for path in ("/api/v1/hello", "/api/v1/summary", "/api/v1/asks", "/api/v1/changes"):
        assert error_of(call(app, "GET", path, cookie=app.cookie)) == 401
    assert error_of(call(app, "GET", "/api/v1/hello")) == 401


def test_a_browser_token_used_as_a_bearer_gets_401(app):
    browser_token = app.cookie.split("=", 1)[1]
    assert error_of(call(app, "GET", "/api/v1/hello", token=browser_token)) == 401
    assert call(app, "GET", "/api/v1/hello", token=app.app_token)[0] == 200


def test_an_app_token_used_as_a_cookie_on_a_page_gets_nothing(app):
    cookie = f"{pairing.COOKIE}={app.app_token}"
    for path in ("/", "/today", "/status", "/changes"):
        conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{app.port}", "Cookie": cookie})
        r = conn.getresponse()
        text = r.read().decode()
        conn.close()
        assert r.status == 401 and "isn't paired" in text and "Set-Cookie" not in dict(r.getheaders())


def test_a_page_ignores_a_bearer_header(app):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    conn.request("GET", "/", headers={"Host": f"127.0.0.1:{app.port}", "Authorization": f"Bearer {app.app_token}"})
    r = conn.getresponse()
    r.read()
    conn.close()
    assert r.status == 401


def test_only_the_bearer_scheme_is_read_and_basic_is_never_asked_for(app):
    for value in (f"Basic {app.app_token}", app.app_token, f"Token {app.app_token}", "Bearer", "Bearer "):
        status, headers, _ = call(app, "GET", "/api/v1/hello", headers={"Authorization": value})
        assert status == 401 and not any(k.lower() == "www-authenticate" for k in headers)
    assert call(app, "GET", "/api/v1/hello", headers={"Authorization": f"bearer {app.app_token}"})[0] == 200  # the scheme is case-blind


def test_a_host_that_is_not_allowed_gets_421(app):
    assert error_of(call(app, "GET", "/api/v1/hello", token=app.app_token, host="evil.example.com")) == 421
    assert error_of(call(app, "GET", "/api/v1/proof?c=" + "a" * 20 + "&d=00000000", host="evil.example.com:80")) == 421
    assert error_of(call(app, "POST", "/api/v1/pair", {"code": "x" * 30}, host="rebind.example.net")) == 421


def test_a_pairing_at_the_cap_is_refused_and_the_code_survives(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pairing, "_MAX_DEVICES", 1)  # the test home already has one browser
    code = pairing.new_code(env.home, NOON, kind="app")
    status, _, body = call(env, "POST", "/api/v1/pair", {"code": code})
    assert status == 409 and "Forget a device first (`midstory lookout devices`)" in body["error"]
    assert len(pairing.list_devices(env.home)) == 1 and pairing.code_is_open(env.home, code, NOON)


def test_a_browser_pairing_from_a_request_that_is_not_local_is_refused(env, monkeypatch):  # noqa: F811
    code = pairing.new_code(env.home, NOON, kind="browser")
    monkeypatch.setattr(lookout_server._Handler, "_client_ip", lambda self: "192.0.2.7")
    assert error_of(call(env, "POST", "/api/v1/pair", {"code": code, "kind": "browser"})) == 403
    assert pairing.code_is_open(env.home, code, NOON)
    # an app may pair from there; only the browser kind needs this computer
    app_code = pairing.new_code(env.home, NOON, kind="app")
    assert call(env, "POST", "/api/v1/pair", {"code": app_code, "kind": "app"})[0] == 200


def test_a_browser_pairing_from_this_computer_gives_a_cookie_token_and_no_bearer(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON, kind="browser")
    status, _, body = call(env, "POST", "/api/v1/pair", {"code": code, "kind": "browser", "name": "Midstory window", "platform": "mac"})
    assert status == 200
    page = http.client.HTTPConnection("127.0.0.1", env.port, timeout=5)
    page.request("GET", "/status", headers={"Host": f"127.0.0.1:{env.port}", "Cookie": f"{pairing.COOKIE}={body['token']}"})
    assert page.getresponse().status == 200
    page.close()
    assert error_of(call(env, "GET", "/api/v1/hello", token=body["token"])) == 401


def test_hello_says_whether_the_request_is_local(app, monkeypatch):
    assert call(app, "GET", "/api/v1/hello", token=app.app_token)[2]["local"] is True
    monkeypatch.setattr(lookout_server._Handler, "_client_ip", lambda self: "192.0.2.7")
    assert call(app, "GET", "/api/v1/hello", token=app.app_token)[2]["local"] is False


# ------------------------------------------------------------------ proof


def test_the_proof_matches_for_the_real_token_and_not_for_another(app):
    challenge = "c0ffee-" + "a1" * 12
    status, _, body = call(app, "GET", f"/api/v1/proof?c={challenge}&d={pairing.list_devices(app.home)[-1]['id']}")
    assert status == 200 and body["schema"] == "midstory.api.proof/1"
    assert body["proof"] == api.proof_for(app.app_token, challenge)
    assert body["proof"] != api.proof_for(pair_app(app, name="Other phone"), challenge)  # another token gives another answer
    assert body["proof"] != api.proof_for(app.cookie.split("=", 1)[1], challenge)
    assert body["proof"] != api.proof_for(app.app_token, challenge + "x")


def test_the_proof_needs_no_token_and_reveals_no_token(app):
    challenge = "z" * 24
    device_id = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"][0]["id"]
    status, _, body = call(app, "GET", f"/api/v1/proof?c={challenge}&d={device_id}")  # no Authorization, no cookie
    assert status == 200
    full_hash = pairing._hash(app.app_token)
    seen = json.dumps(body)
    assert app.app_token not in seen and full_hash not in seen and full_hash[8:] not in seen


def test_the_proof_refuses_a_bad_challenge_and_a_browser_device(app):
    browser_id = pairing.list_devices(app.home)[0]["id"]
    assert error_of(call(app, "GET", f"/api/v1/proof?c=short&d={browser_id}")) == 400
    assert error_of(call(app, "GET", f"/api/v1/proof?c={'a' * 24}&d={browser_id}")) == 404  # a browser has no app key
    assert error_of(call(app, "GET", f"/api/v1/proof?c={'a' * 24}")) == 404


# ------------------------------------------------------------------ asks


def normalise(body):
    """Random ids and nonces become placeholders so the golden file holds only what the code decides."""
    text = json.dumps(body)
    for a in body.get("asks", []):
        text = text.replace(a["id"], "<id>").replace(a["nonce"], "<nonce>")
    return json.loads(text)


def test_the_asks_json_matches_the_golden_file(app, golden):
    first = raise_ask(app, title="Move the files?", blocks=True)
    note_id = new_id()  # a spoken draft reply waiting on that question (the second ask has none, so its `draft` is absent)
    (app.home / "inbox" / "voice" / note_id).mkdir(parents=True)
    voice.save_note(app.home, {
        "schema": voice.SCHEMA, "id": note_id, "state": "draft_reply", "transcript": "Yes, but not before Friday.",
        "target": {"kind": "question", "id": first.id},
    })
    sha = "a" * 64
    raise_apply(app, sha)
    lookout_server_plan = f"--- a/Daily/a.md\n+++ b/Daily/a.md\n@@ -1 +1,2 @@\n alpha\n+beta\n"
    d = app.home / "runs" / RUN
    d.mkdir(parents=True)
    (d / "plan.json").write_text(json.dumps({"plan_sha256": sha, "refusals": [], "ops": [{"index": 0, "op": "append", "path": "Daily/a.md", "diff": lookout_server_plan}]}))
    asks.add_card(app.home, module="demo", title="FYI: the backup ran", body="Nothing to do.", dedupe_key="card-1", now=NOON)
    status, _, body = call(app, "GET", "/api/v1/asks", token=app.app_token)
    assert status == 200
    assert body["asks"][0]["draft"] == {"note_id": note_id, "text": "Yes, but not before Friday."}
    assert [("draft" in a) for a in body["asks"]] == [True, False, False]
    golden("api/asks.json", json.loads(json.dumps(normalise(body)).replace(note_id, "<note>")))


def test_a_wrong_nonce_is_refused_and_the_ask_stays_open(app):
    a = raise_ask(app)
    result = call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "yes", "nonce": "not-the-nonce"}, token=app.app_token)
    assert error_of(result) == 409
    assert asks.get(app.home, a.id).answer is None and app.calls == []


def test_an_answer_runs_once_and_says_app_iphone(app):
    a = raise_ask(app)
    status, _, body = call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "yes", "nonce": a.nonce}, token=app.app_token)
    assert status == 200 and body == {"schema": "midstory.api.answered/1", "id": a.id}
    assert app.calls == [a.id]
    done = asks.get(app.home, a.id)
    assert done.answer.option == "yes" and done.answer.via == "app-iphone"
    assert error_of(call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "yes", "nonce": a.nonce}, token=app.app_token)) in (404, 409)
    assert app.calls == [a.id]  # a replay did not run it again


def test_a_mac_app_says_app_mac(env):  # noqa: F811
    token = pair_app(env, platform="mac", name="Example Mac")
    a = raise_ask(env)
    assert call(env, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "no", "nonce": a.nonce}, token=token)[0] == 200
    assert asks.get(env.home, a.id).answer.via == "app-mac"


def test_an_apply_asks_yes_is_refused_when_its_plan_cannot_be_shown(app):
    sha = "a" * 64
    a = raise_apply(app, sha)  # no plan.json on disk
    status, _, body = call(app, "GET", "/api/v1/asks", token=app.app_token)
    assert body["asks"][0]["plan"] == {"ok": False, "diffs": []}
    result = call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "yes", "nonce": a.nonce}, token=app.app_token)
    assert error_of(result) == 409
    assert asks.get(app.home, a.id).answer is None and app.calls == []
    # "no" is still allowed: it runs nothing
    assert call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "no", "nonce": a.nonce}, token=app.app_token)[0] == 200


def test_a_card_is_dismissed_and_a_question_is_not(app):
    card = asks.add_card(app.home, module="demo", title="FYI: all quiet", body="Nothing to do.", dedupe_key="c1", now=NOON)
    question = raise_ask(app)
    assert call(app, "POST", f"/api/v1/asks/{card.id}/dismiss", {}, token=app.app_token)[0] == 200
    assert asks.get(app.home, card.id).answer.dismissed
    assert error_of(call(app, "POST", f"/api/v1/asks/{question.id}/dismiss", {}, token=app.app_token)) == 400
    assert asks.get(app.home, question.id).answer is None


def test_a_bad_ask_id_is_a_404(app):
    assert error_of(call(app, "POST", "/api/v1/asks/..%2Fx/answer", {"nonce": "n"}, token=app.app_token)) == 404
    assert error_of(call(app, "POST", "/api/v1/asks/..%2Fx/dismiss", {}, token=app.app_token)) == 404


def test_the_summary_counts_what_waits(app):
    raise_ask(app, blocks=True)
    raise_ask(app)
    status, _, body = call(app, "GET", "/api/v1/summary", token=app.app_token)
    assert status == 200 and body["schema"] == "midstory.api.summary/1"
    assert (body["waiting"], body["blocking"]) == (2, 1) and body["newest_change"] is None and isinstance(body["status"], str)


# ------------------------------------------------------------------ undo and changes


def make_change(e):
    put(e.notes, "Daily/a.md", "alpha\n")
    p = proposal(op("append", "Daily/a.md", "one"))
    return e.writer.apply_approved(p, POLICY, e.writer.check(p, POLICY).plan_sha256)


def test_undo_works_through_the_api(app, golden):
    change = make_change(app)
    status, _, listed = call(app, "GET", "/api/v1/changes", token=app.app_token)
    assert status == 200 and [c["run_id"] for c in listed["changes"]] == [change.run_id]
    assert listed["changes"][0]["can_undo"] is True and listed["changes"][0]["person"] is False
    golden("api/changes.json", json.loads(json.dumps(listed).replace(change.run_id, "<run>")))
    app.writer.storage._clock = lambda: NOON + timedelta(minutes=5)
    status, _, body = call(app, "POST", f"/api/v1/changes/{change.run_id}/undo", {}, token=app.app_token)
    assert status == 200 and body["run_id"] == change.run_id
    assert (app.notes / "Daily/a.md").read_text() == "alpha\n"
    again = call(app, "GET", "/api/v1/changes", token=app.app_token)[2]["changes"]
    assert [c["kind"] for c in again] == ["undo", "apply"] and [c["can_undo"] for c in again] == [False, False]
    assert call(app, "GET", "/api/v1/summary", token=app.app_token)[2]["newest_change"] is not None


def test_a_bad_run_id_is_refused_and_an_unknown_one_changes_nothing(app):
    assert error_of(call(app, "POST", "/api/v1/changes/..%2F..%2Fx/undo", {}, token=app.app_token)) == 400
    assert error_of(call(app, "POST", "/api/v1/changes/not-a-run/undo", {}, token=app.app_token)) == 400
    assert error_of(call(app, "POST", "/api/v1/changes/20260101T000000Z-deadbeef/undo", {}, token=app.app_token)) in (400, 409)


# ------------------------------------------------------------------ no setup route


def test_no_setup_route_exists(app):
    for method, path in (("POST", "/api/v1/setup/schedule"), ("GET", "/api/v1/setup"), ("POST", "/api/v1/setup/anything/else"),
                         ("POST", "/api/v1/sources"), ("POST", "/api/v1/jobs/notes.daily"), ("POST", "/api/v1/privacy")):
        assert error_of(call(app, method, path, {} if method == "POST" else None, token=app.app_token)) == 404
    for page_action in lookout_server.pages_setup.ACTIONS:  # the page routes are not reachable under /api/v1 either
        assert error_of(call(app, "POST", "/api/v1" + page_action, {}, token=app.app_token)) == 404


def test_no_api_route_calls_a_setup_action():
    assert set(api.ROUTES) == {"pair", "proof", "hello", "summary", "asks", "asks/answer", "asks/dismiss", "changes", "changes/undo", "note", "targets", "page-code"}
    module_text = inspect.getsource(api)
    for forbidden in ("pages_setup", "setup_actions", "ACTIONS", "firstrun", "config.write", "schedule_install"):
        assert forbidden not in module_text.replace("No route here reaches a setup action", "").replace("setup action", "")
    assert not any("setup" in name for name in vars(api))
    for route, (handler, method, _needs_token) in api.ROUTES.items():
        assert "setup" not in route and method in ("GET", "POST")
        source = inspect.getsource(handler)
        assert "pages_setup" not in source and "setup_actions" not in source


# ------------------------------------------------------------------ bodies


def raw_request(e, headers, body=b""):
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=5)
    conn.putrequest("POST", "/api/v1/pair", skip_host=True, skip_accept_encoding=True)
    for k, v in {"Host": f"127.0.0.1:{e.port}", **headers}.items():
        conn.putheader(k, v)
    conn.endheaders(body)
    r = conn.getresponse()
    out = (r.status, json.loads(r.read() or b"null"))
    conn.close()
    return out


def test_a_body_over_the_cap_gets_413_before_it_is_read(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON)
    # the headers claim 70 000 bytes and no byte follows: only an answer sent before reading can arrive
    status, body = raw_request(env, {"Content-Type": "application/json", "Content-Length": str(api.MAX_BODY + 1)})
    assert status == 413 and body["error"].endswith(".")
    status, _ = raw_request(env, {"Content-Type": "application/json", "Content-Length": "99999999999"})
    assert status == 400  # eight or more digits is not a length the server reads at all
    assert pairing.code_is_open(env.home, code, NOON)


def test_a_chunked_body_is_refused(env):  # noqa: F811
    code = pairing.new_code(env.home, NOON)
    payload = json.dumps({"code": code}).encode()
    chunked = hex(len(payload))[2:].encode() + b"\r\n" + payload + b"\r\n0\r\n\r\n"
    status, body = raw_request(env, {"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, chunked)
    assert status == 411 and "chunked" in body["error"]
    assert pairing.code_is_open(env.home, code, NOON)


def test_a_missing_length_and_a_broken_body_are_refused(app):
    assert error_of(call(app, "POST", "/api/v1/asks/x/dismiss", raw=b"{not json", token=app.app_token)) in (400, 404)
    a = raise_ask(app)
    assert error_of(call(app, "POST", f"/api/v1/asks/{a.id}/answer", raw=b"{not json", token=app.app_token)) == 400
    assert error_of(call(app, "POST", f"/api/v1/asks/{a.id}/answer", raw=b"[1]", token=app.app_token)) == 400
    assert error_of(call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": 5, "nonce": a.nonce}, token=app.app_token)) == 400
    assert asks.get(app.home, a.id).answer is None


def test_the_wrong_method_gets_405_and_json(app):
    assert error_of(call(app, "POST", "/api/v1/hello", {}, token=app.app_token)) == 405
    assert error_of(call(app, "GET", "/api/v1/pair")) == 405
    assert error_of(call(app, "PUT", "/api/v1/asks", {}, token=app.app_token)) == 405


def test_every_answer_is_json_with_a_schema_and_the_security_headers(app):
    status, headers, body = call(app, "GET", "/api/v1/asks", token=app.app_token)
    assert headers["Content-Type"].startswith("application/json") and body["schema"].startswith("midstory.api.")
    assert headers["Cache-Control"] == "no-store" and headers["X-Content-Type-Options"] == "nosniff"
    assert "Access-Control-Allow-Origin" not in headers  # cross-origin access is never granted


# ------------------------------------------------------------------ logs


def test_neither_a_token_nor_the_authorization_header_is_logged(app, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    token = app.app_token
    call(app, "GET", "/api/v1/hello", token=token)
    call(app, "GET", "/api/v1/hello", token="wrong-token-value-1234567890")
    call(app, "GET", "/api/v1/hello", headers={"Authorization": "Basic c2VjcmV0"})
    code = pairing.new_code(app.home, NOON, kind="app")
    call(app, "POST", "/api/v1/pair", {"code": code})

    def boom(*_a, **_k):
        raise RuntimeError("the disk is on fire")

    monkeypatch.setattr(asks, "list_open", boom)  # an unexpected failure is logged: it must hold no secret either
    assert call(app, "GET", "/api/v1/asks", token=token)[0] == 500
    log_text = caplog.text + "".join(r.getMessage() for r in caplog.records)
    assert "the disk is on fire" in log_text  # the failure was logged
    for secret in (token, "wrong-token-value-1234567890", "c2VjcmV0", code, "Authorization", "Bearer", pairing._hash(token)):
        assert secret not in log_text


# ------------------------------------------------------------------ golden files for the other routes (read by MidstoryKit's tests)

# One proof for an invented token, kept in a fixture that MidstoryKit's ProofTests reads too, so both sides compute the same HMAC.
PROOF_VECTOR = json.loads((Path(__file__).parent / "fixtures" / "proof-vector.json").read_text(encoding="utf-8"))


def mask(body, **secrets):
    """Random values (a token, an id, a hash) become placeholders; `secrets` maps a placeholder to the text it replaces."""
    text = json.dumps(body)
    for placeholder, value in secrets.items():
        assert value and value in text, placeholder
        text = text.replace(value, f"<{placeholder}>")
    return json.loads(text)


def test_the_pair_json_matches_the_golden_file(env, golden):  # noqa: F811
    code = pairing.new_code(env.home, NOON, kind="app")
    status, _, body = call(env, "POST", "/api/v1/pair", {"code": code, "name": "Example phone", "platform": "iphone", "app_version": "1.0"})
    assert status == 200
    golden("api/pair.json", mask(body, token=body["token"], device_id=body["device_id"], kernel=body["kernel"]))


def test_the_proof_json_matches_the_golden_file(app, golden):
    challenge = "c0ffee-" + "a1" * 12
    device_id = [d for d in pairing.list_devices(app.home) if d["kind"] == "app"][0]["id"]
    status, _, body = call(app, "GET", f"/api/v1/proof?c={challenge}&d={device_id}")
    assert status == 200 and body["proof"] == api.proof_for(app.app_token, challenge)
    golden("api/proof.json", mask(body, proof=body["proof"]))


def test_the_proof_for_a_fixed_token_and_challenge_is_stable():
    assert api.proof_for(PROOF_VECTOR["token"], PROOF_VECTOR["challenge"]) == PROOF_VECTOR["proof"]


def test_the_hello_json_matches_the_golden_file(app, golden):
    status, _, body = call(app, "GET", "/api/v1/hello", token=app.app_token)
    assert status == 200
    golden("api/hello.json", mask(body, device_id=body["device_id"], kernel=body["kernel"]))


def test_the_summary_json_matches_the_golden_file(app, golden):
    raise_ask(app, blocks=True)
    raise_ask(app)
    status, _, body = call(app, "GET", "/api/v1/summary", token=app.app_token)
    assert status == 200
    golden("api/summary.json", body)


def test_the_answer_json_matches_the_golden_file(app, golden):
    a = raise_ask(app)
    status, _, body = call(app, "POST", f"/api/v1/asks/{a.id}/answer", {"option": "yes", "nonce": a.nonce}, token=app.app_token)
    assert status == 200
    golden("api/answer.json", mask(body, id=a.id))


def test_the_dismiss_json_matches_the_golden_file(app, golden):
    card = asks.add_card(app.home, module="demo", title="FYI: all quiet", body="Nothing to do.", dedupe_key="c1", now=NOON)
    status, _, body = call(app, "POST", f"/api/v1/asks/{card.id}/dismiss", {}, token=app.app_token)
    assert status == 200
    golden("api/dismiss.json", mask(body, id=card.id))


def test_the_undo_json_matches_the_golden_file(app, golden):
    change = make_change(app)
    app.writer.storage._clock = lambda: NOON + timedelta(minutes=5)
    status, _, body = call(app, "POST", f"/api/v1/changes/{change.run_id}/undo", {}, token=app.app_token)
    assert status == 200
    golden("api/undo.json", mask(body, run=change.run_id))


def test_an_error_json_matches_the_golden_file(app, golden):
    status, _, body = call(app, "GET", "/api/v1/hello")
    assert status == 401
    golden("api/error.json", body)


def test_the_asks_json_says_which_options_the_server_would_apply(app):
    """`applies` is the rule the server refuses by when a plan can't be shown: the action's own option and its `also_on` ones."""
    from midstory.asks import Action, Option

    opts = [Option("yes", "Do it", True), Option("later", "Do it, and keep it on"), Option("no", "Not now")]
    act = Action(on="yes", do="apply_proposal", params={"run_id": RUN, "plan_sha256": "b" * 64, "also_on": ["later"]})
    ask = asks.raise_ask(app.home, module="demo", title="File 1 change?", body="One change.", options=opts, action=act,
                         dedupe_key="apply-2", now=NOON)
    plain = raise_ask(app, title="Move the files?", blocks=False)
    body = call(app, "GET", "/api/v1/asks", token=app.app_token)[2]
    by_id = {a["id"]: a for a in body["asks"]}
    assert by_id[ask.id]["applies"] == ["yes", "later"]
    assert by_id[plain.id]["applies"] == []
    assert by_id[ask.id]["plan"]["ok"] is False  # no plan on disk: those two options are refused...
    for option in ("yes", "later"):
        status = call(app, "POST", f"/api/v1/asks/{ask.id}/answer", {"option": option, "nonce": ask.nonce}, token=app.app_token)[0]
        assert status == 409, option
    status = call(app, "POST", f"/api/v1/asks/{ask.id}/answer", {"option": "no", "nonce": ask.nonce}, token=app.app_token)[0]
    assert status == 200  # ...and "no" isn't
