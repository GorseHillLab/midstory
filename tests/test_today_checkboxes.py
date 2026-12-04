"""Real checkboxes on the Today page: the write (itemnotes.set_done), the drawing (render.markdown) and the /check route.

Invented data, temporary folders, no network beyond 127.0.0.1 on port 0.
"""

import re
from pathlib import Path

import pytest
from lookout_html import assert_no_inline_code
from test_itemnotes import env, item  # noqa: F401 (env is a fixture)
from test_lookout_notes import DAILY, OPEN, PHONE_HOST, REMOTE, XSS, follow, ident, lk, req  # noqa: F401 (lk is a fixture)

from midstory import itemnotes
from midstory.errors import Refused
from midstory.lookout import render
from midstory.lookout import server as server_mod

LIST = "- [ ] Send the agenda to Sam Sample\n- [x] Call Pat Example\n- Plain line\n  - [ ] Nested step\n- [X] Shout\n"
BOARD = f"# 2026-12-02\n\n{LIST}"


def _md(text, links=None):
    return render.markdown(text, links, "tok")


# ------------------------------------------------------------------ rendering


def test_unticked_and_ticked_lines_are_buttons_with_names_and_no_brackets():
    links = {"- [ ] Send it": "Daily/d.md@aaaaaaaa", "- [x] Sent it": "Daily/d.md@bbbbbbbb"}
    out = _md("- [ ] Send it\n- [x] Sent it\n", links)
    assert 'aria-label="Tick: Send it"' in out and 'aria-label="Untick: Sent it"' in out
    assert 'name="state" value="done"' in out and 'name="state" value="open"' in out
    assert 'class="task done"' in out and out.count('class="task"') == 1
    assert "[ ]" not in out and "[x]" not in out
    assert 'action="/check"' in out and 'name="token" value="tok"' in out


def test_a_checklist_line_without_an_id_is_a_read_only_box():
    out = _md("- [ ] Plain\n- [X] Done one\n")
    assert "<button" not in out and "<form" not in out
    assert 'aria-label="Not done"' in out and 'aria-label="Done"' in out and "[ ]" not in out and "[X]" not in out


def test_html_in_a_checklist_line_stays_escaped():
    line = f"- [ ] Do {XSS} now"
    out = _md(line, {line: 'Daily/d.md@aaaaaaaa"><b>'})
    assert "<script>" not in out and "<b>" not in out and "&lt;script&gt;" in out


def test_a_nested_checklist_line_and_a_plain_line():
    out = _md(LIST)
    assert out.count('class="box"') == 4  # three top-level checklist lines and the nested one, all read-only without ids
    assert "<li>Plain line</li>" in out


def test_the_checkbox_is_drawn_in_css():
    css = (Path(server_mod.__file__).parent / "static" / "lookout.css").read_text()
    assert "line-through" in css and "li.done .box" in css and "min-height:44px" in css


def test_the_today_page_shows_checkboxes_for_both_notes(lk):
    (lk.notes / DAILY).write_text(BOARD)
    page = req(lk, "GET", "/today")[2]
    assert 'aria-label="Tick: Send the agenda to Sam Sample"' in page
    assert 'aria-label="Untick: Call Pat Example"' in page
    assert "[ ]" not in page and "[x]" not in page
    assert page.count('action="/check"') >= 3 and "Add a note" in page
    assert_no_inline_code(page)


def test_add_a_note_flows_inside_the_checklist_line_text():
    # As its own flex column the link was squeezed to a sliver at phone width and its words ran off the card.
    links = {"- [ ] Send it": "Daily/d.md@aaaaaaaa", "- Plain": "Daily/d.md@bbbbbbbb"}
    out = _md("- [ ] Send it\n- Plain\n", links)
    assert re.search(r'<span class="task-text">Send it <a class="add-note" href="/note\?item=[^"]+">Add a note</a></span></li>', out)
    assert re.search(r'<li>Plain <a class="add-note" href="/note\?item=[^"]+">Add a note</a></li>', out)
    css = (Path(server_mod.__file__).parent / "static" / "lookout.css").read_text()
    assert ".note-body li.task .add-note { display:inline-block; }" in css  # a done line's strike-through skips the link


