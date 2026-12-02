"""Asks and information cards: invented data, temporary homes only."""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from midstory import asks
from midstory.asks import Action, Ask, AskError, AskNotOpen, Option
from midstory.errors import MidstoryError, Refused
from midstory.ids import new_id
from midstory.lock import writer_lock

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
RUN = "20261202T121503Z-3f9a0c1e"
SHA = "4b" * 32
OPTS = [Option("yes", "File them", True), Option("no", "Not these")]


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def apply_action(**over):
    params = {"run_id": RUN, "plan_sha256": SHA}
    params.update(over)
    return Action(on="yes", do="apply_proposal", params=params)


def raise_one(home, **over):
    kw = dict(module="meeting-notes", title="File yesterday's 2 meeting notes?",
              body="Budget review with Pat Example, and the weekly planning call.",
              options=OPTS, action=apply_action(), dedupe_key="apply:" + RUN, now=T0)
    kw.update(over)
    return asks.raise_ask(home, **kw)


def answer(home, a, **over):
    kw = dict(option="yes", nonce=a.nonce, via="lookout", handlers={}, now=T0 + timedelta(hours=1))
    kw.update(over)
    return asks.answer(home, a.id, **kw)


def noop(*_):
    return None


def boom(*_):
    raise AssertionError("handler must not run")


def try_lock(home):
    try:
        with writer_lock(home, timeout=0.2):
            return "free"
    except Refused:
        return "busy"


# ---- round trip, schema, files

def test_round_trip(home):
    a = raise_one(home)
    assert len(a.nonce) == 12 and a.created == "2026-12-02T12:00:00+00:00"
    assert a.expires == "2026-12-09T12:00:00+00:00"
    assert asks.get(home, a.id) == a
    data = json.loads((home / "asks" / "open" / f"{a.id}.json").read_text())
    assert data["schema"] == "midstory.ask/1" and data["answer"] is None
    assert data["action"] == {"on": "yes", "do": "apply_proposal", "run_id": RUN, "plan_sha256": SHA}
    assert Ask.load(data) == a


def test_schema_refused():
    with pytest.raises(AskError):
        Ask.load({"schema": "midstory.ask/2"})
    with pytest.raises(AskError):
        Ask.load({"schema": "midstory.ask/1"})
    with pytest.raises(AskError):
        Ask.load([])


def test_zone_offset_from_config(home):
    notes = home.parent / "notes"
    (home / "config.toml").write_text(
        f'schema = "midstory.config/1"\n[notes]\nroot = "{notes}"\n[time]\nzone = "America/New_York"\n')
    a = raise_one(home)
    assert a.created == "2026-12-02T07:00:00-05:00" and a.expires.endswith("-05:00")


def test_no_temp_files_and_valid_json(home):
    a = raise_one(home)
    c = asks.add_card(home, module="status", title="All quiet", body="Nothing needs you.", now=T0)
    answer(home, a, handlers={"apply_proposal": noop})
    asks.dismiss(home, c.id, now=T0)
    files = [p for p in (home / "asks").rglob("*") if p.is_file()]
    assert len(files) == 2
    for p in files:
        assert not p.name.startswith(".tmp") and json.loads(p.read_text())["schema"] == "midstory.ask/1"
    assert not list((home / "asks" / "open").iterdir())


# ---- text rules

@pytest.mark.parametrize("bad", [
    "Edit Meetings/Budget.md", "see notes\\today", "Open budget.md now", "the config.toml file", "x.json", "run.py",
    "Run 20261202T121503Z-3f9a0c1e failed", "Key q7k2m9x4c8vb3n6t1p5r0w2y8z", "use `code`", "a {b}", "a <b>", "a > b",
    "tab\there", "line\nbreak",
])
def test_text_refused(bad):
    assert asks.text_problem(bad)


@pytest.mark.parametrize("good", [
    "Pat Example asked, didn't she?", "Move 3 notes to Example Corp's folder, OK?", "Budget: $1,200 (approx.)",
    "File yesterday's 2 meeting notes?", "Version 2.0 is out.", "",
])
def test_text_passes(good):
    assert asks.text_problem(good) is None


