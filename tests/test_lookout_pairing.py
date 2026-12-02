"""Pairing: unpaired devices see nothing, one-time links pair once, cookies are checked, devices can be listed and forgotten.
Invented data only; the only network is 127.0.0.1 on port 0."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from test_lookout import NOON, RUN, asks, env, origin, raise_apply, raise_ask, req, token, write_plan  # noqa: F401

from midstory.cli import main
from midstory.lookout import pairing

PAGES = ("/", "/today", "/status", "/changes", "/static/lookout.css", "/manifest.webmanifest", "/icon-180.png", "/nope")


def fresh_link(env):
    return f"/pair/{pairing.new_code(env.home, NOON)}"


def pair(env, link, headers=None):
    """Open the link (which only shows the button), then press "Pair this device"."""
    status, _, body = req(env, "GET", link, paired=False, headers=headers)
    assert status == 200 and "Pair this device" in body and f'action="{link}"' in body
    return req(env, "POST", link, paired=False, body="", headers={**origin(env), **(headers or {})})


@pytest.mark.parametrize("path", PAGES)
def test_unpaired_get_is_401_with_plain_words(env, path):
    status, headers, body = req(env, "GET", path, paired=False)
    assert status == 401
    assert "isn't paired" in body and "midstory lookout pair" in body
    assert "Set-Cookie" not in headers


def test_unpaired_post_is_401_and_changes_nothing(env):
    a = raise_ask(env)
    body = {"option": "yes", "nonce": a.nonce, "token": token(env)}
    assert req(env, "POST", f"/asks/{a.id}/answer", body=body, headers=origin(env), paired=False)[0] == 401
    assert req(env, "POST", f"/changes/{RUN}/undo", body={"token": token(env)}, headers=origin(env), paired=False)[0] == 401
    assert asks.get(env.home, a.id).answer is None and env.calls == []


@pytest.mark.parametrize("method", ["PUT", "DELETE", "HEAD", "OPTIONS"])
def test_unpaired_other_methods_are_401(env, method):
    assert req(env, method, "/", paired=False)[0] == 401


def test_the_link_pairs_once_and_sets_a_safe_cookie(env):
    link = fresh_link(env)
    agent = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/605.1"}
    status, headers, _ = pair(env, link, headers=agent)
    assert status == 303 and headers["Location"] == "/"
    cookie = headers["Set-Cookie"]
    for part in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age="):
        assert part in cookie
    name_value = cookie.split(";")[0]
    # the new cookie works on every page
    for path in ("/", "/today", "/status", "/changes", "/static/lookout.css", "/manifest.webmanifest", "/icon-180.png"):
        assert req(env, "GET", path, paired=False, headers={"Cookie": name_value})[0] == 200
    # a second use of the same link is refused and gives no cookie, whether opened or pressed
    status, headers, body = req(env, "GET", link, paired=False)
    assert status == 401 and "Set-Cookie" not in headers and "already used or has expired" in body
    status, headers, body = req(env, "POST", link, paired=False, body="", headers=origin(env))
    assert status == 401 and "Set-Cookie" not in headers
    assert pairing.list_devices(env.home)[-1]["label"] == "Safari on iPhone"


def test_an_expired_link_is_refused(env):
    code = pairing.new_code(env.home, NOON - timedelta(minutes=11))
    status, headers, _ = req(env, "GET", f"/pair/{code}", paired=False)
    assert status == 401 and "Set-Cookie" not in headers
    assert pairing.use_code(env.home, code, "x", NOON) is None


def test_a_link_works_until_ten_minutes_are_up(env):
    code = pairing.new_code(env.home, NOON)
    assert pairing.use_code(env.home, code, "x", NOON + timedelta(minutes=9, seconds=59)) is not None
    code = pairing.new_code(env.home, NOON)
    assert pairing.use_code(env.home, code, "x", NOON + timedelta(minutes=10, seconds=1)) is None


@pytest.mark.parametrize("code", ["", "x", "a" * 24, "../../etc/passwd", "a%20b" * 8, "%00" * 10, "a" * 500])
def test_made_up_codes_are_refused(env, code):
    assert req(env, "GET", f"/pair/{code}", paired=False)[0] == 401


@pytest.mark.parametrize("cookie", ["", "midstory_device=", "midstory_device=forged", "midstory_device=" + "A" * 43, "other=1", "midstory_device"])
def test_forged_cookies_are_refused(env, cookie):
    headers = {"Cookie": cookie} if cookie else {}
    assert req(env, "GET", "/", paired=False, headers=headers)[0] == 401


def test_a_forgotten_device_is_refused_at_once(env):
    cookie = pair(env, fresh_link(env))[1]["Set-Cookie"].split(";")[0]
    assert req(env, "GET", "/", paired=False, headers={"Cookie": cookie})[0] == 200
    pairing.forget(env.home, pairing.list_devices(env.home)[-1]["id"])
    assert req(env, "GET", "/", paired=False, headers={"Cookie": cookie})[0] == 401
    assert req(env, "GET", "/")[0] == 200  # the other device is untouched


def test_the_code_and_token_are_never_stored_in_plain_text(env, caplog):
    code = pairing.new_code(env.home, NOON)
    resp = pair(env, f"/pair/{code}")
    tok = resp[1]["Set-Cookie"].split(";")[0].split("=", 1)[1]
    req(env, "GET", "/", paired=False, headers={"Cookie": f"{pairing.COOKIE}={tok}"})
    seen = 0
    for path in env.home.rglob("*"):
        if path.is_file():
            seen += 1
            data = path.read_text(errors="replace")
            assert code not in data and tok not in data, path
    assert seen
    for name in ("pairing-codes.json", "lookout-devices.json", "lookout-pairing.lock"):
        assert (env.home / "state" / name).stat().st_mode & 0o077 == 0
    assert code not in caplog.text and tok not in caplog.text


def test_device_file_holds_only_hashes_and_a_label(env):
    data = json.loads((env.home / "state" / "lookout-devices.json").read_text())
    assert data["devices"]
    for d in data["devices"]:
        assert set(d) == {"sha256", "label", "name", "kind", "platform", "paired", "last_seen"} and len(d["sha256"]) == 64


def test_last_seen_is_updated_but_not_on_every_request(env):
    before = pairing.list_devices(env.home)[0]["last_seen"]
    req(env, "GET", "/")  # the server's clock is NOON too, so a visit right away changes nothing
    assert pairing.list_devices(env.home)[0]["last_seen"] == before
    assert pairing.check_device(env.home, env.cookie.split("=", 1)[1], NOON + timedelta(hours=2))
    assert pairing.list_devices(env.home)[0]["last_seen"] == "2026-12-02T14:00:00Z"


def test_forget_rejects_bad_and_unknown_ids(env):
    for bad in ("", "zz", "0000abcd"):
        with pytest.raises(pairing.PairingError):
            pairing.forget(env.home, bad)
    assert len(pairing.list_devices(env.home)) == 1


# ----------------------------------------------------------------------------------------------- apply asks


@pytest.mark.parametrize("how", ["missing", "other_hash"])
def test_apply_yes_is_refused_on_the_server_when_the_plan_cannot_be_shown(env, how):
    a = raise_apply(env, "a" * 64)
    if how == "other_hash":
        write_plan(env, "b" * 64, "+sneaky\n")
    body = {"option": "yes", "nonce": a.nonce, "token": token(env)}
    resp = req(env, "POST", f"/asks/{a.id}/answer", body=body, headers=origin(env))
    assert resp[0] == 303
    assert "could not be shown" in req(env, "GET", resp[1]["Location"])[2]
    assert asks.get(env.home, a.id).answer is None  # still waiting; nothing was applied


def test_apply_no_still_works_without_a_plan(env):
    a = raise_apply(env, "a" * 64)
    body = {"option": "no", "nonce": a.nonce, "token": token(env)}
    assert req(env, "POST", f"/asks/{a.id}/answer", body=body, headers=origin(env))[0] == 303
    assert asks.get(env.home, a.id).answer.option == "no"


# ----------------------------------------------------------------------------------------------- the command line


@pytest.fixture
def home_env(tmp_path, monkeypatch):
    from runner_env import Env

    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def test_pair_devices_and_forget_share_the_same_files(home_env, capsys):
    assert main(["lookout", "pair", "--port", "8123"]) == 0
    out = capsys.readouterr().out
    code = out.split("/pair/")[1].split()[0]
    assert "http://127.0.0.1:8123/pair/" in out and len(code) >= 32
    assert code not in (home_env.home / "state" / "pairing-codes.json").read_text()
    token_ = pairing.use_code(home_env.home, code, "Firefox on Linux", datetime.now(timezone.utc))
    assert token_
    assert main(["lookout", "devices"]) == 0
    listing = capsys.readouterr().out
    short = listing.split()[0]
    assert "Firefox on Linux" in listing and token_ not in listing and len(short) == 8
    assert main(["lookout", "forget", short]) == 0
    assert "Firefox on Linux" in capsys.readouterr().out
    assert main(["lookout", "devices"]) == 0
    assert "No device is paired" in capsys.readouterr().out
    assert main(["lookout", "forget", short]) == 1


def test_pair_and_devices_json(home_env, capsys):
    assert main(["lookout", "pair", "--json", "--port", "8123", "--kind", "app"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"link", "expires_at", "code", "base_url", "kind"} and out["link"].startswith("http://127.0.0.1:8123/pair/")
    assert out["expires_at"].endswith("Z")
    code = out["link"].rsplit("/", 1)[1]
    tok = pairing.use_code(home_env.home, code, "Example app", datetime.now(timezone.utc), kind="app", platform="mac")
    assert main(["lookout", "devices", "--json"]) == 0
    raw = capsys.readouterr().out
    (rec,) = json.loads(raw)
    assert (rec["kind"], rec["platform"], rec["name"]) == ("app", "mac", "Example app")
    assert tok not in raw and "sha256" not in raw and len(rec["id"]) == 8
    assert main(["lookout", "pair", "--json", "--allow-host", "laptop.example.com"]) == 0
    assert json.loads(capsys.readouterr().out)["link"].startswith("https://laptop.example.com/pair/")


def test_pair_shows_the_tailscale_address_when_one_is_allowed(home_env, capsys):
    assert main(["lookout", "pair", "--allow-host", "laptop.example.com"]) == 0
    assert "https://laptop.example.com/pair/" in capsys.readouterr().out


def test_opening_the_link_spends_nothing_so_a_preview_cannot_use_it_up(env):
    link = fresh_link(env)
    for _ in range(3):  # a chat app's link preview, then the person opening it
        status, headers, body = req(env, "GET", link, paired=False)
        assert status == 200 and "Set-Cookie" not in headers and "Pair this device" in body
    before = len(pairing.list_devices(env.home))
    assert pair(env, link)[0] == 303 and len(pairing.list_devices(env.home)) == before + 1


def test_pressing_the_button_from_another_site_is_refused(env):
    link = fresh_link(env)
    status, headers, _ = req(env, "POST", link, paired=False, body="", headers={"Origin": "http://elsewhere.example.com"})
    assert status == 403 and "Set-Cookie" not in headers
    assert pair(env, link)[0] == 303  # the code was not spent by the refused attempt


def test_cookie_is_secure_only_when_the_request_came_over_https(env):
    plain = pair(env, fresh_link(env))[1]["Set-Cookie"]
    assert "Secure" not in plain.split("; ")
    over_https = pair(env, fresh_link(env), headers={"X-Forwarded-Proto": "https"})[1]["Set-Cookie"]
    assert "Secure" in over_https.split("; ")


# ------------------------------------------------------------------ device records and the cap


def test_device_records_have_kind_platform_and_a_short_clean_name(tmp_path):
    code = pairing.new_code(tmp_path, NOON)
    pairing.use_code(tmp_path, code, "Pat's\x00 phone\n" + "x" * 80, NOON, platform="iphone")
    code = pairing.new_code(tmp_path, NOON)
    pairing.use_code(tmp_path, code, "Example app", NOON, kind="app", platform="mac")
    first, second = pairing.list_devices(tmp_path)
    assert (first["kind"], first["platform"]) == ("browser", "iphone")
    assert len(first["name"]) <= 40 and "\x00" not in first["name"] and "\n" not in first["name"]
    assert (second["kind"], second["platform"], second["name"]) == ("app", "mac", "Example app")
    with pytest.raises(pairing.PairingError):
        pairing.use_code(tmp_path, pairing.new_code(tmp_path, NOON), "x", NOON, kind="toaster")


def test_old_records_read_as_a_browser_on_other(tmp_path):
    (tmp_path / "state").mkdir()
    old = {"schema": 1, "devices": [{"sha256": "ab" * 32, "label": "Safari on Mac", "paired": "2026-01-01T00:00:00Z", "last_seen": "2026-01-01T00:00:00Z"}]}
    (tmp_path / "state" / "lookout-devices.json").write_text(json.dumps(old))
    (d,) = pairing.list_devices(tmp_path)
    assert (d["kind"], d["platform"], d["name"]) == ("browser", "other", "Safari on Mac")


def test_platform_comes_from_the_user_agent():
    p = pairing.platform_from_agent
    assert p("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)") == "iphone"
    assert p("Mozilla/5.0 (Macintosh; Intel Mac OS X) Safari/605") == "mac"
    assert p("Mozilla/5.0 (X11; Linux x86_64) Firefox/120") == "linux"
    assert p("curl/8") == "other" and p(None) == "other"


def test_pairing_at_the_cap_is_refused_and_the_code_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(pairing, "_MAX_DEVICES", 2)
    for i in range(2):
        pairing.use_code(tmp_path, pairing.new_code(tmp_path, NOON), f"device {i}", NOON)
    ids = [d["id"] for d in pairing.list_devices(tmp_path)]
    code = pairing.new_code(tmp_path, NOON)
    with pytest.raises(pairing.PairingError, match=r"already has 2 devices paired\. Forget a device first \(`midstory lookout devices`\)"):
        pairing.use_code(tmp_path, code, "third", NOON)
    assert [d["id"] for d in pairing.list_devices(tmp_path)] == ids  # nobody was dropped
    pairing.forget(tmp_path, ids[0])
    assert pairing.use_code(tmp_path, code, "third", NOON) is not None  # the same link still works


def test_the_pair_button_says_why_at_the_cap(env, monkeypatch):
    monkeypatch.setattr(pairing, "_MAX_DEVICES", 1)  # the test home already has one device
    status, _, body = pair(env, fresh_link(env))
    assert status == 401 and "already has 1 device paired. Forget a device first" in body