def test_the_today_page_hides_the_daily_note_front_matter(lk):
    (lk.notes / DAILY).write_text(f"---\ndate: 2026-12-02\ntags: [daily]\n---\n{BOARD}")
    page = req(lk, "GET", "/today")[2]
    assert "tags: [daily]" not in page and "date: 2026-12-02" not in page
    assert 'aria-label="Tick: Send the agenda to Sam Sample"' in page


# ------------------------------------------------------------------ the write


def _set(env, ident_, done, via=None):
    return itemnotes.set_done(env.writer, ident_, done, env.allowed, via=via)


def test_tick_then_untick_changes_only_the_bracket(env):
    (env.notes / DAILY).write_text(BOARD)
    start = (env.notes / DAILY).read_bytes()
    target = item(env, DAILY, "- [ ] Send")
    run_id, new_id = _set(env, target.id, True, via="lookout")
    assert (env.notes / DAILY).read_bytes() == start.replace(b"- [ ] Send", b"- [x] Send")
    change = env.writer.history(3)[0]
    assert change.run_id == run_id and change.module == "you" and "icked one line" in change.summary
    _, back_id = _set(env, new_id, False)
    assert (env.notes / DAILY).read_bytes() == start and back_id == target.id


def test_undo_from_changes_restores_the_line(env):
    (env.notes / DAILY).write_text(BOARD)
    before = env.snapshot()
    run_id, _ = _set(env, item(env, DAILY, "- [x] Call").id, False)
    assert "- [ ] Call Pat Example" in (env.notes / DAILY).read_text()
    env.writer.undo(run_id)
    assert env.snapshot() == before


def test_uppercase_x_and_crlf_are_kept(env):
    crlf = BOARD.replace("\n", "\r\n").encode()
    (env.notes / DAILY).write_bytes(crlf)
    run_id, _ = _set(env, item(env, DAILY, "- [X] Shout").id, False)
    assert (env.notes / DAILY).read_bytes() == crlf.replace(b"[X] Shout", b"[ ] Shout")
    env.writer.undo(run_id)
    assert (env.notes / DAILY).read_bytes() == crlf


def test_the_same_state_twice_writes_nothing(env):
    (env.notes / DAILY).write_text(BOARD)
    before = env.snapshot()
    target = item(env, DAILY, "- [x] Call")
    assert _set(env, target.id, True) == (None, target.id)
    assert env.snapshot() == before and not env.writer.history(3)


def test_refusals_change_nothing(env):
    (env.notes / DAILY).write_text(BOARD)
    with pytest.raises(Refused, match="not a checklist"):
        _set(env, item(env, DAILY, "- Plain").id, True)
    with pytest.raises(Refused):  # a path outside the allowed ones
        itemnotes.set_done(env.writer, item(env, DAILY, "- [ ] Send").id, True, (OPEN,))
    stale = item(env, DAILY, "- [ ] Send").id
    changed = BOARD.replace("Send the agenda", "Send the notes")
    (env.notes / DAILY).write_text(changed)
    with pytest.raises(Refused) as exc:
        _set(env, stale, True)
    assert str(exc.value) == itemnotes.STALE
    assert (env.notes / DAILY).read_text() == changed and not env.writer.history(3)


def test_a_note_mixing_line_endings_is_refused_and_untouched(env):
    mixed = b"- [ ] One\r\n- [ ] Two\n"
    (env.notes / DAILY).write_bytes(mixed)
    with pytest.raises(Refused, match="line endings"):
        _set(env, item(env, DAILY, "- [ ] Two").id, True)
    with pytest.raises(Refused, match="line endings"):
        itemnotes.add_detail(env.writer, item(env, DAILY, "- [ ] Two").id, "a detail", env.allowed)
    assert (env.notes / DAILY).read_bytes() == mixed and not env.writer.history(3)


def test_a_copy_in_a_code_block_gets_no_link_and_no_checkbox(lk):
    (lk.notes / DAILY).write_text("- [ ] Send it\n\n```\n- [ ] Send it\n```\n")
    page = req(lk, "GET", "/today")[2]
    assert page.count("Send it") == 2 and "/note?item=Daily" not in page and 'value="Daily/' not in page