def test_length_and_text_limits(home):
    with pytest.raises(AskError):
        raise_one(home, title="x" * 80)
    with pytest.raises(AskError):
        raise_one(home, title="")
    with pytest.raises(AskError):
        raise_one(home, body="y " * 300)
    with pytest.raises(AskError):
        raise_one(home, options=[Option("yes", "z" * 41, True), Option("no", "No")])
    with pytest.raises(AskError):
        raise_one(home, title="Open Notes/a.md")
    with pytest.raises(AskError):
        raise_one(home, options=[Option("yes", "Open `x`", True), Option("no", "No")])
    assert asks.list_open(home, now=T0) == []
    raise_one(home, title="x " * 39 + "x", body="y " * 299 + "y")


def test_option_rules(home):
    bad = [
        [Option("yes", "Yes", True)],
        [Option(f"o{i}", "L", i == 0) for i in range(5)],
        [Option("yes", "Yes", False), Option("no", "No", False)],
        [Option("yes", "Yes", True), Option("no", "No", True)],
        [Option("yes", "Yes", True), Option("yes", "Again")],
        [Option("Yes", "Yes", True), Option("no", "No")],
        [Option("a" * 21, "Yes", True), Option("no", "No")],
        [Option("a b", "Yes", True), Option("no", "No")],
    ]
    for opts in bad:
        with pytest.raises(AskError):
            raise_one(home, options=opts, action=None)
    raise_one(home, options=[Option(f"o{i}", "L", i == 3) for i in range(4)], action=None)


def test_action_rules(home):
    cases = [
        Action("yes", "delete_notes", {}),
        Action("maybe", "apply_proposal", {"run_id": RUN, "plan_sha256": SHA}),
        apply_action(run_id="../x"),
        apply_action(plan_sha256="abc"),
        apply_action(plan_sha256="G" * 64),
        Action("yes", "apply_proposal", {}),
        Action("yes", "set_setting", {"on": "x"}),
    ]
    for act in cases:
        with pytest.raises(AskError):
            raise_one(home, action=act)
    raise_one(home, action=Action("no", "set_setting", {"key": "x"}))


def test_dedupe(home):
    a = raise_one(home)
    assert raise_one(home, title="Different title") == a
    assert len(list((home / "asks" / "open").iterdir())) == 1
    later = T0 + timedelta(days=8)  # an expired open ask doesn't block a fresh one
    b = raise_one(home, now=later)
    assert b.id != a.id
    answer(home, b, handlers={"apply_proposal": noop}, now=later)  # a closed ask doesn't either
    assert raise_one(home, now=later).id not in (a.id, b.id)


def test_card_dedupe(home):
    c = asks.add_card(home, module="status", title="Quiet", body="", dedupe_key="s", now=T0)
    assert asks.add_card(home, module="status", title="Quiet", body="", dedupe_key="s", now=T0) == c
    assert asks.add_card(home, module="status", title="Quiet", body="", now=T0) != c


# ---- list_open

def test_list_order_and_bad_files(home, caplog):
    c1 = asks.add_card(home, module="status", title="Card one", body="", now=T0)
    q1 = raise_one(home, dedupe_key="a", now=T0 + timedelta(minutes=1), action=None)
    b1 = raise_one(home, dedupe_key="b", blocks=True, now=T0 + timedelta(minutes=2), action=None)
    q0 = raise_one(home, dedupe_key="c", now=T0 + timedelta(seconds=30), action=None)
    c0 = asks.add_card(home, module="status", title="Card zero", body="", now=T0 - timedelta(hours=1))
    (home / "asks" / "open" / "junk.json").write_text("{not json")
    (home / "asks" / "open" / f"{new_id()}.json").write_text('{"schema": "midstory.ask/9"}')
    got = [a.id for a in asks.list_open(home, now=T0 + timedelta(hours=1))]
    assert got == [b1.id, q0.id, q1.id, c0.id, c1.id]
    assert "Skipped" in caplog.text


