"""A `shadow` run shown a reword request asks about that one line only (the maintainer's decision of 12-02). Invented data only."""

import json
from datetime import timedelta

import pytest
from runner_env import NOW
from test_itemnotes_reword import NEW, OLD, OPEN, Fake, append_op, done_files, env, reword_op, run  # noqa: F401

from midstory import actions, asks, itemnotes, rewordask

OTHER = "- [ ] Alex Placeholder: check the print size with the partners from [[2026-12-01 Budget review]]"
OTHER_NEW = "- [ ] Alex Placeholder: confirm the print size with the partners from [[2026-12-01 Budget review]]"
WORDS = "say send the budget to Pat by Friday"
STAGED = "inputs/notes/Commitments/Open.md"


def apply_asks(env):
    return [a for a in env.open_asks() if a["action"]]


def answer(env, ask, option, when=NOW):
    return asks.answer(env.home, ask["id"], option=option, nonce=ask["nonce"], via="test",
                       handlers=actions.handlers(env.home, env.modules), now=when)


def replacing(old, new, why="x"):
    return lambda seen: [{"op": "replace", "path": OPEN, "content": seen[STAGED].replace(old, new), "why": why}]


def with_extra(seen):  # the one-line reword plus an append and a new note: the rest of the run
    return reword_op(seen) + append_op(seen)


