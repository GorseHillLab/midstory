"""HTML for the Lookout's pages. Every piece of text that came from a note, an ask, a card, a run or a feed goes through `esc`;
no raw HTML from any of them is ever put on a page. No inline scripts or styles."""

from __future__ import annotations

import contextvars
import html
import re
import struct
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from midstory.lookout import colors

TABS = (
    ("/", "Waiting"), ("/today", "Today"), ("/status", "Status"), ("/changes", "Changes"),
    ("/jobs", "Jobs"), ("/sources", "Sources"), ("/privacy", "Privacy"), ("/setup", "Setup"),
)
VOICE_TAB = ("/voice", "Voice notes")

# The files the Lookout serves under /static/, by exact request path (never a path built from the request).
STATIC = {
    "/static/lookout.css": ("lookout.css", "text/css; charset=utf-8"),
    "/static/lookout.js": ("lookout.js", "text/javascript; charset=utf-8"),
    "/static/fonts/DotGothic16-Regular.woff2": ("fonts/DotGothic16-Regular.woff2", "font/woff2"),
    "/static/fonts/AtkinsonHyperlegible-Regular.woff2": ("fonts/AtkinsonHyperlegible-Regular.woff2", "font/woff2"),
    "/static/fonts/AtkinsonHyperlegible-Bold.woff2": ("fonts/AtkinsonHyperlegible-Bold.woff2", "font/woff2"),
}
_STATIC_DIR = Path(__file__).resolve().parent / "static"


def static_asset(path: str) -> tuple[bytes, str] | None:
    """(bytes, content type) for one of the fixed static files, else None."""
    entry = STATIC.get(path)
    if entry is None:
        return None
    return (_STATIC_DIR / entry[0]).read_bytes(), entry[1]


@dataclass(frozen=True)
class Live:
    """What the live parts of a page show (the annunciators, the page keys' count, the owl, the title bar's clock). Only a
    paired device's request has one; every other page is drawn with bare chrome."""

    waiting: int = 0
    blockers: int = 0
    lamps: tuple[tuple[str, str, str], ...] = ()  # (legend, state, "off" | "amber" | "red")
    day: str = ""
    clock: str = ""
    voice: bool = False


class _Source:
    """The live state of the request being served, worked out once, the first time a page asks for it."""

    def __init__(self, make: Callable[[], Live]) -> None:
        self._make = make
        self._live: Live | None = None

    def get(self) -> Live:
        if self._live is None:
            try:
                self._live = self._make()
            except Exception:  # noqa: BLE001 - a page is never lost because its lamps could not be read
                self._live = Live(lamps=tuple((n, "--", "off") for n in LAMPS))
        return self._live


LAMPS = ("TIMER", "LOOKOUT", "CLAUDE", "ASKS")
_source = contextvars.ContextVar("midstory_live_source", default=None)


@dataclass(frozen=True)
class Screen:
    """What a paired request's pages need besides the live state: the form token (for the colour box), whether the request is an
    app's own web view (which shows the RECORD and SETTINGS keys), and a word for the title bar's flash (after a roll)."""

    token: str = ""
    app: bool = False
    bar: str = ""


_screen = contextvars.ContextVar("midstory_screen", default=None)


def set_screen(screen: Screen | None) -> None:
    _screen.set(screen)


def get_screen() -> Screen | None:
    return _screen.get()


def set_live(make: Callable[[], Live] | None) -> None:
    """Set for the request being served (each request has its own thread): how to work out its live state, once. None (the
    default, and what every unpaired request has) means pages are drawn with bare chrome."""
    _source.set(_Source(make) if make is not None else None)


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _keys(live: Live, here: str) -> str:
    shown = TABS[:2] + (VOICE_TAB,) + TABS[2:] if live.voice else TABS
    out = []
    for i, (href, label) in enumerate(shown, 1):
        lit = " lit-amber" if href == "/" and live.waiting else (" lit-white" if href == here else "")
        small = str(live.waiting) if href == "/" and live.waiting else f"F{i}"
        current = ' aria-current="page"' if href == here else ""
        out.append(f'<a class="key{lit}" href="{href}"{current}>{esc(label.upper())}<small>{small}</small></a>')
    return f'<nav class="panel bank n{len(shown)}" aria-label="Pages"><span class="plate">PAGE SELECT</span>{"".join(out)}</nav>'