def test_list_skips_expired(home):
    a = raise_one(home, action=None, expires_in=timedelta(hours=1))
    assert asks.list_open(home, now=T0 + timedelta(hours=2)) == []
    assert asks.get(home, a.id).answer is None  # closed only by expire()


# ---- answer

def test_answer_runs_handler_once_under_lock(home):
    a = raise_one(home)
    calls = []

    def handler(ask, action):
        calls.append((ask.id, action.do, action.params["run_id"]))
        got = []
        t = threading.Thread(target=lambda: got.append(try_lock(home)))
        t.start()
        t.join()
        assert got == ["busy"]
        with writer_lock(home):  # re-entrant in this thread
            pass

    done = answer(home, a, handlers={"apply_proposal": handler})
    assert calls == [(a.id, "apply_proposal", RUN)]
    assert done.answer.option == "yes" and done.answer.via == "lookout" and done.answer.at.startswith("2026-12-02T13:00")
    assert not (home / "asks" / "open" / f"{a.id}.json").exists()
    assert asks.get(home, a.id) == done
    assert json.loads((home / "asks" / "done" / f"{a.id}.json").read_text())["answer"]["option"] == "yes"


def test_other_option_runs_no_handler(home):
    a = raise_one(home)
    done = answer(home, a, option="no", handlers={"apply_proposal": boom})
    assert done.answer.option == "no"


def test_wrong_nonce_expired_and_second_answer(home):
    a = raise_one(home)
    ok = {"apply_proposal": noop}
    with pytest.raises(AskNotOpen):
        answer(home, a, nonce="000000000000", handlers=ok)
    with pytest.raises(AskNotOpen):
        answer(home, a, nonce="é", handlers=ok)
    with pytest.raises(AskNotOpen):
        answer(home, a, handlers=ok, now=T0 + timedelta(days=7))
    assert asks.get(home, a.id).answer is None
    answer(home, a, handlers=ok)
    with pytest.raises(AskNotOpen):
        answer(home, a, option="no", handlers=ok)
    assert asks.get(home, a.id).answer.option == "yes"


def test_unknown_option_and_empty_answer(home):
    a = raise_one(home)
    with pytest.raises(AskError):
        answer(home, a, option="maybe")
    with pytest.raises(AskError):
        answer(home, a, option=None, text="  ")
    with pytest.raises(AskError):
        answer(home, a, option=None, text="x" * 2001)
    with pytest.raises(AskError):
        answer(home, a, via="")
    assert asks.get(home, a.id).answer is None


def test_missing_handler_keeps_ask_open(home):
    a = raise_one(home)
    with pytest.raises(MidstoryError):
        answer(home, a, handlers={})
    cur = asks.get(home, a.id)
    assert cur.answer is None and cur.last_error and (home / "asks" / "open" / f"{a.id}.json").exists()


def test_failing_handler_then_retry(home):
    a = raise_one(home)

    def fail(*_):
        raise Refused("The writer is switched off in settings.")

    with pytest.raises(Refused):
        answer(home, a, handlers={"apply_proposal": fail})
    cur = asks.get(home, a.id)
    assert cur.answer is None and cur.last_error == "The writer is switched off in settings."

    def crash(*_):
        raise RuntimeError("secret detail")

    with pytest.raises(RuntimeError):
        answer(home, a, handlers={"apply_proposal": crash})
    assert "secret" not in asks.get(home, a.id).last_error

    done = answer(home, a, handlers={"apply_proposal": noop})
    assert done.answer.option == "yes" and done.last_error is None
    assert asks.get(home, a.id).last_error is None


def test_free_text_runs_nothing(home):
    a = raise_one(home)
    done = answer(home, a, option=None, text="Not today, thanks.", handlers={"apply_proposal": boom})
    assert done.answer.option is None and done.answer.text == "Not today, thanks."
    assert asks.get(home, a.id).answer.text == "Not today, thanks."
    b = raise_one(home, dedupe_key="other")
    done = answer(home, b, option="yes", text="Go ahead", handlers={"apply_proposal": noop})
    assert done.answer.text == "Go ahead"


# ---- cards

