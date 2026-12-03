"""Notes on one item: detail (added at once, undoable) and its command line. Invented data, temporary folders, no network."""

import json
import re
import threading
import time
from datetime import datetime, timezone

import pytest
from runner_env import NOW, Env

from midstory import itemnotes
from midstory.cli import main, session
from midstory.errors import Refused
from midstory.lock import writer_lock
from midstory.writer import Writer

DAILY = "Daily/2026-12-02.md"
OPEN = "Commitments/Open.md"
DAILY_TEXT = (
    "---\ndate: 2026-12-02\n---\n\n# 2026-12-02\n\n## Brief\n\n- Call Pat Example about the badge design\n"
    "- Send the agenda to Sam Sample\n\n```text\n- not an item\n```\n\n## Notes\n\nPlain words.\n"
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    e = Env(tmp_path)
    (e.notes / DAILY).write_text(DAILY_TEXT)
    e.writer = Writer(e.home, lock_timeout=0.3)
    e.allowed = (OPEN, DAILY)
    return e


def item(env, path, start):
    note = env.writer.storage.read(path)
    return next(i for i in itemnotes.list_items(path, note.text) if i.text.startswith(start))


def test_items_skip_front_matter_code_and_sub_lines(env):
    items = itemnotes.items_today(env.writer, env.allowed)
    texts = [i.text for i in items]
    assert "- Call Pat Example about the badge design" in texts and "- not an item" not in texts
    assert sum(t.startswith("- [ ]") for t in texts) == 4
    assert all(i.id == f"{i.path}@{itemnotes.line_hash(i.text)}" for i in items)


def test_detail_lands_under_the_right_line_and_undo_restores_the_bytes(env):
    before = env.snapshot()
    target = item(env, DAILY, "- Send the agenda")
    run_id = itemnotes.add_detail(env.writer, target.id, " also bring the Q3 numbers ", env.allowed)
    text = (env.notes / DAILY).read_text()
    assert "- Send the agenda to Sam Sample\n  - also bring the Q3 numbers\n\n```text" in text
    assert text.count("also bring") == 1
    change = env.writer.history(3)[0]
    assert change.run_id == run_id and change.kind == "apply" and change.module == "you"
    assert (env.home / "changes" / run_id / "record.json").is_file()
    env.writer.undo(run_id)
    assert env.snapshot() == before


def test_a_second_detail_goes_after_the_first_and_the_id_does_not_change(env):
    target = item(env, DAILY, "- Send the agenda")
    itemnotes.add_detail(env.writer, target.id, "first", env.allowed)
    itemnotes.add_detail(env.writer, target.id, "second", env.allowed)
    assert "Sam Sample\n  - first\n  - second\n" in (env.notes / DAILY).read_text()


def test_detail_on_a_commitments_line_and_crlf_notes(env):
    (env.notes / DAILY).write_bytes(DAILY_TEXT.replace("\n", "\r\n").encode())
    before = env.snapshot()
    target = item(env, DAILY, "- Send the agenda")
    run_id = itemnotes.add_detail(env.writer, target.id, "bring copies", env.allowed)
    assert b"Sam Sample\r\n  - bring copies\r\n" in (env.notes / DAILY).read_bytes()
    env.writer.undo(run_id)
    assert env.snapshot() == before
    line = item(env, OPEN, "- [ ] [[Pat Example]]")
    itemnotes.add_detail(env.writer, line.id, "also the Q4 plan", env.allowed)
    assert "(due 2026-12-04) from [[2026-12-01 Budget review]]\n  - also the Q4 plan\n" in (env.notes / OPEN).read_text()


@pytest.mark.parametrize(
    "text,words",
    [("```js", "code block"), ("![x](https://example.com/a.png)", "remote image"), ("bell\x07here", "control"), ("two\nlines", "control")],
)
def test_the_content_checks_refuse_and_change_nothing(env, text, words):
    before = env.snapshot()
    target = item(env, DAILY, "- Send the agenda")
    with pytest.raises(Refused, match=words):
        itemnotes.add_detail(env.writer, target.id, text, env.allowed)
    assert env.snapshot() == before and env.writer.history(3) == []


def test_empty_and_too_long_are_refused(env):
    target = item(env, DAILY, "- Send the agenda")
    for text, words in (("   ", "nothing to add"), ("x" * 2001, "2000")):
        with pytest.raises(Refused, match=words):
            itemnotes.add_detail(env.writer, target.id, text, env.allowed)
    itemnotes.add_detail(env.writer, target.id, "x" * 2000, env.allowed)


def test_a_stale_id_is_refused_with_nothing_changed(env):
    target = item(env, DAILY, "- Send the agenda")
    (env.notes / DAILY).write_text(DAILY_TEXT.replace("Send the agenda", "Send the new agenda"))
    before = env.snapshot()
    with pytest.raises(Refused, match="no longer in the note"):
        itemnotes.add_detail(env.writer, target.id, "late", env.allowed)
    assert env.snapshot() == before and env.writer.history(3) == []


def test_ids_that_are_wrong_or_outside_today_are_refused(env):
    for bad in ("", "nonsense", "Daily/2026-12-02.md@zzzzzzzz", "People/Pat Example.md@0123abcd", "../x.md@0123abcd"):
        with pytest.raises(Refused):
            itemnotes.add_detail(env.writer, bad, "text", env.allowed)


def test_two_identical_lines_are_not_guessed_between(env):
    (env.notes / DAILY).write_text(DAILY_TEXT + "\n- Send the agenda to Sam Sample\n")
    target = item(env, DAILY, "- Send the agenda")
    before = env.snapshot()
    with pytest.raises(Refused, match="more than once"):
        itemnotes.add_detail(env.writer, target.id, "which?", env.allowed)
    assert env.snapshot() == before


def test_a_note_that_already_holds_code_is_refused_in_plain_words(env):
    (env.notes / DAILY).write_text(DAILY_TEXT + "\n```dataviewjs\ndv.pages()\n```\n")
    target = item(env, DAILY, "- Send the agenda")
    before = env.snapshot()
    with pytest.raises(Refused, match="already holds code"):
        itemnotes.add_detail(env.writer, target.id, "fine text", env.allowed)
    assert env.snapshot() == before


def test_the_writer_lock_is_respected(env):
    target = item(env, DAILY, "- Send the agenda")
    held, release = threading.Event(), threading.Event()

    def hold():
        with writer_lock(env.home):
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    before = env.snapshot()
    try:
        start = time.monotonic()
        with pytest.raises(Refused):
            itemnotes.add_detail(env.writer, target.id, "blocked", env.allowed)
        assert time.monotonic() - start < 5
        assert env.snapshot() == before
    finally:
        release.set()
        t.join()


def test_the_command_line_lists_and_adds(env, capsys):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = env.notes / "Daily" / f"{today}.md"
    path.write_text(DAILY_TEXT)
    assert main(["note", "items"]) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if "Send the agenda" in l)
    assert line.startswith(f"Daily/{today}.md@") and "\t- Send the agenda" in line
    assert main(["note", "detail", line.split("\t")[0], "--", "- bring copies"]) == 0
    assert "Undo it with: midstory undo" in capsys.readouterr().out
    assert "Sam Sample\n  - - bring copies\n" in path.read_text()
    assert session.add_note(env.home, "detail", line.split("\t")[0], "again", now=datetime.now(timezone.utc))