def _lamps(live: Live) -> str:
    wins = "".join(
        f'<div class="win {esc(level)}"><span class="lg">{esc(name)}</span><small>{esc(state)}</small></div>'
        for name, state, level in live.lamps
    )
    return f'<div class="ann" role="group" aria-label="Annunciators">{wins}</div>'


def owl_html(live: Live, mood: str | None = None) -> str:
    """The lookout, in text characters: awake while anything waits, asleep when nothing does, happy after an answer. Decorative
    (aria-hidden) except the button, which with a script says "Hoo."."""
    asleep = not live.waiting and mood != "happy"
    if mood == "happy":
        eyes, top, state = '<span class="eye">^</span>,<span class="eye">^</span>', "    ", "happy"
    elif asleep:
        eyes, top, state = '<span class="eye">-</span>,<span class="eye">-</span>', " zZ ", "asleep"
    else:
        eyes = (
            '<span class="eyes"><span class="open"><span class="eye">O</span>,<span class="eye">O</span></span>'
            '<span class="shut"><span class="eye">-</span>,<span class="eye">-</span></span></span>'
        )
        top, state = "    ", "awake"
    art = f" ,_,{top}\n({eyes})   \n(   )   \n-\"-\"-   "
    say = "All clear. The lookout is napping." if asleep else ""
    return (
        f'<div class="perch"><span class="say" id="say" aria-hidden="true">{say}</span>'
        f'<button type="button" class="owl {state}" id="owl" aria-label="The lookout. Press to say hello.">'
        f'<span aria-hidden="true">{art}</span></button></div>'
    )


_PAGE_OF = {path: name for name, path in colors.PAGES.items()}
APP_KEYS = (("/app/record", "RECORD"), ("/app/settings", "SETTINGS"))  # the app's web view only; the app opens its own screens


def _color_box(key: str, token: str, n: int | None) -> str:
    """The [▒] box in the title bar: a small form that rolls new colours for what is on screen. Holding it (with the script)
    resets them; without the script, Setup lists every coded source and page with a Reset button."""
    keep = f'<input type="hidden" name="n" value="{int(n)}">' if n else ""
    return (
        f'<form class="pal-form" method="post" action="/colors">{_token(token)}'
        f'<input type="hidden" name="key" value="{esc(key)}">{keep}<input type="hidden" name="do" value="roll">'
        '<button type="submit" class="pal" id="pal" title="Color this card (hold for the standard colors)" '
        'aria-label="Color this card. Hold for the standard colors.">[\u2592]</button></form>'
    )


def layout(
    title: str, here: str, body: str, *, mood: str | None = None, bare: bool = False,
    color_key: str | None = None, color_n: int | None = None,
) -> str:
    """One page. With a live source set (a paired device) the page has the annunciators, the page keys and the owl; without
    one, or with `bare`, only the plate, the title bar and the screen: nothing about this computer's state."""
    source = None if bare else _source.get()
    live = source.get() if source is not None else None
    head = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f"<title>{esc(title)} - Midstory</title>"
        '<link rel="stylesheet" href="/static/lookout.css">'
    )
    screen = _screen.get() if live is not None else None
    key = color_key if colors.valid_key(color_key) else (f"page:{_PAGE_OF[here]}" if here in _PAGE_OF else None)
    if live is not None:
        head += '<link rel="stylesheet" href="/colors.css">'
        head += (
            '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
            '<link rel="apple-touch-icon" href="/icon-180.png">'
            f'<meta name="theme-color" content="{THEME_LIGHT}" media="(prefers-color-scheme: light)">'
            f'<meta name="theme-color" content="{THEME_DARK}" media="(prefers-color-scheme: dark)">'
            '<meta name="apple-mobile-web-app-capable" content="yes">'
            '<script src="/static/lookout.js" defer></script>'
        )
    head += "</head>"
    lamps = _lamps(live) if live is not None else ""
    keys = _keys(live, here) if live is not None else ""
    when = (
        f'<span class="when"><span class="day">{esc(live.day)} </span>{esc(live.clock)}</span>' if live is not None else ""
    )
    owl = owl_html(live, mood) if live is not None else ""
    app_keys = ""
    if screen is not None and screen.app:  # an app's own web view: the app catches these two links and opens its native screens
        links = "".join(f'<a class="key" href="{href}">{label}</a>' for href, label in APP_KEYS)
        app_keys = f'<nav class="appkeys" aria-label="App">{links}</nav>'
    crt = f'crt {colors.class_name(key)}' if key and live is not None else "crt"
    slot = _color_box(key, screen.token, color_n) if key and screen is not None and screen.token else ""
    shown, label = (screen.bar, f' data-label="{esc(title)}"') if screen is not None and screen.bar else (title, "")
    return (
        f'{head}<body><div class="desk">'
        f'<header class="panel top"><span class="plate">MIDSTORY LOOKOUT</span>{lamps}{app_keys}</header>{keys}'
        f'<section class="panel"><div class="bezel"><div class="{crt}">'
        f'<div class="bar"><span class="bl"><span class="bar-slot">{slot}</span>'
        f'<span class="brand">MIDSTORY <b>│</b> </span><h1 class="where"{label}>{esc(shown)}</h1></span>{when}</div>'
        f'<main class="body">{body}</main>{owl}'
        "</div></div></section></div></body></html>"
    )


