"""The API's note routes: POST /api/v1/note and GET /api/v1/targets. Invented data only; the only network is 127.0.0.1 on port 0."""

import json

import pytest
from apply_env import NOON, put
from test_lookout import env  # noqa: F401
from test_lookout_api import app, call, error_of  # noqa: F401

from midstory import asks, itemnotes
from midstory.cli import session

OPEN = "Commitments/Open.md"
DAILY = "Daily/2026-12-02.md"
PAT = "- [ ] [[Pat Example]]: send the Q3 numbers (due 2026-12-04)"
SAM = "- Send the agenda to Sam Sample"
OPEN_TEXT = f"# Open\n\n{PAT}\n- [ ] [[Sam Sample]]: review the badge design (due 2026-12-05)\n"
DAILY_TEXT = f"# 2026-12-02\n\n## Brief\n\n{SAM}\n"
OTHER = "People/Pat Example.md"
OTHER_LINE = "- Prefers short notes"


@pytest.fixture
def notes(app):  # noqa: F811
    put(app.notes, OPEN, OPEN_TEXT)
    put(app.notes, DAILY, DAILY_TEXT)
    put(app.notes, OTHER, f"# Pat Example\n\n{OTHER_LINE}\n")
    return app


def ident(path, line):
    return itemnotes.item_id(path, line)


def post_note(e, item, intent, text, **kw):
    return call(e, "POST", "/api/v1/note", {"item": item, "intent": intent, "text": text}, token=e.app_token, **kw)


def snapshot(e):
    return {p.relative_to(e.notes).as_posix(): p.read_bytes() for p in sorted(e.notes.rglob("*")) if p.is_file() and p.name != ".midstory-writer"}


def record_of(e, run_id):
    return json.loads((e.home / "changes" / run_id / "record.json").read_text())


# ------------------------------------------------------------------ /note


def test_a_detail_through_note_is_module_you_with_the_apps_via_and_matches_the_golden_file(notes, golden):
    status, _, body = post_note(notes, ident(OPEN, PAT), "detail", "Pat says the numbers come Monday")
    assert status == 200 and body["schema"] == "midstory.api.note/1"
    assert f"{PAT}\n  - Pat says the numbers come Monday\n" in (notes.notes / OPEN).read_text()
    change = notes.writer.history(1)[0]
    assert change.run_id == body["run_id"] and change.module == "you" and change.via == "app-iphone"
    assert record_of(notes, body["run_id"])["via"] == "app-iphone"
    golden("api/note.json", json.loads(json.dumps(body).replace(body["run_id"], "<run>")))


def test_the_via_comes_from_the_paired_device_and_never_from_the_body(notes):
    status, _, body = call(
        notes, "POST", "/api/v1/note",
        {"item": ident(DAILY, SAM), "intent": "detail", "text": "x", "via": "voice-watch"}, token=notes.app_token,
    )
    assert status == 200 and notes.writer.history(1)[0].via == "app-iphone"


def test_a_line_outside_the_two_notes_is_refused_and_nothing_changes(notes):
    before = snapshot(notes)
    assert error_of(post_note(notes, ident(OTHER, OTHER_LINE), "detail", "x")) == 422
    assert error_of(post_note(notes, ident(OPEN, "- [ ] a line that is not there"), "detail", "x")) == 409  # stale: held as nothing
    assert error_of(post_note(notes, "../x.md@0123abcd", "detail", "x")) == 422
    assert error_of(post_note(notes, "nonsense", "detail", "x")) == 400
    assert error_of(post_note(notes, ident(DAILY, "- Send the agenda to Sam Sample").replace("Daily/2026-12-02", "Daily/2026-12-01"), "detail", "x")) == 422
    assert snapshot(notes) == before and notes.writer.history(3) == []


def test_a_risky_line_is_refused_even_in_a_note_that_already_holds_dataviewjs(notes):
    put(notes.notes, DAILY, DAILY_TEXT + "\n```dataviewjs\ndv.pages()\n```\n")
    before = snapshot(notes)
    for risky in ("```js", "![x](https://example.com/a.png)", "[a](javascript:alert(1))", "<script>alert(1)</script>"):
        assert error_of(post_note(notes, ident(DAILY, SAM), "detail", risky)) == 409
    assert snapshot(notes) == before and notes.writer.history(3) == []


def test_a_reword_through_note_keeps_a_request_with_source_and_via_and_changes_no_note(notes):
    before = snapshot(notes)
    status, _, body = post_note(notes, ident(OPEN, PAT), "reword", "say send the budget to Pat by Friday")
    assert status == 200 and body == {"schema": "midstory.api.note/1", "intent": "reword", "run_id": None, "kept": True}
    assert snapshot(notes) == before and notes.writer.history(3) == []
    (req,) = itemnotes.open_requests(notes.home)
    assert (req.source, req.via, req.line, req.text) == ("typed", "app-iphone", PAT, "say send the budget to Pat by Friday")
    stored = json.loads((notes.home / "requests" / "commitments" / f"{req.id}.json").read_text())
    assert stored["source"] == "typed" and stored["via"] == "app-iphone"


