"""The card-colour roll and its saved file. Invented data only; temporary folders, no network."""

import json
import random
import re

import pytest

from midstory.lookout import colors


def _lum(hex_color):  # written again here, so the floors are not checked with the roll's own helper
    c = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    x, y = _lum(colors.CGA[a]), _lum(colors.CGA[b])
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def test_the_table_is_the_sixteen_cga_colours():
    assert len(colors.CGA) == len(set(colors.CGA)) == 16
    assert colors.CGA[0] == "#000000" and colors.CGA[7] == "#aaaaaa" and colors.CGA[15] == "#ffffff"


def test_2000_seeded_rolls_meet_the_floors_and_the_background_range():
    rng = random.Random(1202)
    for _ in range(2000):
        s = colors.roll(rng)
        assert set(s) == set(colors.FIELDS) and colors.valid_scheme(s)
        assert all(s[f] < 8 for f in ("s", "b", "d", "l", "t", "n", "ib"))
        for field, back, floor in colors.FLOORS:
            assert _ratio(s[field], s[back]) >= floor, (field, s)
        assert _ratio(s["ef"], colors.RED) >= 4.5
        # nothing is the colour of what it sits on: dialogs and lists on the screen; buttons and inputs on a dialog or the screen
        assert s["d"] != s["s"] and s["l"] not in (s["d"], s["s"]) and s["t"] not in (s["d"], s["s"]) and s["ib"] not in (s["s"], s["d"])


def test_a_roll_is_repeatable_from_a_seed():
    assert colors.roll(random.Random(5)) == colors.roll(random.Random(5)) != colors.roll(random.Random(6))


def test_the_attribute_byte_is_background_then_text_in_hex():
    s = colors.roll(random.Random(1))
    s.update(s=4, sf=14)
    assert colors.attribute(s) == "4E"
    s.update(s=0, sf=7)
    assert colors.attribute(s) == "07"
    s.update(s=7, sf=15)
    assert colors.attribute(s) == "7F"


@pytest.mark.parametrize("key", ["from:notes.daily", "from:kernel", "from:a", "page:today", "page:setup", "page:waiting", "page:voice"])
def test_keys_that_are_allowed(key):
    assert colors.valid_key(key)


@pytest.mark.parametrize(
    "key",
    ["", "from:", "page:", "page:nope", "page:../../x", "page:Today", "from:x}body{display:none}", "from:a</style>", "from:.x",
     "from:" + "a" * 61, "page:today\n", "from:a b", "FROM:a", "x:a", None, 5, "from:é", "page:" + "a" * 21],
)
def test_keys_that_are_refused(key):
    assert not colors.valid_key(key)


def test_save_load_and_reset(tmp_path):
    s = colors.roll(random.Random(2))
    colors.set_scheme(tmp_path, "from:notes.daily", s)
    colors.set_scheme(tmp_path, "page:today", s)
    assert colors.load(tmp_path) == {"from:notes.daily": s, "page:today": s}
    colors.reset(tmp_path, "page:today")
    assert list(colors.load(tmp_path)) == ["from:notes.daily"]
    colors.reset(tmp_path)
    assert colors.load(tmp_path) == {}
    assert not list((tmp_path / "state").glob(".tmp-*"))


def test_a_bad_key_or_scheme_is_refused_and_nothing_is_written(tmp_path):
    with pytest.raises(ValueError):
        colors.set_scheme(tmp_path, "from:x}", colors.roll(random.Random(1)))
    with pytest.raises(ValueError):
        colors.set_scheme(tmp_path, "page:today", {"s": 1})
    assert not (tmp_path / "state" / "card-colors.json").exists()


def _write(home, text):
    (home / "state").mkdir(exist_ok=True)
    (home / "state" / "card-colors.json").write_text(text)


def test_a_missing_unreadable_or_garbled_file_gives_standard_colours(tmp_path):
    assert colors.load(tmp_path) == {}
    for text in ("", "not json", "[]", "null", '{"keys": []}', '{"keys": 3}', "\x00\x01"):
        _write(tmp_path, text)
        assert colors.load(tmp_path) == {}
    (tmp_path / "state" / "card-colors.json").write_bytes(b"\xff\xfe\xfd")
    assert colors.load(tmp_path) == {}