THEME_LIGHT = "#c3c8bf"  # the panel's colours, light and dark
THEME_DARK = "#2c302d"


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
        return f'<pre class="list" role="status">{esc(text)}</pre>'
    return f'<div class="notice{" error" if kind == "error" else ""}" role="status">{esc(text)}</div>'


def _token(token: str) -> str:
    return f'<input type="hidden" name="token" value="{esc(token)}">'


PLAN_OPEN_LINES = 20  # a plan this short is shown open; a longer one is collapsed


def dos_label(label: str) -> str:
    """A button's label with its first letter marked (the DOS hot key look)."""
    return f"<span><u>{esc(label[:1])}</u>{esc(label[1:])}</span>" if label else ""


def plan_html(plan: tuple[str, list[tuple[str, str]]]) -> str:
    """The diffs an apply ask will make, from its run's plan: a black list, open when short, else collapsed (a long list is hard
    on a phone)."""
    state, diffs = plan
    body = "".join(f'<p class="muted">{esc(path)}</p>{diff_html(diff)}' for path, diff in diffs)
    if state == "cut":
        return (
            '<div class="notice error">Part of this change is too long to show here, so it cannot be approved here. '
            "Review it with the midstory command line, which prints the whole change.</div>"
            f'<details class="plan"><summary>See the changes ({len(diffs)})</summary>{body}</details>'
        )
    if state != "ok":
        return '<div class="notice error">The planned changes for this question could not be shown, so it cannot be approved here.</div>'
    if not diffs:
        return '<p class="muted">No file changes are planned.</p>'
    if sum(d.count("\n") + 1 for _, d in diffs) <= PLAN_OPEN_LINES:
        return f'<div class="plan">{body}</div>'
    return f'<details class="plan"><summary>See the changes ({len(diffs)})</summary>{body}</details>'


def _option_button(o, disabled: bool) -> str:
    if disabled:  # approving a plan that is cut or unreadable
        return f'<button type="button" class="tv" disabled>{dos_label(o.label)}</button>'
    mark = '<span class="sr"> (suggested)</span>' if o.recommended else ""
    cls = "tv def" if o.recommended else "tv"
    return f'<button type="submit" name="option" value="{esc(o.id)}" class="{cls}">{dos_label(o.label)}{mark}</button>'


def _order_nav(n: int, total: int) -> str:
    if total < 2:
        return ""
    prev_n, next_n = (n - 2) % total + 1, n % total + 1
    return (
        f'<div class="nav"><a class="tv" rel="prev" href="/?n={prev_n}">&#9668; Prev</a>'
        f'<a class="tv" rel="next" href="/?n={next_n}">Next &#9658;</a></div>'
    )


