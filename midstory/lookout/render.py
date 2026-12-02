"""HTML for the Lookout's pages. Every piece of text that came from a note, an ask, a card, a run or a feed goes through `esc`;
no raw HTML from any of them is ever put on a page. No inline scripts or styles."""

from __future__ import annotations

import contextvars
import html
import re
import struct
import zlib
from collections.abc import Iterable
from urllib.parse import quote

TABS = (
    ("/", "Waiting"), ("/today", "Today"), ("/status", "Status"), ("/changes", "Changes"),
    ("/jobs", "Jobs"), ("/sources", "Sources"), ("/privacy", "Privacy"), ("/setup", "Setup"),
)


VOICE_TAB = ("/voice", "Voice notes")
_voice_tab = contextvars.ContextVar("midstory_voice_tab", default=False)


def show_voice_tab(on: bool) -> None:
    """Set for the request being served (each request has its own thread): the navigation links to the Voice notes page while
    voice notes are on."""
    _voice_tab.set(bool(on))


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def layout(title: str, here: str, body: str) -> str:
    here_attr = ' class="here" aria-current="page"'
    shown = TABS[:2] + (VOICE_TAB,) + TABS[2:] if _voice_tab.get() else TABS
    tabs = "".join(f'<a href="{href}"{here_attr if href == here else ""}>{label}</a>' for href, label in shown)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f"<title>{esc(title)} - Midstory</title>"
        '<link rel="stylesheet" href="/static/lookout.css">'
        '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
        '<link rel="apple-touch-icon" href="/icon-180.png">'
        '<meta name="theme-color" content="#2f5fd0">'
        '<meta name="apple-mobile-web-app-capable" content="yes">'
        f'</head><body><main><h1>{esc(title)}</h1>{body}</main><nav class="tabs">{tabs}</nav></body></html>'
    )


def error_page(code: int, sentence: str) -> str:
    return layout(f"{code}", "", f'<div class="notice error">{esc(sentence)}</div><p><a href="/">Back to Waiting</a></p>')


def unpaired_page(sentence: str) -> str:
    """Shown to any device that has not been paired. Standalone: no tabs, no style sheet, nothing the device could use."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Not paired - Midstory</title></head><body><main>"
        f"<h1>This device isn't paired</h1><p>{esc(sentence)}</p>"
        "<p>On the computer that runs Midstory, run <code>midstory lookout pair</code>. It prints a link that works once, "
        "for 10 minutes. Open that link on this device.</p></main></body></html>"
    )


def pair_page(code: str) -> str:
    """The page a pairing link opens: one button that pairs this device. Opening the link spends nothing; pressing the button
    does, so a chat app that previews the link can't use it up."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Pair this device - Midstory</title></head><body><main>"
        "<h1>Pair this device with your Lookout?</h1>"
        "<p>After this, this device can see what is waiting for you and answer it. Only pair a device you use.</p>"
        f'<form method="post" action="/pair/{esc(code)}"><button type="submit">Pair this device</button></form>'
        "</main></body></html>"
    )


def flash_html(flash: tuple[str, str] | None) -> str:
    if not flash:
        return ""
    kind, text = flash
    if kind == "text":  # a block of plain lines (the demo's output), escaped and kept as written
        return f'<pre role="status">{esc(text)}</pre>'
    return f'<div class="notice{" error" if kind == "error" else ""}" role="status">{esc(text)}</div>'


def _token(token: str) -> str:
    return f'<input type="hidden" name="token" value="{esc(token)}">'


rec_attr = ' class="recommended"'


def plan_html(plan: tuple[str, list[tuple[str, str]]]) -> str:
    """The diffs an apply ask will make, from its run's plan, collapsed by default (a long list is hard on a phone)."""
    state, diffs = plan
    if state == "cut":
        body = "".join(f'<p class="muted">{esc(path)}</p>{diff_html(diff)}' for path, diff in diffs)
        return (
            '<div class="notice error">Part of this change is too long to show here, so it cannot be approved here. '
            "Review it with the midstory command line, which prints the whole change.</div>"
            f'<details class="plan"><summary>See the changes ({len(diffs)})</summary>{body}</details>'
        )
    if state != "ok":
        return '<div class="notice error">The planned changes for this question could not be shown, so it cannot be approved here.</div>'
    if not diffs:
        return '<p class="muted">No file changes are planned.</p>'
    body = "".join(f'<p class="muted">{esc(path)}</p>{diff_html(diff)}' for path, diff in diffs)
    return f'<details class="plan"><summary>See the changes ({len(diffs)})</summary>{body}</details>'