# ------------------------------------------------------------------ brief 4: the indent from the file, a prefix and a via

LISTS = "# Plan\n\n10. Call Pat Example about the badge\n\n- Send the agenda to Sam Sample\n"


def detail_lines(env, path, start, text="a detail", **kw):
    target = item(env, path, start)
    itemnotes.add_detail(env.writer, target.id, text, env.allowed, **kw)
    return (env.notes / path).read_bytes().decode().split("\n")


def test_a_detail_nests_under_a_numbered_item(env):
    (env.notes / DAILY).write_text(LISTS)
    lines = detail_lines(env, DAILY, "10. Call Pat")
    assert lines[2:4] == ["10. Call Pat Example about the badge", "    - a detail"]  # four spaces: under the text of "10. "


def test_a_detail_nests_under_a_one_digit_numbered_item(env):
    (env.notes / DAILY).write_text("1. First thing\n")
    assert detail_lines(env, DAILY, "1. First")[:2] == ["1. First thing", "   - a detail"]


def test_a_tab_indented_file_gets_a_tab(env):
    (env.notes / DAILY).write_text("- Send the agenda\n\t- an older detail\n- Call Pat Example\n")
    lines = detail_lines(env, DAILY, "- Call Pat")
    assert lines[:4] == ["- Send the agenda", "\t- an older detail", "- Call Pat Example", "\t- a detail"]