def asks_page(asks: Iterable, token: str, flash: tuple[str, str] | None, plans: dict | None = None, n: int = 1) -> str:
    """The Waiting page: one work order at a time. `n` (1-based) is clamped to the orders there are."""
    waiting = list(asks)
    total = len(waiting)
    parts = [flash_html(flash)]
    key, shown_n = None, None  # the card's colour key: its source (the job that raised it); the page's own when nothing waits
    if total == 0:
        parts.append('<div class="dlg"><div class="dt"><span>All clear</span></div><p>Nothing is waiting on you.</p></div>')
    else:
        n = min(max(int(n), 1), total)
        a = waiting[n - 1]
        key, shown_n = f"from:{a.module}", n
        out = [f'<section class="dlg{" blocker" if a.blocks else ""}"><div class="dt"><span>Work order {n} of {total}</span></div>']
        out.append(f"<h2>{esc(a.title)}</h2>")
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
                f'<form method="post" action="/asks/{esc(a.id)}/dismiss">{_token(token)}'
                f'<div class="btns"><button type="submit" class="tv">{dos_label("Dismiss")}</button></div></form>'
            )
        else:
            buttons = "".join(_option_button(o, blocked and a.action is not None and o.id == a.action.on) for o in a.options)
            out.append(
                f'<form method="post" action="/asks/{esc(a.id)}/answer">{_token(token)}'
                f'<input type="hidden" name="nonce" value="{esc(a.nonce)}"><div class="btns">{buttons}</div>'
                f'<div class="reply"><span aria-hidden="true">&gt;</span>'
                f'<textarea id="t-{esc(a.id)}" name="text" rows="1" maxlength="2000" aria-label="Or write a reply" '
                'placeholder="Or write a reply_"></textarea>'
                f'<button type="submit" name="send" value="text" class="tv">{dos_label("Send")}</button></div></form>'
            )
        out.append(_order_nav(n, total))
        out.append("</section>")
        parts.append("".join(out))
    mood = "happy" if flash and flash[0] == "ok" else None
    return layout("Waiting on you", "/", "".join(parts), mood=mood, color_key=key, color_n=shown_n)


# ------------------------------------------------------------------------------------------------ markdown

_INLINE = re.compile(
    r"\[\[(?P<wiki>[^\[\]\n]{1,200})\]\]"
    r"|\[(?P<label>[^\[\]\n]{1,200})\]\((?P<url>https://[^/()\s<>\"'][^()\s<>\"']{0,499})\)"
    r"|\*\*(?P<bold>[^*\n]{1,300})\*\*"
    r"|\*(?P<ital>[^*\n]{1,300})\*"
)


def _site(url: str) -> str:
    """The site a link goes to, as a person should read it: the host (in its ASCII form, so a look-alike letter can't pass for
    another site) and a port if the link names one. Never the user name or password a link may carry."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return ""
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
    return f"{host}:{port}" if port else host


def inline_md(text: str) -> str:
    out: list[str] = []
    pos = 0
    for m in _INLINE.finditer(text):
        out.append(esc(text[pos : m.start()]))
        if m.group("wiki") is not None:
            out.append(f'<span class="wikilink">{esc(m.group("wiki").split("|")[-1])}</span>')
        elif m.group("label") is not None:
            label, site = m.group("label"), _site(m.group("url"))
            out.append(f'<a href="{esc(m.group("url"))}" rel="noreferrer noopener">{esc(label)}</a>')
            if site and site not in label.lower():  # a link's words may be someone else's: show where it really goes
                out.append(f'<span class="site"> ({esc(site)})</span>')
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


def _dialog(title: str, inner: str, cls: str = "") -> str:
    """A grey dialog with a double frame and its title set into the top edge."""
    return f'<section class="{("dlg " + cls).strip()}"><div class="dt"><span>{esc(title)}</span></div>{inner}</section>'


def today_page(
    date_text: str, calendar: str | None, daily: str | None, problems: list[str],
    commitments: str | None = None, commitment_links: dict[str, str] | None = None, daily_links: dict[str, str] | None = None,
    flash: tuple[str, str] | None = None,
) -> str:
    parts = [flash_html(flash), f'<p class="muted">{esc(date_text)}</p>']
    parts += [f'<div class="notice error">{esc(p)}</div>' for p in problems]
    parts.append(_dialog("Calendar", markdown(calendar), "note-body") if calendar else '<p class="muted">No calendar for today.</p>')
    if commitments:
        parts.append(_dialog("Commitments", markdown(commitments, commitment_links), "note-body"))
    parts.append(
        _dialog("Daily note", markdown(daily, daily_links), "note-body") if daily else '<p class="muted">No daily note for today.</p>'
    )
    return layout("Today", "/today", "".join(parts))


def status_page(text: str, jobs: Iterable) -> str:
    rows = "".join(
        f"<tr><td>{esc(h.job)}</td><td>{esc(h.state)}</td><td>{esc('not yet' if h.never_run else (h.last_status or '-'))}</td>"
        f"<td>{esc(h.consecutive_failures)}</td></tr>"
        for h in jobs
    )
    table = (
        '<h2>Jobs</h2><div class="list"><table><thead><tr><th>Job</th><th>State</th><th>Last run</th><th>Failures in a row</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
        if rows
        else ""
    )
    return layout("Status", "/status", f'<pre class="list">{esc(text)}</pre>{table}')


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
    out = '<pre class="list">' + "".join(lines) + "</pre>"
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