def asks_page(asks: Iterable, token: str, flash: tuple[str, str] | None, plans: dict | None = None) -> str:
    parts = [flash_html(flash)]
    count = 0
    for a in asks:
        count += 1
        cls = "card blocker" if a.blocks else "card"
        out = [f'<section class="{cls}"><h3>{esc(a.title)}</h3>']
        if a.blocks:
            out.append('<p class="muted">A job is waiting on this.</p>')
        out.append("".join(f"<p>{esc(line)}</p>" for line in a.body.split("\n") if line.strip()))
        if a.last_error:
            out.append(f'<div class="notice error">{esc(a.last_error)}</div>')
        plan = (plans or {}).get(a.id)
        blocked = plan is not None and plan[0] != "ok"
        if plan is not None:
            out.append(plan_html(plan))
        if a.is_card:
            out.append(
                f'<form method="post" action="/asks/{esc(a.id)}/dismiss">{_token(token)}<button type="submit">Dismiss</button></form>'
            )
        else:
            buttons = "".join(
                f'<button type="submit" name="option" value="{esc(o.id)}"{rec_attr if o.recommended else ""}>'
                f'{esc(o.label)}{" (suggested)" if o.recommended else ""}</button>'
                if not (blocked and a.action is not None and o.id == a.action.on)
                else f'<button type="button" disabled>{esc(o.label)}</button>'
                for o in a.options
            )
            out.append(
                f'<form method="post" action="/asks/{esc(a.id)}/answer">{_token(token)}'
                f'<input type="hidden" name="nonce" value="{esc(a.nonce)}">{buttons}'
                f'<label class="muted" for="t-{esc(a.id)}">Or write a reply</label>'
                f'<textarea id="t-{esc(a.id)}" name="text" maxlength="2000"></textarea>'
                '<button type="submit" name="send" value="text">Send reply</button></form>'
            )
        out.append("</section>")
        parts.append("".join(out))
    if count == 0:
        parts.append('<p class="muted">Nothing is waiting on you.</p>')
    return layout("Waiting on you", "/", "".join(parts))


# ------------------------------------------------------------------------------------------------ markdown

_INLINE = re.compile(
    r"\[\[(?P<wiki>[^\[\]\n]{1,200})\]\]"
    r"|\[(?P<label>[^\[\]\n]{1,200})\]\((?P<url>https:[^()\s<>\"']{1,500})\)"
    r"|\*\*(?P<bold>[^*\n]{1,300})\*\*"
    r"|\*(?P<ital>[^*\n]{1,300})\*"
)


def inline_md(text: str) -> str:
    out: list[str] = []
    pos = 0
    for m in _INLINE.finditer(text):
        out.append(esc(text[pos : m.start()]))
        if m.group("wiki") is not None:
            out.append(f'<span class="wikilink">{esc(m.group("wiki").split("|")[-1])}</span>')
        elif m.group("label") is not None:
            out.append(f'<a href="{esc(m.group("url"))}" rel="noreferrer noopener">{esc(m.group("label"))}</a>')
        elif m.group("bold") is not None:
            out.append(f"<strong>{esc(m.group('bold'))}</strong>")
        else:
            out.append(f"<em>{esc(m.group('ital'))}</em>")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(.*)$")


def markdown(text: str, links: dict[str, str] | None = None) -> str:
    """A tiny safe Markdown: headings, lists, bold, italics, [[wikilinks]] and https: links. Everything else is escaped text.
    `links` maps a whole list line to an item id: that line gets a small "Add a note" link."""
    out: list[str] = []
    para: list[str] = []
    in_list = False

    def flush() -> None:
        if para:
            out.append("<p>" + "<br>".join(inline_md(p) for p in para) + "</p>")
            para.clear()

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")[:2000]:
        h = _HEADING.match(line)
        item = _ITEM.match(line)
        if h:
            flush(), close_list()
            level = min(len(h.group(1)) + 1, 4)
            out.append(f"<h{level}>{inline_md(h.group(2))}</h{level}>")
        elif item:
            flush()
            if not in_list:
                out.append("<ul>")
                in_list = True
            ident = links.get(line.rstrip("\r")) if links else None
            more = f' <a class="add-note" href="/note?item={esc(quote(ident, safe=""))}">Add a note</a>' if ident else ""
            out.append(f"<li>{inline_md(item.group(1))}{more}</li>")
        elif not line.strip():
            flush(), close_list()
        else:
            close_list()
            para.append(line.strip())
    flush(), close_list()
    return "".join(out)