def test_a_tampered_entry_is_dropped_and_the_others_stay(tmp_path):
    good = colors.roll(random.Random(3))
    keys = {
        "from:ok": good,
        "from:extra": dict(good, zz=1),
        "from:missing": {k: v for k, v in good.items() if k != "sf"},
        "from:outside": dict(good, sf=16),
        "from:neg": dict(good, sf=-1),
        "from:bool": dict(good, sf=True),
        "from:text": dict(good, sf="3"),
        "from:lightbg": dict(good, s=9),
        "from:x}body{display:none}": good,
        "page:../../x": good,
        "page:nope": good,
        "from:notadict": 5,
    }
    _write(tmp_path, json.dumps({"schema": 1, "keys": keys}))
    assert colors.load(tmp_path) == {"from:ok": good}


def test_an_oversized_file_or_too_many_keys_gives_standard_colours(tmp_path):
    good = colors.roll(random.Random(4))
    _write(tmp_path, json.dumps({"keys": {f"from:m{i}": good for i in range(201)}}))
    assert colors.load(tmp_path) == {}
    _write(tmp_path, json.dumps({"keys": {"from:a": good}, "pad": "x" * 300_000}))
    assert colors.load(tmp_path) == {}
    _write(tmp_path, json.dumps({"keys": {f"from:m{i}": good for i in range(200)}}))
    assert len(colors.load(tmp_path)) == 200


def test_the_200_key_cap_refuses_a_new_key_but_not_a_known_one(tmp_path):
    rng = random.Random(7)
    for i in range(200):
        colors.set_scheme(tmp_path, f"from:m{i}", colors.roll(rng))
    with pytest.raises(colors.ColorsFull):
        colors.set_scheme(tmp_path, "from:one-more", colors.roll(rng))
    again = colors.roll(rng)
    colors.set_scheme(tmp_path, "from:m5", again)  # a key that already has colours can still be rolled
    assert colors.load(tmp_path)["from:m5"] == again and len(colors.load(tmp_path)) == 200
    colors.reset(tmp_path, "from:m5")
    colors.set_scheme(tmp_path, "from:one-more", again)
    assert len(colors.load(tmp_path)) == 200


def test_the_style_sheet_has_one_rule_per_key_and_never_the_raw_key():
    rng = random.Random(8)
    schemes = {"from:notes.daily": colors.roll(rng), "page:today": colors.roll(rng)}
    sheet = colors.css(schemes)
    assert sheet.count("{") == 2
    for key in schemes:
        assert key not in sheet and "notes.daily" not in sheet and f".{colors.class_name(key)}{{" in sheet
    assert colors.class_name("from:a") == colors.class_name("from:a") != colors.class_name("from:b")
    assert len(colors.class_name("from:a")) == len("cc-") + 12
    values = re.findall(r":(#[0-9a-f]{6})[;}]", sheet)
    assert values and set(values) <= set(colors.CGA)
    assert "--e-bg:#aa0000" in sheet
    for var in ("s-bg", "b-bg", "d-bg", "l-bg", "t-bg", "n-bg", "e-fg", "in-bg", "sh", "tsh", "l-del", "l-add"):
        assert f"--{var}:" in sheet


def test_the_style_sheet_skips_anything_not_valid():
    good = colors.roll(random.Random(9))
    sheet = colors.css({"from:x}body{display:none}": good, "page:today": dict(good, s=12)})
    assert "{" not in sheet and "}" not in sheet


def test_the_shadows_stay_visible_on_a_black_screen_or_dialog():
    s = colors.roll(random.Random(10))
    sheet = colors.css({"page:today": dict(s, s=0, d=1)})
    assert "--sh:#555555" in sheet and "--tsh:#000000" in sheet
    sheet = colors.css({"page:today": dict(s, s=1, d=0)})
    assert "--sh:#000000" in sheet and "--tsh:#555555" in sheet
