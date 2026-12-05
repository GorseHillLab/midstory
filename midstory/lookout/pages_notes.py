"""The Lookout's "Add a note" page: one text box for one item, from the Today page's links.

Adding a note is the person's own change and can be undone, like answering an ask, so it works from a paired phone too (the setup
pages stay local-only). Both buttons go through `midstory.itemnotes`, the code the command line uses. Everything from a note is
escaped; the page has no script. Pairing, Host, Origin and form-token checks are the server's, before anything here runs.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from midstory import config as config_mod
from midstory import itemnotes
from midstory.errors import MidstoryError, Refused
from midstory.lookout.render import _token, esc, flash_html, layout

COMMITMENTS = itemnotes.REWORD_PATH


def today_day(home, now: datetime) -> str:
    """Today's date in the home's time zone (the zone in config.toml; UTC if it can't be read)."""
    try:
        now = now.astimezone(ZoneInfo(config_mod.load(home).zone))
    except Exception:  # noqa: BLE001 - a broken config is reported by the page itself
        pass
    return now.date().isoformat()


def allowed_paths(day: str) -> tuple[str, ...]:
    """The notes whose lines can take a note: the Commitments list and today's daily note, as the Today page shows them."""
    return (COMMITMENTS, f"Daily/{day}.md")


def href(ident: str) -> str:
    return "/note?item=" + quote(ident, safe="")


def link_map(writer, path: str) -> tuple[str | None, dict[str, str]]:
    """(the note's text, {raw line: item id}) for the Today page. A line whose text appears more than once in the note (a copy in
    a code block counts, and so does one that differs only by trailing spaces, as the id ignores them) gets no link: its id is
    ambiguous."""
    note = writer.storage.read(path)
    if note is None:
        return None, {}
    items = itemnotes.list_items(path, note.text)
    count: dict[str, int] = {}
    for raw in note.text.split("\n"):
        count[raw.rstrip()] = count.get(raw.rstrip(), 0) + 1  # counted as the id sees a line: trailing spaces don't count
    return note.text, {it.text: it.id for it in items if count.get(it.text.rstrip(), 0) == 1}


def strip_front_matter(text: str) -> str:
    lines = text.split("\n")
    start = itemnotes._skip_front_matter(lines)
    return "\n".join(lines[start:])


def note_page(item: itemnotes.Item, token: str, flash: tuple[str, str] | None) -> str:
    shown = item.text.lstrip("-*+ \t")
    reword = ""
    if item.path == itemnotes.REWORD_PATH:
        reword = '<button type="submit" name="kind" value="reword">Ask to reword</button>'
    body = (
        flash_html(flash)
        + f'<section class="card"><p class="muted">The line</p><p>{esc(shown)}</p></section>'
        + '<form method="post" action="/note">'
        + _token(token)
        + f'<input type="hidden" name="item" value="{esc(item.id)}">'
        + '<label for="note-text" class="muted">Your note</label>'
        + f'<textarea id="note-text" name="text" maxlength="{itemnotes.MAX_TEXT}" required></textarea>'
        + '<button type="submit" name="kind" value="detail" class="recommended">Add as detail</button>'
        + reword
        + "</form>"
        + '<p class="muted">A detail goes under the line at once, and you can undo it from Changes. '
        + ("Asking to reword keeps your wording for the next run, and you see the change before it is made.</p>" if reword else "</p>")
        + '<p><a href="/today">Back to Today</a></p>'
    )
    return layout("Add a note", "/today", body)


def find(writer, home, now: datetime, ident: str) -> itemnotes.Item:
    """The item an id names, in today's notes as they are now; Refused in plain words if it is gone."""
    return itemnotes._find(writer, ident, allowed_paths(today_day(home, now)))[1]


def check(writer, home, now: datetime, form: dict, via: str = "lookout") -> tuple[str, str, str]:
    """Tick or untick one line. Returns (item id after the change, flash kind, flash text); the text is empty on success.
    `via` is where the tap came from: `lookout` in a browser, `app-<platform>` in an app's web view."""
    ident = (form.get("item") or [""])[0]
    state = (form.get("state") or [""])[0]
    if state not in ("done", "open"):
        return ident, "error", "Midstory could not tell whether to tick or untick that line, so nothing was changed."
    try:
        _run, new = itemnotes.set_done(writer, ident, state == "done", allowed_paths(today_day(home, now)), via=via)
        return new, "ok", ""
    except MidstoryError as exc:  # Refused is one
        return ident, "error", str(exc)


def post(writer, home, now: datetime, form: dict, via: str = "lookout") -> tuple[str, str, str]:
    """Run the form. Returns (item id, flash kind, flash text); never raises for a refusal or a lock that timed out.
    `via` as for `check`."""
    ident = (form.get("item") or [""])[0]
    kind = (form.get("kind") or [""])[0]
    text = (form.get("text") or [""])[0]
    allowed = allowed_paths(today_day(home, now))
    try:
        if kind == "detail":
            run_id = itemnotes.add_detail(writer, ident, text, allowed, via=via)
            return ident, "ok", f"Added under that line. You can undo it from Changes (run {run_id})."
        if kind == "reword":
            itemnotes.request_reword(writer, ident, text, allowed, now, via=via)
            return ident, "ok", "Kept. The next Commitments run will propose the new wording, and you will see the change before it is made."
        return ident, "error", "Pick one of the two buttons."
    except Refused as exc:
        return ident, "error", str(exc)
    except MidstoryError as exc:
        return ident, "error", str(exc)
