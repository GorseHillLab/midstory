"""Pairing for native apps: clean device names, code kinds, short-lived and revocable codes, and the `pair --json` flags.
Invented data only; no network."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from test_lookout import NOON, env  # noqa: F401

from midstory.cli import main
from midstory.lookout import pairing


@pytest.mark.parametrize("raw, clean", [
    ("Pat's phone", "Pats phone"),
    ("<b>Pat</b> & co", "bPatb co"),
    ("a\x00b\tc\nd", "ab c d"),
    ("Midstory window-2", "Midstory window-2"),
    ("  spaced   out  ", "spaced out"),
    ("x" * 80, "x" * 40),
    (None, ""),
])
def test_a_device_name_keeps_only_letters_digits_spaces_and_dashes(raw, clean):
    assert pairing.clean_name(raw) == clean


def test_the_cap_sentence_tells_the_person_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(pairing, "_MAX_DEVICES", 1)
    pairing.use_code(tmp_path, pairing.new_code(tmp_path, NOON), "one", NOON)
    with pytest.raises(pairing.PairingError) as caught:
        pairing.use_code(tmp_path, pairing.new_code(tmp_path, NOON), "two", NOON)
    assert str(caught.value).endswith("Forget a device first (`midstory lookout devices`).")


def test_a_short_lived_code_expires_on_time_and_the_ttl_is_capped(tmp_path):
    code = pairing.new_code(tmp_path, NOON, timedelta(seconds=120))
    assert pairing.code_is_open(tmp_path, code, NOON + timedelta(seconds=119))
    assert not pairing.code_is_open(tmp_path, code, NOON + timedelta(seconds=121))
    for bad in (timedelta(seconds=601), timedelta(0), timedelta(seconds=-5)):
        with pytest.raises(pairing.PairingError):
            pairing.new_code(tmp_path, NOON, bad)
    longest = pairing.new_code(tmp_path, NOON, timedelta(seconds=600))
    assert pairing.code_is_open(tmp_path, longest, NOON + timedelta(seconds=599))


def test_a_code_made_for_one_kind_pairs_no_other_and_is_not_spent_by_the_wrong_one(tmp_path):
    code = pairing.new_code(tmp_path, NOON, kind="app")
    assert pairing.use_code(tmp_path, code, "web view", NOON, kind="browser") is None
    assert pairing.code_is_open(tmp_path, code, NOON)
    assert pairing.use_code(tmp_path, code, "Example app", NOON, kind="app") is not None
    either = pairing.new_code(tmp_path, NOON)  # made without a kind: either will do
    assert pairing.use_code(tmp_path, either, "Example app", NOON, kind="app") is not None


def test_revoking_a_code_stops_it_and_a_second_revoke_finds_nothing(tmp_path):
    code = pairing.new_code(tmp_path, NOON)
    other = pairing.new_code(tmp_path, NOON)
    assert pairing.revoke_code(tmp_path, f"https://example.com/pair/{code}")  # a full link works too
    assert not pairing.revoke_code(tmp_path, code)
    assert pairing.use_code(tmp_path, code, "late", NOON) is None
    assert pairing.code_is_open(tmp_path, other, NOON)


def test_pair_json_takes_kind_and_ttl_and_revoke(env, capsys):  # noqa: F811
    home = ["--home", str(env.home)]
    assert main(["lookout", "pair", "--json", "--kind", "app", "--ttl", "120", *home]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["kind"] == "app" and out["link"] == f"{out['base_url']}/pair/{out['code']}"
    expires = datetime.strptime(out["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    assert 100 <= (expires - now).total_seconds() <= 121
    assert pairing.code_is_open(env.home, out["code"], now)
    assert not pairing.code_is_open(env.home, out["code"], now + timedelta(seconds=125))
    assert main(["lookout", "pair", "--json", "--revoke", out["code"], *home]) == 0
    assert json.loads(capsys.readouterr().out) == {"revoked": True}
    assert not pairing.code_is_open(env.home, out["code"], now)
    assert main(["lookout", "pair", "--json", *home]) == 0  # the defaults: a browser code that lives 10 minutes
    plain = json.loads(capsys.readouterr().out)
    assert plain["kind"] == "browser"
    assert pairing.code_is_open(env.home, plain["code"], now + timedelta(minutes=9))


def test_pair_json_refuses_a_ttl_over_ten_minutes(env, capsys):  # noqa: F811
    assert main(["lookout", "pair", "--json", "--ttl", "601", "--home", str(env.home)]) != 0
    assert "600" in capsys.readouterr().err


def test_no_code_starts_with_a_dash_so_revoke_can_take_it(monkeypatch):
    from midstory.lookout import pairing as pairing_mod

    made = iter(["-starts-with-a-dash-xxxxxxxxxxxxxxx", "fine-code-for-pat-example-xxxxxxxxx"])
    monkeypatch.setattr(pairing_mod.secrets, "token_urlsafe", lambda n: next(made))
    assert pairing_mod._fresh_code() == "fine-code-for-pat-example-xxxxxxxxx"