def today_page(
    date_text: str, calendar: str | None, daily: str | None, problems: list[str],
    commitments: str | None = None, commitment_links: dict[str, str] | None = None, daily_links: dict[str, str] | None = None,
    flash: tuple[str, str] | None = None,
) -> str:
    parts = [flash_html(flash), f'<p class="muted">{esc(date_text)}</p>']
    parts += [f'<div class="notice error">{esc(p)}</div>' for p in problems]
    parts.append("<h2>Calendar</h2>")
    parts.append(
        f'<div class="card note-body">{markdown(calendar)}</div>' if calendar else '<p class="muted">No calendar for today.</p>'
    )
    if commitments:
        parts.append("<h2>Commitments</h2>")
        parts.append(f'<div class="card note-body">{markdown(commitments, commitment_links)}</div>')
    parts.append("<h2>Daily note</h2>")
    parts.append(
        f'<div class="card note-body">{markdown(daily, daily_links)}</div>' if daily else '<p class="muted">No daily note for today.</p>'
    )
    return layout("Today", "/today", "".join(parts))


def status_page(text: str, jobs: Iterable) -> str:
    rows = "".join(
        f"<tr><td>{esc(h.job)}</td><td>{esc(h.state)}</td><td>{esc('not yet' if h.never_run else (h.last_status or '-'))}</td>"
        f"<td>{esc(h.consecutive_failures)}</td></tr>"
        for h in jobs
    )
    table = (
        "<h2>Jobs</h2><table><thead><tr><th>Job</th><th>State</th><th>Last run</th><th>Failures in a row</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        if rows
        else ""
    )
    return layout("Status", "/status", f"<pre>{esc(text)}</pre>{table}")


MAX_DIFF_LINES = 3000


def diff_is_cut(diff: str) -> bool:
    return diff.count("\n") + 1 > MAX_DIFF_LINES


def diff_html(diff: str) -> str:
    lines = []
    all_lines = diff.split("\n")
    for line in all_lines[:MAX_DIFF_LINES]:
        if line.startswith("+") and not line.startswith("+++"):
            cls = "add"
        elif line.startswith("-") and not line.startswith("---"):
            cls = "del"
        else:
            cls = "ctx"
        lines.append(f'<span class="{cls}">{esc(line)}</span>')
    out = "<pre>" + "".join(lines) + "</pre>"
    if len(all_lines) > MAX_DIFF_LINES:
        out += f'<div class="notice error">{len(all_lines) - MAX_DIFF_LINES} more lines not shown.</div>'
    return out


def changes_page(changes: Iterable, shadows: Iterable[tuple[str, str, list[tuple[str, str]]]], token: str, flash) -> str:
    parts = [flash_html(flash), "<h2>Recent changes</h2>"]
    n = 0
    for c in changes:
        n += 1
        what = "Undone" if c.kind == "undo" else "Changed"
        parts.append(
            f'<section class="card"><h3>{esc(c.summary)}</h3>'
            f'<p class="muted">{what} {esc(c.at.strftime("%Y-%m-%d %H:%M"))} by {esc(c.module)}, '
            f"{len(c.files)} file(s){' (earlier copies removed)' if c.pruned else ''}</p>"
            f'<form method="post" action="/changes/{esc(c.run_id)}/undo">{_token(token)}<button type="submit">Undo</button></form>'
            "</section>"
        )
    if not n:
        parts.append('<p class="muted">No changes yet.</p>')
    parts.append("<h2>Would have done</h2>")
    m = 0
    for run_id, job, diffs in shadows:
        m += 1
        body = "".join(f'<p class="muted">{esc(path)}</p>{diff_html(diff)}' for path, diff in diffs) or '<p class="muted">No changes planned.</p>'
        parts.append(f'<section class="card"><h3>{esc(job)}</h3><p class="muted">Run {esc(run_id)}</p>{body}</section>')
    if not m:
        parts.append('<p class="muted">No jobs are running in shadow.</p>')
    return layout("Changes", "/changes", "".join(parts))


# ------------------------------------------------------------------------------------------------ icon


def png_icon(size: int) -> bytes:
    """A plain square PNG: an accent-colour tile with a lighter inner square. Made with zlib and struct, no files."""
    bg, fg = (47, 95, 208), (250, 250, 250)
    lo, hi = size * 3 // 10, size * 7 // 10
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            row += bytes(fg if lo <= x < hi and lo <= y < hi else bg)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