def test_card_dismissed_not_answered(home):
    c = asks.add_card(home, module="status", title="Pat sent the Q3 numbers", body="They are in the inbox.", now=T0)
    assert c.options == () and c.action is None and c.blocks is False and c.expires == "2027-01-01T12:00:00+00:00"
    with pytest.raises(AskError):
        asks.answer(home, c.id, option=None, text="hi", nonce=c.nonce, via="lookout", handlers={}, now=T0)
    done = asks.dismiss(home, c.id, now=T0)
    d = json.loads((home / "asks" / "done" / f"{c.id}.json").read_text())
    assert d["answer"]["dismissed"] is True and d["answer"]["option"] is None and d["answer"]["text"] is None
    assert d["options"] == [] and d["action"] is None and done.answer.dismissed
    with pytest.raises(AskNotOpen):
        asks.dismiss(home, c.id, now=T0)


def test_ask_not_dismissed(home):
    a = raise_one(home)
    with pytest.raises(AskError):
        asks.dismiss(home, a.id, now=T0)
    assert asks.get(home, a.id).answer is None


# ---- expire

def test_expire_discards_only_apply_proposal(home):
    day = timedelta(days=1)
    a = raise_one(home, expires_in=day)
    other = raise_one(home, dedupe_key="s", action=Action("yes", "set_setting", {"key": "x"}), expires_in=day)
    plain = raise_one(home, dedupe_key="p", action=None, expires_in=day)
    fresh = raise_one(home, dedupe_key="f", expires_in=timedelta(days=5))
    card = asks.add_card(home, module="status", title="Old news", body="", now=T0)
    seen = []

    def discard(ask, action):
        assert action.do == "discard_proposal"
        seen.append((ask.id, action.params["run_id"]))

    closed = asks.expire(home, handlers={"discard_proposal": discard, "apply_proposal": boom}, now=T0 + 2 * day)
    assert sorted(closed) == sorted([a.id, other.id, plain.id])
    assert seen == [(a.id, RUN)]
    done = asks.get(home, a.id)
    assert done.answer.expired and done.answer.option is None
    assert json.loads((home / "asks" / "done" / f"{a.id}.json").read_text())["answer"]["expired"] is True
    assert {x.id for x in asks.list_open(home, now=T0 + 2 * day)} == {fresh.id, card.id}
    # the card and the fresh ask close later; the discard handler runs for the fresh apply_proposal ask
    closed = asks.expire(home, handlers={"discard_proposal": discard}, now=T0 + 31 * day)
    assert sorted(closed) == sorted([fresh.id, card.id])
    assert seen == [(a.id, RUN), (fresh.id, RUN)]


def test_expire_without_handler_still_closes(home):
    a = raise_one(home, expires_in=timedelta(days=1))
    assert asks.expire(home, handlers={}, now=T0 + timedelta(days=2)) == [a.id]


def test_expire_failed_discard_stays_open(home):
    a = raise_one(home, expires_in=timedelta(days=1))

    def fail(*_):
        raise Refused("Could not discard.")

    later = T0 + timedelta(days=2)
    assert asks.expire(home, handlers={"discard_proposal": fail}, now=later) == []
    assert asks.get(home, a.id).last_error == "Could not discard."
    assert asks.expire(home, handlers={"discard_proposal": noop}, now=later) == [a.id]


# ---- outside ids and clocks

@pytest.mark.parametrize("bad", ["../x", "", "a" * 26 + "/", None, "Q" * 26])
def test_outside_ids_refused(home, bad):
    with pytest.raises(AskError):
        asks.get(home, bad)
    with pytest.raises(AskError):
        asks.answer(home, bad, option="yes", nonce="x", via="lookout", handlers={})
    with pytest.raises(AskError):
        asks.dismiss(home, bad)


def test_unknown_but_valid_id(home):
    assert asks.get(home, new_id()) is None
    with pytest.raises(AskNotOpen):
        asks.answer(home, new_id(), option="yes", nonce="x", via="lookout", handlers={})


def test_naive_now_refused(home):
    with pytest.raises(ValueError):
        raise_one(home, now=datetime(2026, 12, 2))
