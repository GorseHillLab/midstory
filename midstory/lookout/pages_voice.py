"""The Lookout's "Voice notes" page: draft replies waiting to be sent, and held notes waiting for a decision.

A draft reply is the transcript of a voice note on a question. It is shown under the question, escaped, with Send; nothing is
answered until the person presses it (and never from the watch, which holds no credential). A held note shows why it was held,
with "Add to today's note" and "Discard". Everything from a note or an ask goes through `esc`; the page has no script. Pairing,
Host, Origin and form-token checks are the server's, before anything here runs.
"""

from __future__ import annotations

from datetime import datetime

from midstory import asks as asks_mod
from midstory import itemnotes
from midstory import voice
from midstory.errors import MidstoryError
from midstory.lookout.render import _token, esc, flash_html, layout


def _form(note_id: str, action: str, token: str, label: str, extra: str = "", recommended: bool = False) -> str:
    cls = ' class="recommended"' if recommended else ""
    return (
        f'<form method="post" action="/voice/{esc(note_id)}/{action}">{_token(token)}{extra}'
        f'<button type="submit"{cls}>{esc(label)}</button></form>'
    )


def page(home, now: datetime, token: str, flash: tuple[str, str] | None) -> str:
    parts = [flash_html(flash)]
    wait = itemnotes.shadow_wait_line(home)
    if wait:
        parts.append(f'<p class="muted">{esc(wait)}</p>')
    shown = 0
    for note in voice.list_notes(home):
        state = note.get("state")
        if state not in ("draft_reply", "held"):
            continue
        shown += 1
        text = esc(note.get("transcript", ""))
        if state == "draft_reply":
            ask = asks_mod.get(home, note["target"]["id"])
            title = esc(ask.title) if ask is not None else "A question"
            buttons = ""
            if ask is not None:  # text only: picking an option happens on Waiting, where the changes are shown
                buttons = (
                    f'<form method="post" action="/voice/{esc(note["id"])}/send">{_token(token)}'
                    f'<input type="hidden" name="nonce" value="{esc(ask.nonce)}">'
                    '<button type="submit" class="recommended">Send as my reply</button></form>'
                )
            parts.append(
                f'<section class="card"><h3>{title}</h3><p class="muted">You spoke a draft reply. Read it, then send it. '
                f"Nothing is answered until you do.</p><blockquote>{text}</blockquote>{buttons}"
                + _form(note["id"], "discard", token, "Discard the draft")
                + "</section>"
            )
        else:
            parts.append(
                '<section class="card"><h3>A voice note is held</h3>'
                f'<p>{esc(note.get("reason", ""))}</p><blockquote>{text}</blockquote>'
                + _form(note["id"], "to-today", token, "Add to today's note", recommended=True)
                + _form(note["id"], "discard", token, "Discard")
                + "</section>"
            )
    if shown == 0:
        parts.append('<p class="muted">No voice notes are waiting for you.</p>')
    return layout("Voice notes", "/voice", "".join(parts))


def post(home, writer, handlers, now: datetime, note_id: str, action: str, form: dict, via: str = "lookout") -> tuple[str, str]:
    """Run one button. Returns (flash kind, flash text); a refusal is a sentence, never an error page."""
    try:
        if action == "to-today":
            voice.to_today(home, writer, note_id, now)
            return "ok", "Added to today's note. You can undo it from Changes."
        if action == "discard":
            voice.discard(home, note_id, now)
            return "ok", "Discarded."
        if action == "send":
            nonce = (form.get("nonce") or [""])[0]  # a posted option is ignored: this page never picks one
            voice.send_reply(home, note_id, nonce=nonce, option=None, via=f"{via}+voice", handlers=handlers, now=now)
            return "ok", "Sent. Your reply was recorded."
        return "error", "Pick one of the buttons."
    except Exception as exc:  # noqa: BLE001 - a refusal is a sentence; anything else is a plain apology
        return "error", str(exc) if isinstance(exc, MidstoryError) else "Midstory could not do that because of an unexpected problem; check the Midstory log and try again."