def test_a_space_indented_file_keeps_its_own_step(env):
    (env.notes / DAILY).write_text("- Send the agenda\n    - an older detail\n- Call Pat Example\n")
    assert detail_lines(env, DAILY, "- Call Pat")[3] == "    - a detail"
    (env.notes / DAILY).write_text("- Send the agenda\n\n- Call Pat Example\n")  # no nested line anywhere: two spaces, as before
    assert detail_lines(env, DAILY, "- Call Pat")[3] == "  - a detail"


def test_a_second_detail_stacks_under_the_first_with_the_same_indent(env):
    (env.notes / DAILY).write_text(LISTS)
    target = item(env, DAILY, "10. Call Pat")
    itemnotes.add_detail(env.writer, target.id, "first", env.allowed)
    itemnotes.add_detail(env.writer, target.id, "second", env.allowed)
    assert (env.notes / DAILY).read_text().startswith("# Plan\n\n10. Call Pat Example about the badge\n    - first\n    - second\n\n")


def test_crlf_and_a_byte_order_mark_are_kept(env):
    raw = b"\xef\xbb\xbf" + LISTS.replace("\n", "\r\n").encode()
    (env.notes / DAILY).write_bytes(raw)
    target = item(env, DAILY, "10. Call Pat")
    run_id = itemnotes.add_detail(env.writer, target.id, "kept", env.allowed)
    now = (env.notes / DAILY).read_bytes()
    assert now.startswith(b"\xef\xbb\xbf# Plan\r\n") and b"badge\r\n    - kept\r\n\r\n" in now
    assert now.count(b"\r\n") == raw.count(b"\r\n") + 1 and now.count(b"\n") == now.count(b"\r\n")
    env.writer.undo(run_id)
    assert (env.notes / DAILY).read_bytes() == raw


def test_the_prefix_is_written_before_the_text(env):
    lines = detail_lines(env, DAILY, "- Send the agenda", "the numbers come Monday", prefix="2026-12-02 09:14 (voice)")
    assert "  - 2026-12-02 09:14 (voice) the numbers come Monday" in lines


def test_a_spoken_checkbox_with_the_prefix_is_not_a_checkbox(env):
    lines = detail_lines(env, DAILY, "- Send the agenda", "[ ] x", prefix="2026-12-02 09:14 (voice)")
    line = next(ln for ln in lines if "(voice)" in ln)
    assert line == "  - 2026-12-02 09:14 (voice) [ ] x"
    assert not re.match(r"^\s*[-*+]\s+\[[ xX]\]", line)
    assert not [i for i in itemnotes.items_today(env.writer, env.allowed) if "(voice)" in i.text]  # not a new top-level item either


def test_a_prefix_is_checked_like_the_text(env):
    target = item(env, DAILY, "- Send the agenda")
    before = env.snapshot()
    for bad in ("", "a\nb", "```js"):
        with pytest.raises(Refused):
            itemnotes.add_detail(env.writer, target.id, "text", env.allowed, prefix=bad)
    assert env.snapshot() == before


def test_with_no_prefix_and_no_via_a_two_space_file_is_as_before(env):
    run_id = itemnotes.add_detail(env.writer, item(env, DAILY, "- Send the agenda").id, "plain", env.allowed)
    assert "- Send the agenda to Sam Sample\n  - plain\n" in (env.notes / DAILY).read_text()
    assert env.writer.history(1)[0].via is None
    assert "via" not in json.loads((env.home / "changes" / run_id / "record.json").read_text())