def test_a_reword_of_a_daily_line_is_refused(notes):
    assert error_of(post_note(notes, ident(DAILY, SAM), "reword", "x")) == 409
    assert itemnotes.open_requests(notes.home) == []


def test_note_wants_a_known_intent_and_the_fields(notes):
    assert error_of(post_note(notes, ident(OPEN, PAT), "delete", "x")) == 400
    assert error_of(call(notes, "POST", "/api/v1/note", {"item": ident(OPEN, PAT), "text": "x"}, token=notes.app_token)) == 400
    assert error_of(call(notes, "POST", "/api/v1/note", {"item": ident(OPEN, PAT), "intent": "detail"}, token=notes.app_token)) == 400
    assert error_of(post_note(notes, ident(OPEN, PAT), "detail", "x" * 2001)) == 400
    assert error_of(post_note(notes, ident(OPEN, PAT), "detail", "   ")) == 409
    assert error_of(call(notes, "POST", "/api/v1/note", {"item": ident(OPEN, PAT), "intent": "detail", "text": "x"})) == 401
    assert error_of(call(notes, "GET", "/api/v1/note", token=notes.app_token)) == 405
    assert error_of(post_note(notes, ident(OPEN, PAT), "detail", "x", headers={"Origin": "http://example.com"})) == 403


# ------------------------------------------------------------------ /targets


def test_targets_lists_the_asks_and_the_lines_of_the_two_notes_only(notes, golden):
    card = asks.add_card(notes.home, module="demo", title="FYI: the backup ran", body="Nothing to do.", dedupe_key="c1", now=NOON)
    status, _, body = call(notes, "GET", "/api/v1/targets", token=notes.app_token)
    assert status == 200 and body["schema"] == "midstory.api.targets/1"
    assert body["asks"] == [{"id": card.id, "kind": "card", "title": "FYI: the backup ran"}]
    paths = {line["path"] for line in body["lines"]}
    assert paths == {OPEN, DAILY} and OTHER_LINE not in json.dumps(body)
    assert {"item": ident(OPEN, PAT), "path": OPEN, "text": PAT, "can_reword": True} in body["lines"]
    assert {"item": ident(DAILY, SAM), "path": DAILY, "text": SAM, "can_reword": False} in body["lines"]
    golden("api/targets.json", json.loads(json.dumps(body).replace(card.id, "<id>")))


def test_targets_lists_at_most_fifty_lines_and_each_id_works(notes):
    put(notes.notes, OPEN, "# Open\n\n" + "".join(f"- [ ] [[Pat Example]]: item number {n}\n" for n in range(70)))
    status, _, body = call(notes, "GET", "/api/v1/targets", token=notes.app_token)
    assert status == 200 and len(body["lines"]) == 50
    assert len({line["item"] for line in body["lines"]}) == 50
    first = body["lines"][0]
    assert first["item"] == ident(OPEN, first["text"])
    assert post_note(notes, first["item"], "detail", "an invented detail")[0] == 200


def test_targets_needs_a_paired_app_and_leaves_out_a_missing_note(env):  # noqa: F811
    assert error_of(call(env, "GET", "/api/v1/targets")) == 401
    from test_lookout_api import pair_app

    token = pair_app(env)
    status, _, body = call(env, "GET", "/api/v1/targets", token=token)
    assert status == 200 and body["lines"] == [] and body["asks"] == []


# ------------------------------------------------------------------ via on every person change


def test_a_change_record_carries_via_for_each_kind_and_changes_shows_it(notes):
    cli = session.add_to_today(notes.home, "a line from the command line", now=NOON, via="cli")
    card = session.add_to_today(notes.home, "about a card from Example Module, 2026-12-02", now=NOON, via="voice-watch")
    to_today = session.add_to_today(notes.home, "about [[Commitments/Open]]", now=NOON, via="voice-watch")
    api = post_note(notes, ident(OPEN, PAT), "detail", "typed on the phone")[2]["run_id"]
    for run_id, via in ((cli, "cli"), (card, "voice-watch"), (to_today, "voice-watch"), (api, "app-iphone")):
        assert record_of(notes, run_id)["via"] == via
    status, _, body = call(notes, "GET", "/api/v1/changes", token=notes.app_token)
    shown = {c["run_id"]: c for c in body["changes"]}
    assert status == 200
    assert {r: shown[r]["via"] for r in (cli, card, to_today, api)} == {cli: "cli", card: "voice-watch", to_today: "voice-watch", api: "app-iphone"}
    assert all(shown[r]["person"] and shown[r]["module"] == "you" for r in shown)


def test_a_job_change_has_no_via(notes):
    from apply_env import POLICY, op, proposal

    p = proposal(op("create", "Daily/2026-12-03.md", "alpha\n"))
    notes.writer.apply_approved(p, POLICY, notes.writer.check(p, POLICY).plan_sha256)
    (change,) = [c for c in call(notes, "GET", "/api/v1/changes", token=notes.app_token)[2]["changes"] if c["module"] == "meeting-notes"]
    assert change["via"] is None