def test_two_lines_that_differ_only_by_trailing_spaces_get_no_checkbox(lk):
    (lk.notes / DAILY).write_text("- [ ] Call Pat Example\n- [ ] Call Pat Example  \n- [ ] Other\n")
    page = req(lk, "GET", "/today")[2]
    assert page.count("Call Pat Example") == 2 and page.count('value="Daily/') == 1  # only "Other" can be ticked


def test_a_fenced_line_is_never_linked_even_when_the_map_has_it():
    out = _md("```\n- [ ] Send it\n```\n- [ ] Other\n", {"- [ ] Send it": "Daily/d.md@aaaaaaaa", "- [ ] Other": "Daily/d.md@bbbbbbbb"})
    assert "aaaaaaaa" not in out and "bbbbbbbb" in out


# ------------------------------------------------------------------ the route


def _form(lk, text="- [ ] Send the agenda to Sam Sample"):
    (lk.notes / DAILY).write_text(BOARD)
    return {"item": ident(lk, DAILY, text), "state": "done"}


def test_ticking_redirects_back_to_the_line_with_no_flash_and_can_be_undone(lk):
    body = _form(lk)
    resp = req(lk, "POST", "/check", body=body)
    assert resp[0] == 303 and resp[1]["Location"].startswith("/today#t-") and "?m=" not in resp[1]["Location"]
    assert "- [x] Send the agenda to Sam Sample" in (lk.notes / DAILY).read_text()
    page = req(lk, "GET", "/today")[2]
    assert f'id="{resp[1]["Location"].split("#")[1]}"' in page  # the anchor exists on the page
    assert 'aria-label="Untick: Send the agenda to Sam Sample"' in page
    changes = req(lk, "GET", "/changes")[2]
    run = re.search(r"/changes/([^/\"]+)/undo", changes).group(1)
    assert req(lk, "POST", f"/changes/{run}/undo")[0] == 303
    assert "- [ ] Send the agenda to Sam Sample" in (lk.notes / DAILY).read_text()


def test_unticking_works_and_a_bad_state_or_stale_line_shows_the_error_flash(lk):
    body = _form(lk, "- [x] Call Pat Example")
    assert req(lk, "POST", "/check", body={**body, "state": "open"})[0] == 303
    assert "- [ ] Call Pat Example" in (lk.notes / DAILY).read_text()
    resp = req(lk, "POST", "/check", body={**body, "state": "maybe"})
    assert "nothing was changed" in follow(lk, resp)
    (lk.notes / DAILY).write_text(BOARD.replace("Call Pat", "Call Sam"))
    assert "no longer in the note" in follow(lk, req(lk, "POST", "/check", body=body))


def test_the_route_checks_the_token_origin_host_and_pairing(lk):
    body = _form(lk)
    before = (lk.notes / DAILY).read_text()
    assert req(lk, "POST", "/check", body=body, token=False)[0] == 403
    assert req(lk, "POST", "/check", body={**body, "token": "wrong"}, token=False)[0] == 403
    assert req(lk, "POST", "/check", body=body, origin="http://evil.example.net")[0] == 403
    assert req(lk, "POST", "/check", body=body, origin=False)[0] == 403
    assert req(lk, "POST", "/check", body=body, host="evil.example.net")[0] == 421
    assert req(lk, "POST", "/check", body=body, paired=False)[0] == 401
    assert (lk.notes / DAILY).read_text() == before


def test_a_paired_phone_may_tick(lk, monkeypatch):
    monkeypatch.setattr(server_mod._Handler, "_client_ip", lambda self: REMOTE)
    body = _form(lk)
    resp = req(lk, "POST", "/check", body=body, host=PHONE_HOST)
    assert resp[0] == 303 and resp[1]["Location"].startswith("/today#")
    assert "- [x] Send the agenda" in (lk.notes / DAILY).read_text()
    assert req(lk, "POST", "/check", body=body, host=PHONE_HOST, paired=False)[0] == 401