def test_via_is_recorded_on_the_change_and_checked(env):
    target = item(env, DAILY, "- Send the agenda")
    run_id = itemnotes.add_detail(env.writer, target.id, "from the watch", env.allowed, via="voice-watch")
    assert json.loads((env.home / "changes" / run_id / "record.json").read_text())["via"] == "voice-watch"
    assert env.writer.history(1)[0].via == "voice-watch"
    for bad in ("Voice Watch", "a\nb", "x" * 41, ""):
        with pytest.raises(Refused):
            itemnotes.add_detail(env.writer, target.id, "again", env.allowed, via=bad)


def test_via_is_recorded_for_today_add_and_the_note_commands(env):
    from midstory.cli.session import add_note, add_to_today

    env.writer = Writer(env.home, lock_timeout=0.3)
    assert main(["today", "add", "--home", str(env.home), "--", "a line from the command line"]) == 0
    assert env.writer.history(1)[0].via == "cli" and env.writer.history(1)[0].module == "you"
    run_id = add_to_today(env.home, "about a card from Example Module", via="voice-watch")  # what a card detail and "to today" use
    assert next(c for c in env.writer.history(5) if c.run_id == run_id).via == "voice-watch"
    target = item(env, DAILY, "- Send the agenda")
    add_note(env.home, "detail", target.id, "cli detail", now=NOW)  # the fixture's day: its daily note is Daily/2026-12-02.md
    assert env.writer.history(1)[0].via == "cli"


def test_the_request_file_keeps_source_and_via(env):
    ident = itemnotes.item_id(OPEN, next(i.text for i in itemnotes.items_today(env.writer, (OPEN,))))
    rid = itemnotes.request_reword(env.writer, ident, "shorter please", env.allowed, source="voice", via="voice-watch")
    (req,) = itemnotes.open_requests(env.home)
    assert (req.id, req.source, req.via) == (rid, "voice", "voice-watch")
    with pytest.raises(Refused):
        itemnotes.request_reword(env.writer, ident, "x", env.allowed, source="telepathy")


# ------------------------------------------------------------------ typed text: comment markers, hidden characters, the voice prefix shape

BAD_TYPED = [
    ("Pat says %% the rest", "%%"),
    ("Pat says <!-- the rest", "<!--"),
    ("read this‮gnp.exe", "hidden"),  # a direction override
    ("a​b", "hidden"),  # zero width space
    ("a⁠b", "hidden"),
    ("tag\U000e0041here", "hidden"),  # a tag character
    ("line break", "hidden"),
    ("para break", "hidden"),
    ("2026-12-02 09:14 (voice) said so", "voice note's line"),
    ("(voice) said so", "voice note's line"),
]


@pytest.mark.parametrize("text,words", BAD_TYPED)
def test_typed_text_is_refused_by_every_typed_path(env, text, words):
    from midstory.lookout import pages_notes

    before = env.snapshot()
    target = item(env, DAILY, "- Send the agenda")
    with pytest.raises(Refused, match=words):
        itemnotes.add_detail(env.writer, target.id, text, env.allowed)
    with pytest.raises(Refused, match=words):
        itemnotes.request_reword(env.writer, item(env, OPEN, "- [ ] [[Pat Example]]").id, text, env.allowed)
    with pytest.raises(Refused, match=words):
        session.add_to_today(env.home, text, now=NOW)
    with pytest.raises(Refused, match=words):
        session.add_note(env.home, "detail", target.id, text, now=NOW)
    _ident, kind, flash = pages_notes.post(env.writer, env.home, NOW, {"item": [target.id], "kind": ["detail"], "text": [text]})
    assert kind == "error" and re.search(words, flash)
    assert env.snapshot() == before and env.writer.history(3) == [] and itemnotes.open_requests(env.home) == []


def test_midstorys_own_voice_prefix_is_still_accepted_and_ordinary_text_with_a_percent_is_too(env):
    target = item(env, DAILY, "- Send the agenda")
    itemnotes.add_detail(env.writer, target.id, "about 50% done (voice of reason)", env.allowed, prefix="2026-12-02 09:14 (voice)")
    assert "  - 2026-12-02 09:14 (voice) about 50% done (voice of reason)\n" in (env.notes / DAILY).read_text()