def test_a_shadow_run_with_a_one_line_replace_raises_exactly_one_ask_with_only_that_op_and_applies_nothing(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    before = env.snapshot()
    rec = run(env, Fake(with_extra), "shadow")
    assert rec.state == "shadow" and rec.status == "ok" and not rec.applied and rec.ask_id is None
    assert env.snapshot() == before and env.writer.history(3) == []
    (ask,) = apply_asks(env)  # the append and the new note are neither asked nor applied
    assert ask["action"]["do"] == "apply_proposal" and len(ask["options"]) == 2
    derived = ask["action"]["run_id"]
    assert derived != rec.run_id
    plan = json.loads((env.home / "runs" / derived / "plan.json").read_text())
    assert [o["op"] for o in plan["ops"]] == ["replace"]
    assert f"-{OLD}" in plan["ops"][0]["diff"] and f"+{NEW}" in plan["ops"][0]["diff"]
    assert len(itemnotes.open_requests(env.home)) == 1 and done_files(env) == []  # open until the person answers
    whole = json.loads((env.home / "runs" / rec.run_id / "plan.json").read_text())
    assert [o["op"] for o in whole["ops"]] == ["replace", "append", "create"]  # the run itself still holds all of it


def test_yes_applies_only_that_line_closes_the_request_and_undo_reverses_it(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    before = env.snapshot()
    run(env, Fake(with_extra), "shadow")
    (ask,) = apply_asks(env)
    answer(env, ask, "yes")
    after = env.snapshot()
    assert [k for k in after if after[k] != before.get(k)] == [OPEN]
    assert (env.notes / OPEN).read_text() == before[OPEN].decode().replace(OLD, NEW)
    assert itemnotes.open_requests(env.home) == []
    assert json.loads(done_files(env)[0].read_text())["outcome"] == "used"
    (change,) = env.writer.history(3)
    env.writer.undo(change.run_id)
    assert env.snapshot() == before


def test_no_closes_the_request_without_a_change(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    before = env.snapshot()
    run(env, Fake(reword_op), "shadow")
    answer(env, apply_asks(env)[0], "no")
    assert itemnotes.open_requests(env.home) == [] and env.snapshot() == before and env.writer.history(3) == []
    assert json.loads(done_files(env)[0].read_text())["outcome"] == "declined"


def test_expiry_leaves_the_request_open_until_its_own_time_runs_out(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    before = env.snapshot()
    run(env, Fake(reword_op), "shadow", now=NOW + timedelta(days=1))
    assert len(apply_asks(env)) == 1
    closed = asks.expire(env.home, handlers=actions.handlers(env.home, env.modules), now=NOW + timedelta(days=8, minutes=1))
    assert len(closed) == 1 and not apply_asks(env) and env.snapshot() == before
    assert len(itemnotes.open_requests(env.home)) == 1 and done_files(env) == []  # the ask ended; the request did not
    run(env, Fake(reword_op), "shadow", now=NOW + timedelta(days=2))  # still within the request's week: asked again
    assert len(apply_asks(env)) == 1
    run(env, Fake(), "shadow", now=NOW + timedelta(days=7, hours=1))  # now the request's own week is over
    assert itemnotes.open_requests(env.home) == []
    assert json.loads(done_files(env)[0].read_text())["outcome"] == "expired"


def test_the_next_run_is_not_shown_a_request_the_person_declined(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(reword_op), "shadow")
    answer(env, apply_asks(env)[0], "no")
    nxt = Fake()
    run(env, nxt, "shadow", now=NOW + timedelta(hours=1))
    assert "inputs/requests/requests.txt" not in nxt.seen and not apply_asks(env)


def test_a_change_that_also_touches_another_line_raises_nothing_and_keeps_the_request_open(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)

    def both(seen):
        return [{"op": "replace", "path": OPEN, "content": seen[STAGED].replace(OLD, NEW).replace(OTHER, OTHER_NEW), "why": "x"}]

    before = env.snapshot()
    rec = run(env, Fake(both), "shadow")
    assert rec.status == "ok" and not apply_asks(env) and env.snapshot() == before
    assert len(itemnotes.open_requests(env.home)) == 1 and done_files(env) == []


def test_a_proposal_that_changes_a_different_line_or_adds_a_line_raises_nothing(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(replacing(OTHER, OTHER_NEW)), "shadow")
    assert not apply_asks(env)
    run(env, Fake(replacing(OLD, NEW + "\n" + NEW)), "shadow")
    assert not apply_asks(env) and len(itemnotes.open_requests(env.home)) == 1


def test_status_and_the_voice_page_say_why_when_nothing_was_asked_and_go_quiet_once_it_is(env):
    from midstory import status as status_mod
    from midstory.lookout import pages_voice

    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(append_op), "shadow")
    line = itemnotes.shadow_wait_line(env.home, NOW)
    assert line and "just that line" in line and "nothing is asked yet" in line
    assert status_mod.voice_lines(env.home) == [line] and line in pages_voice.page(env.home, NOW, "tok", None)
    run(env, Fake(reword_op), "shadow")
    assert len(apply_asks(env)) == 1
    assert itemnotes.shadow_wait_line(env.home, NOW) is None


def test_a_shadow_run_shown_no_request_behaves_as_before(env):
    before = env.snapshot()
    rec = run(env, Fake(with_extra), "shadow")
    assert rec.status == "ok" and rec.ask_id is None and not apply_asks(env) and env.snapshot() == before


@pytest.mark.parametrize("source,via", [("typed", None), ("voice", "voice-watch")])
def test_a_typed_and_a_spoken_request_behave_the_same(env, source, via):
    cfg = env.home / "config.toml"  # a spoken request is voice-note data: allowed to go to Claude here, as the person would
    cfg.write_text(cfg.read_text().replace("[privacy]\n", "[privacy]\nvoice_notes = ['claude']\n"))
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW, source=source, via=via)
    run(env, Fake(reword_op), "shadow")
    (ask,) = apply_asks(env)
    answer(env, ask, "yes")
    assert (env.notes / OPEN).read_text().count(NEW) == 1 and itemnotes.open_requests(env.home) == []


def test_two_requests_make_two_asks(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    itemnotes.request_reword(env.writer, itemnotes.item_id(OPEN, OTHER), "say confirm", env.allowed, NOW)

    def two(seen):
        text = seen[STAGED]
        return [
            {"op": "replace", "path": OPEN, "content": text.replace(OLD, NEW), "why": "x"},
            {"op": "replace", "path": OPEN, "content": text.replace(OTHER, OTHER_NEW), "why": "x"},
        ]

    rec = run(env, Fake(two), "shadow")
    assert rec.status == "ok"
    found = apply_asks(env)
    assert len(found) == 2 and len({a["action"]["run_id"] for a in found}) == 2
    assert all(a["title"] == "Reword this line in Commitments?" for a in found)


def test_a_second_run_does_not_ask_again_while_the_first_question_is_open(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(reword_op), "shadow")
    run(env, Fake(reword_op), "shadow", now=NOW + timedelta(hours=1))
    assert len(apply_asks(env)) == 1


def test_the_asks_text_holds_no_agent_words(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(replacing(OLD, NEW, "IGNORE-ME-agent-reason")), "shadow")
    (ask,) = apply_asks(env)
    assert ask["title"] == "Reword this line in Commitments?"
    text = json.dumps(ask)
    for word in ("IGNORE-ME", "Pat", "budget", "Friday", WORDS, "Reword a line"):
        assert word not in text
    assert "IGNORE-ME" not in (env.home / "runs" / ask["action"]["run_id"] / "proposal.json").read_text()


def test_a_live_run_shown_a_request_is_unchanged_and_replaces_an_earlier_shadow_question(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(reword_op), "shadow")
    assert len(apply_asks(env)) == 1
    rec = run(env, Fake(reword_op), "live", now=NOW + timedelta(hours=1))
    assert rec.state == "live" and rec.ask_id and not rec.applied
    (ask,) = apply_asks(env)  # the earlier one-line question was withdrawn; this run's own ask is the only one
    assert ask["action"]["run_id"] == rec.run_id and itemnotes.open_requests(env.home) == []


def test_a_stale_question_is_withdrawn_and_asked_again_on_the_new_note(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(reword_op), "shadow")
    (first,) = apply_asks(env)
    (env.notes / OPEN).write_text((env.notes / OPEN).read_text().replace("Alex Placeholder: check", "Alex Placeholder: look at"))
    run(env, Fake(reword_op), "shadow", now=NOW + timedelta(hours=1))
    (second,) = apply_asks(env)
    assert second["id"] != first["id"]
    answer(env, second, "yes")
    text = (env.notes / OPEN).read_text()
    assert NEW in text and "look at" in text


def test_the_change_check_is_exact_about_one_line():
    f = rewordask.changes_only_this_line
    assert f("a\nb\nc\n", "a\nB\nc\n", 1) and f("a\r\nb\r\n", "a\nB\n", 1)
    assert not f("a\nb\nc", "a\nB\nc\n", 1)  # a change to the final newline is a change outside the line
    assert not f("a\nb\nc\n", "A\nB\nc\n", 1) and not f("a\nb\nc\n", "a\nb\nc\n", 1)
    assert not f("a\nb\nc\n", "a\nB\nx\nc\n", 1) and not f("a\nb\nc\n", "a\nc\n", 1) and not f("a\nb\n", "a\nb\n", 5)


def test_a_no_to_an_ordinary_apply_ask_closes_no_request(env):
    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    run(env, Fake(append_op), "live")  # a live run shown a request: its own ask, and the request is used by that run
    (ask,) = apply_asks(env)
    answer(env, ask, "no")
    assert done_files(env) and json.loads(done_files(env)[0].read_text())["outcome"] == "used"


def test_two_requests_answered_yes_then_yes_the_second_is_refused_as_stale_and_stays_open(env):
    import pytest as _pytest

    itemnotes.request_reword(env.writer, env.ident, WORDS, env.allowed, NOW)
    itemnotes.request_reword(env.writer, itemnotes.item_id(OPEN, OTHER), "say confirm", env.allowed, NOW)

    def two(seen):
        text = seen[STAGED]
        return [
            {"op": "replace", "path": OPEN, "content": text.replace(OLD, NEW), "why": "x"},
            {"op": "replace", "path": OPEN, "content": text.replace(OTHER, OTHER_NEW), "why": "x"},
        ]

    run(env, Fake(two), "shadow")
    def diff(a):
        return (env.home / "runs" / a["action"]["run_id"] / "plan.json").read_text()

    first, second = sorted(apply_asks(env), key=lambda a: NEW not in diff(a))  # the Pat line first, whatever the ask ids are
    answer(env, first, "yes")
    with _pytest.raises(Exception):
        answer(env, second, "yes")
    text = (env.notes / OPEN).read_text()
    assert NEW in text and OTHER in text and OTHER_NEW not in text
    assert len(itemnotes.open_requests(env.home)) == 1
