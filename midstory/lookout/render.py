"""HTML for the Lookout's pages. Every piece of text that came from a note, an ask, a card, a run or a feed goes through `esc`;
no raw HTML from any of them is ever put on a page. No inline scripts or styles."""

from __future__ import annotations

import contextvars
import html
import re
import struct
import zlib
from datetime import datetime
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from midstory.lookout import theme as theme_mod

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


# The pages that live under More: the More button is lit while one of them is open.
MORE_PAGES = ("/more", "/status", "/jobs", "/sources", "/privacy", "/setup", "/voice")
# The four page buttons: (path, label, the paths that light it).
BUTTONS = (
    ("/", "Waiting", ("/",)),
    ("/today", "Today", ("/today",)),
    ("/changes", "Changes", ("/changes",)),
    ("/more", "More", MORE_PAGES),
)
APP_LINKS = (  # the app's web view only; the app catches both links and opens its own screens
    ("/app/record", "Record", "Record a voice note"),
    ("/app/settings", "Settings", "This app and this phone"),
)
MORE_LINKS = (
    ("/status", "Status", "Is everything running?"),
    ("/jobs", "Jobs", "What runs, and what it would do"),
    ("/sources", "Sources", "Calendar, transcripts, recordings"),
    ("/privacy", "Privacy", "What each job reads, and where it may go"),
    ("/setup", "Setup", "Timers, data, how it looks"),
)
VOICE_LINK = ("/voice", "Voice notes", "Your voice notes")

# The strip's round icons, drawn in the strip's own colour (`currentColor`).
_RING = '<circle cx="17" cy="15" r="13" fill="none" stroke="currentColor" stroke-width="2"/>'
ICONS = {
    "/": _RING + '<path d="M9 16h5l2 3h2l2-3h5M10 16l3-6h8l3 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
    "/today": _RING + '<rect x="10" y="9" width="14" height="13" fill="none" stroke="currentColor" stroke-width="2"/>'
    '<path d="M10 13h14M13 7v4M21 7v4" stroke="currentColor" stroke-width="2"/>',
    "/changes": _RING + '<path d="M10 12h12l-3-3M24 18H12l3 3" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round"/>',
    "/more": _RING + '<circle cx="11" cy="15" r="1.8" fill="currentColor"/><circle cx="17" cy="15" r="1.8" fill="currentColor"/>'
    '<circle cx="23" cy="15" r="1.8" fill="currentColor"/>',
}


@dataclass(frozen=True)
class Status:
    """One item of the status line. `state` is "ok" (quiet), "bad" (`words` says what is wrong) or "unknown" (not known cheaply:
    shown as "--", never guessed)."""

    name: str
    state: str = "ok"
    words: str = ""


@dataclass(frozen=True)
class Live:
    """What the live parts of a page show (the status line, the Waiting count, the clock, whether Voice exists). Only a paired
    device's request has one; every other page is drawn with bare chrome."""

    waiting: int = 0
    blockers: int = 0
    status: tuple[Status, ...] = ()
    day: str = ""
    clock: str = ""
    voice: bool = False
    zone: str = ""  # the time zone the clock is in ("" when not known): used to show when a question was raised
    ticking: bool = False  # the clock is the real time, so the page script keeps it current (a demo's fixed time is left as served)


class _Source:
    """The live state of the request being served, worked out once, the first time a page asks for it."""

    def __init__(self, make: Callable[[], Live]) -> None:
        self._make = make
        self._live: Live | None = None

    def get(self) -> Live:
        if self._live is None:
            try:
                self._live = self._make()
            except Exception:  # noqa: BLE001 - a page is never lost because its status could not be read
                self._live = Live(status=tuple(Status(n, "unknown", "--") for n in STATUS_NAMES))
        return self._live


STATUS_NAMES = ("Timer", "Lookout", "Claude")
_source = contextvars.ContextVar("midstory_live_source", default=None)


@dataclass(frozen=True)
class Screen:
    """What a paired request's pages need besides the live state: whether the request is an app's own web view (which also lists
    Record and Settings on More), and the chosen theme (one of `theme.THEMES`, worked out once per request)."""

    app: bool = False
    theme: str = "system"


_screen = contextvars.ContextVar("midstory_screen", default=None)


def set_screen(screen: Screen | None) -> None:
    _screen.set(screen)


def get_screen() -> Screen | None:
    return _screen.get()


def set_live(make: Callable[[], Live] | None) -> None:
    """Set for the request being served (each request has its own thread): how to work out its live state, once. None (the
    default, and what every unpaired request has) means pages are drawn with bare chrome."""
    _source.set(_Source(make) if make is not None else None)


def current_live() -> Live | None:
    """The live state of this request, or None for an unpaired one."""
    source = _source.get()
    return source.get() if source is not None else None


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _strip(live: Live, here: str) -> str:
    """The four page buttons: fixed to the bottom of a phone, down the left of a computer (CSS alone moves them)."""
    out = []
    for href, label, owns in BUTTONS:
        current = ' aria-current="page"' if here in owns else ""
        count = f'<span class="cnt">{live.waiting}</span>' if href == "/" and live.waiting else ""
        icon = f'<svg width="34" height="30" viewBox="0 0 34 30" aria-hidden="true">{ICONS[href]}</svg>'
        out.append(f'<a href="{href}"{current}><span class="ic">{icon}{count}</span>{label}</a>')
    return f'<nav class="strip" aria-label="Pages">{"".join(out)}</nav>'


def _status_line(live: Live) -> str:
    """One quiet line while all is well. The item that needs a look becomes a dark block that says what is wrong; a state that
    is not known shows "--". Waiting asks are not here: they show on Waiting's button and tab."""
    quiet = [i.name if i.state == "ok" else f"{i.name} {i.words or '--'}" for i in live.status if i.state != "bad"]
    blocks = [
        f'<div class="blk"><span><b>{esc(i.words or i.name)}</b></span><a href="/status">Status &#9656;</a></div>'
        for i in live.status
        if i.state == "bad"
    ]
    if live.blockers:
        who = "A job is" if live.blockers == 1 else f"{live.blockers} jobs are"
        blocks.append(f'<div class="blk"><span><b>{who} waiting on you</b></span><a href="/">Waiting &#9656;</a></div>')
    line = f'<div class="s-ok">{esc(" · ".join(quiet))}</div>' if quiet else ""
    return f'<div class="status" role="group" aria-label="Status">{"".join(blocks)}{line}</div>'


OWL_PATHS = {  # the lookout in 14 by 14 square cells: awake, asleep (eyes shut) and happy (eyes smiling)
    "awake": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h2v1h-2zM6 4h2v1h-2zM12 4h2v1h-2z"
    "M0 5h2v1h-2zM3 5h2v1h-2zM6 5h2v1h-2zM9 5h2v1h-2zM12 5h2v1h-2zM0 6h2v1h-2zM3 6h2v1h-2zM6 6h2v1h-2zM9 6h2v1h-2zM12 6h2v1h-2z"
    "M0 7h2v1h-2zM6 7h2v1h-2zM12 7h2v1h-2zM0 8h14v1h-14zM1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2zM9 10h2v1h-2z"
    "M12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2zM2 13h3v1h-3zM9 13h3v1h-3z",
    "asleep": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h14v1h-14zM0 5h14v1h-14z"
    "M0 6h2v1h-2zM6 6h2v1h-2zM12 6h2v1h-2zM0 7h14v1h-14zM0 8h14v1h-14zM1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2z"
    "M9 10h2v1h-2zM12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2zM2 13h3v1h-3zM9 13h3v1h-3z",
    "happy": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h14v1h-14zM0 5h3v1h-3z"
    "M5 5h4v1h-4zM11 5h3v1h-3zM0 6h2v1h-2zM3 6h2v1h-2zM6 6h2v1h-2zM9 6h2v1h-2zM12 6h2v1h-2zM0 7h14v1h-14zM0 8h14v1h-14z"
    "M1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2zM9 10h2v1h-2zM12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2z"
    "M2 13h3v1h-3zM9 13h3v1h-3z",
}


def owl_state(waiting: int, mood: str | None = None) -> str:
    """awake while anything waits, asleep when nothing does, happy on the page shown right after an answer."""
    return "happy" if mood == "happy" else ("awake" if waiting else "asleep")


def owl_svg(state: str, size: str = "") -> str:
    """The lookout drawn in square cells of the ink colour. Decorative (aria-hidden): no button, no blink, no sound."""
    cls = f"owl {state}" + (f" {size}" if size else "")
    return f'<svg class="{cls}" viewBox="0 0 14 14" aria-hidden="true" focusable="false"><path d="{OWL_PATHS[state]}"/></svg>'


THEME_LIGHT = "#C7CDBE"  # the screen's colour in Classic (light) and in Night (dark): the browser bar and the web manifest
THEME_DARK = "#151A14"
THEME_NAMES = theme_mod.THEMES


def layout(title: str, here: str, body: str, *, bare: bool = False, wide: bool = False) -> str:
    """One page, on the organizer's screen. With a live source set (a paired device) the page has the clock, the status line and
    the strip of four buttons; without one, or with `bare`, only the screen and the title tab: nothing about this computer's
    state. `wide` (the Waiting page) lets the page use the whole screen on a computer; any other page is one centred column."""
    source = None if bare else _source.get()
    live = source.get() if source is not None else None
    head = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f"<title>{esc(title)} - Midstory</title>"
        '<link rel="stylesheet" href="/static/lookout.css">'
    )
    if live is not None:
        head += (
            '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
            '<link rel="apple-touch-icon" href="/icon-180.png">'
            f'<meta name="theme-color" content="{THEME_LIGHT}" media="(prefers-color-scheme: light)">'
            f'<meta name="theme-color" content="{THEME_DARK}" media="(prefers-color-scheme: dark)">'
            '<meta name="apple-mobile-web-app-capable" content="yes">'
            '<script src="/static/lookout.js" defer></script>'
        )
    head += "</head>"
    tab = esc("Waiting" if here == "/" and live is not None else title)
    if live is not None and here == "/" and live.waiting:
        tab += f' <span class="tabn">{live.waiting}</span>'
    zone_attr = f' data-zone="{esc(live.zone)}"' if live is not None and live.zone and live.ticking else ""
    when = f'<span class="clock"{zone_attr}><span class="day">{esc(live.day)} &middot; </span>{esc(live.clock)}</span>' if live is not None else ""
    status = _status_line(live) if live is not None else ""
    strip = _strip(live, here) if live is not None else ""
    screen = get_screen()
    chosen = screen.theme if live is not None and screen is not None and screen.theme in THEME_NAMES else "system"
    return (
        f'{head}<body class="org" data-theme="{chosen}"{"" if live is not None else " data-bare"}>'
        f'<div class="lcd"><header class="hd"><h1 class="tab">{tab}</h1>{when}</header>{status}'
        f'<main class="page{" wide" if wide else ""}">{body}</main></div>{strip}</body></html>'
    )


def more_page() -> str:
    """The More page: the pages that do not fit on the four buttons. In an app's own web view Record and Settings come first;
    the app catches those two links and opens its own screens (no other browser is shown them)."""
    live, screen = current_live(), get_screen()
    links = list(APP_LINKS) if screen is not None and screen.app else []
    links += MORE_LINKS
    if live is not None and live.voice:
        links.append(VOICE_LINK)
    rows = "".join(
        f'<a class="row lnk" href="{href}"><span><b>{esc(name)}</b><small>{esc(note)}</small></span><span class="go">&#9656;</span></a>'
        for href, name, note in links
    )
    return layout("More", "/more", f'<nav class="rows" aria-label="More pages">{rows}</nav>')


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


def plan_html(plan: tuple[str, list[tuple[str, str]]]) -> str:
    """The diffs an apply ask will make, from its run's plan: a plain list, open when short, else collapsed (a long list is hard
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
        return f'<button type="button" class="btn" disabled>{esc(o.label)}</button>'
    mark = '<span class="sr"> (suggested)</span>' if o.recommended else ""
    cls = "btn on" if o.recommended else "btn"
    return f'<button type="submit" name="option" value="{esc(o.id)}" class="{cls}">{esc(o.label)}{mark}</button>'


def _order_nav(n: int, total: int, state: str) -> str:
    """Prev and Next (one card is open at a time), with the small owl between them on a phone."""
    owl = owl_svg(state, "sm")
    if total < 2:
        return f'<div class="navrow">{owl}</div>'
    prev_n, next_n = (n - 2) % total + 1, n % total + 1
    return (
        f'<div class="navrow"><a class="btn sm" rel="prev" href="/?n={prev_n}">&#9666; Prev</a>{owl}'
        f'<a class="btn sm" rel="next" href="/?n={next_n}">Next &#9656;</a></div>'
    )


def _when(created: str) -> str:
    """The time of day a question was raised, in the Lookout's time zone ("8:10"); "" when either is not known (never a guess)."""
    live = current_live()
    if live is None or not live.zone:
        return ""
    try:
        moment = datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone(ZoneInfo(live.zone))
    except (ValueError, OverflowError, OSError, KeyError):
        return ""
    return f"{moment.hour}:{moment.minute:02d}"


def _from_name(module: str, names: dict[str, str] | None) -> str:
    """Who an ask is from, as a person reads it: the module's name ("Meeting notes"), "Midstory" for the kernel's own asks, else the id."""
    if module == "kernel":
        return "Midstory"
    return (names or {}).get(module) or module


def _waiting_list(waiting: list, n: int, names: dict[str, str] | None = None) -> str:
    """The list of waiting cards, one row each linking to its card (`/?n=N`, so it works without the script). Shown beside the
    open card on a computer; hidden on a phone, which has Prev and Next."""
    total = len(waiting)
    rows = "".join(
        f'<a class="item{" on" if i == n else ""}" href="/?n={i}"{" aria-current=" + chr(34) + "true" + chr(34) if i == n else ""}>'
        f'<span class="chk"></span><span><span class="t">{esc(a.title)}</span>'
        f'<span class="s">{esc(_from_name(a.module, names))}{" &middot; " + _when(a.created) if _when(a.created) else ""}</span></span></a>'
        for i, a in enumerate(waiting, 1)
    )
    return (
        f'<aside class="wlist" aria-label="Waiting cards"><div class="lbl">{total} waiting on you</div>{rows}'
        f'{owl_svg("awake", "lg")}</aside>'
    )


def _done_row(flash: tuple[str, str] | None) -> str:
    """The row shown right after an answer succeeded: the happy owl and what was recorded."""
    text = esc(flash[1]) if flash else ""
    return f'<div class="done" role="status">{owl_svg("happy", "md")}<span>{text}</span></div>'


def asks_page(
    asks: Iterable, token: str, flash: tuple[str, str] | None, plans: dict | None = None, n: int = 1, names: dict[str, str] | None = None
) -> str:
    """The Waiting page: one card at a time. `n` (1-based) is clamped to the cards there are."""
    waiting = list(asks)
    total = len(waiting)
    mood = "happy" if flash and flash[0] == "ok" else None
    parts = [_done_row(flash) if mood else flash_html(flash)]
    if total == 0:
        if mood:  # the answer just recorded was the last one
            parts.append('<section class="card"><h2>All clear</h2><p>Nothing is waiting on you.</p></section>')
        else:
            parts.append(
                f'<div class="nap">{owl_svg("asleep", "xl")}<h2 class="big">All clear. The lookout is napping.</h2>'
                '<p class="p q">Nothing is waiting for you. The next question will show up here.</p>'
                '<a class="btn" href="/today">See Today</a></div>'
            )
        return layout("Waiting on you", "/", "".join(parts), wide=True)
    n = min(max(int(n), 1), total)
    a = waiting[n - 1]
    state = owl_state(total)  # the small owl between Prev and Next; the happy one is in the row that says what was recorded
    out = [f'<section class="card open" aria-label="Waiting on you, {n} of {total}">']
    out.append(
        f'<div class="meta"><span class="chk"></span><span>{n} of {total} &middot; from {esc(_from_name(a.module, names))}</span>'
        '<span class="bang" title="Needs an answer">!</span></div>'
    )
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
    out.append("</section>")
    card = "".join(out)
    if total > 1:  # the next card shows dimmed under this one
        nxt = waiting[n % total]
        card += (
            f'<a class="card next" href="/?n={n % total + 1}"><span class="chk"></span>'
            f'<span>{n % total + 1} of {total} &middot; {esc(nxt.title)}</span></a>'
        )
    if a.is_card:
        form = (
            f'<form class="act" method="post" action="/asks/{esc(a.id)}/dismiss">{_token(token)}'
            '<div class="btns"><button type="submit" class="btn">Dismiss</button></div></form>'
        )
    else:
        buttons = "".join(_option_button(o, blocked and a.action is not None and o.id == a.action.on) for o in a.options)
        form = (
            f'<form class="act" method="post" action="/asks/{esc(a.id)}/answer">{_token(token)}'
            f'<input type="hidden" name="nonce" value="{esc(a.nonce)}">'
            f'<div class="reply"><label for="t-{esc(a.id)}">Or write a reply</label>'
            f'<textarea id="t-{esc(a.id)}" name="text" rows="1" maxlength="2000" placeholder="Type here"></textarea>'
            '<button type="submit" name="send" value="text" class="btn sm">Send</button></div>'
            f'<div class="btns">{buttons}</div></form>'
        )
    main = f'<div class="wmain">{card}{_order_nav(n, total, state)}{form}</div>'
    return layout("Waiting on you", "/", f'{parts[0]}<div class="waiting">{_waiting_list(waiting, n, names)}{main}</div>', wide=True)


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
_TASK = re.compile(r"^\[([ xX])\](?:\s+(.*))?$")


_FENCE_LINE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def line_anchor(ident: str) -> str:
    """The page anchor of one list line, from its item id (letters, digits and dashes only)."""
    return "t-" + re.sub(r"[^A-Za-z0-9]+", "-", ident)


def _task_li(done: bool, body: str, ident: str | None, token: str, more: str) -> str:
    """A checklist line: a real checkbox button (a form) when the line has an item id, else a read-only box. Never raw brackets.
    `more` (the "Add a note" link) goes inside the text, so it flows after the words as on a plain line instead of taking a
    column of its own, which squeezed it off the card at phone width."""
    text_html = f'<span class="task-text">{inline_md(body)}{more}</span>'
    cls = "task done" if done else "task"
    if not ident:
        label = "Done" if done else "Not done"
        return f'<li class="{cls}"><span class="box" role="img" aria-label="{label}"></span>{text_html}</li>'
    verb = "Untick" if done else "Tick"
    name = esc(f"{verb}: {body.strip()}" if body.strip() else verb)
    return (
        f'<li class="{cls}" id="{line_anchor(ident)}"><form method="post" action="/check" class="tick">{_token(token)}'
        f'<input type="hidden" name="item" value="{esc(ident)}">'
        f'<input type="hidden" name="state" value="{"open" if done else "done"}">'
        f'<button type="submit" class="box" aria-label="{name}"></button></form>{text_html}</li>'
    )


def markdown(text: str, links: dict[str, str] | None = None, token: str = "") -> str:
    """A tiny safe Markdown: headings, lists, bold, italics, [[wikilinks]] and https: links. Everything else is escaped text.
    `links` maps a whole list line to an item id: that line gets a small "Add a note" link, and a checklist line (`[ ]` or `[x]`)
    with an id becomes a checkbox that posts to /check with `token`. A checklist line with no id gets a read-only box."""
    out: list[str] = []
    para: list[str] = []
    in_list = False
    fence = ""  # inside a fenced block no line is linked: a copy of a real line there must not carry its id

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
        fm = _FENCE_LINE.match(line)
        if fm:
            if not fence:
                fence = fm.group(1)[0]
            elif fm.group(1)[0] == fence:
                fence = ""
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
            ident = links.get(line.rstrip("\r")) if links and not fence else None
            more = f' <a class="add-note" href="/note?item={esc(quote(ident, safe=""))}">Add a note</a>' if ident else ""
            task = _TASK.match(item.group(1))
            if task:
                out.append(_task_li(task.group(1) != " ", task.group(2) or "", ident, token, more))
            else:
                out.append(f"<li>{inline_md(item.group(1))}{more}</li>")
        elif not line.strip():
            flush(), close_list()
        else:
            close_list()
            para.append(line.strip())
    flush(), close_list()
    return "".join(out)


def _dialog(title: str, inner: str, cls: str = "") -> str:
    """A boxed section with its title across the top."""
    return f'<section class="{("dlg " + cls).strip()}"><div class="dt"><span>{esc(title)}</span></div>{inner}</section>'


def trim_note(text: str, drop_first: bool = True) -> str:
    """A note for a Today card: leave out its first `#` heading (the card has its own title, and a daily note's is the date) and any
    heading with nothing under it before the next heading of the same or a higher level (or the end)."""
    lines = text.split("\n")
    head = re.compile(r"^(#{1,6})\s+\S")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if drop_first and first is not None:
        m = re.match(r"^#\s+\S", lines[first])
        if m:
            del lines[first]
    changed = True
    while changed:  # dropping an empty sub-heading can leave its parent empty
        changed = False
        out: list[str] = []
        for i, ln in enumerate(lines):
            m = head.match(ln)
            if m:
                level = len(m.group(1))
                empty = True
                for nxt in lines[i + 1:]:
                    if not nxt.strip():
                        continue
                    n2 = head.match(nxt)
                    empty = bool(n2 and len(n2.group(1)) <= level)
                    break
                if empty:
                    changed = True
                    continue
            out.append(ln)
        lines = out
    return "\n".join(out).strip("\n")


def today_page(
    date_text: str, calendar: str | None, daily: str | None, problems: list[str],
    commitments: str | None = None, commitment_links: dict[str, str] | None = None, daily_links: dict[str, str] | None = None,
    flash: tuple[str, str] | None = None, token: str = "",
) -> str:
    parts = [flash_html(flash), f'<p class="muted">{esc(date_text)}</p>']
    parts += [f'<div class="notice error">{esc(p)}</div>' for p in problems]
    parts.append(_dialog("Calendar", markdown(calendar), "note-body") if calendar else '<p class="muted">No calendar for today.</p>')
    if commitments:
        parts.append(_dialog("Commitments", markdown(trim_note(commitments), commitment_links, token), "note-body"))
    parts.append(
        _dialog("Daily note", markdown(trim_note(daily), daily_links, token), "note-body") if daily else '<p class="muted">No daily note for today.</p>'
    )
    return layout("Today", "/today", "".join(parts))


def status_page(text: str, jobs: Iterable) -> str:
    """The status text and a Jobs table. On a wide screen a table; on a phone each job is a block (its id on its own line, then
    state, last run and failures in a row), so no word is split."""
    jobs = list(jobs)

    def last_run(h) -> str:
        return "not yet" if h.never_run else (h.last_status or "-")

    rows = "".join(
        f"<tr><td>{esc(h.job)}</td><td>{esc(h.state)}</td><td>{esc(last_run(h))}</td><td>{esc(h.consecutive_failures)}</td></tr>"
        for h in jobs
    )
    blocks = "".join(
        f'<div class="jb"><strong>{esc(h.job)}</strong><span>{esc(h.state)}</span><span>Last run: {esc(last_run(h))}</span>'
        f"<span>Failures in a row: {esc(h.consecutive_failures)}</span></div>"
        for h in jobs
    )
    table = (
        '<h2>Jobs</h2><div class="list jtable"><table><thead><tr><th>Job</th><th>State</th><th>Last run</th><th>Failures in a row</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div><div class="list jblocks">{blocks}</div>'
        if rows
        else ""
    )
    return layout("Status", "/status", f'<pre class="list">{esc(text)}</pre>{table}')


MAX_DIFF_LINES = 3000


def diff_is_cut(diff: str) -> bool:
    return diff.count("\n") + 1 > MAX_DIFF_LINES


def diff_html(diff: str) -> str:
    """A diff on a one-colour screen: an added line has a bold "+", a removed line a "−" and its text struck through."""
    lines = []
    all_lines = diff.split("\n")
    for line in all_lines[:MAX_DIFF_LINES]:
        if line.startswith("+") and not line.startswith("+++"):
            lines.append(f'<span class="add"><b>+</b>{esc(line[1:])}</span>')
        elif line.startswith("-") and not line.startswith("---"):
            lines.append(f'<span class="del"><b>\u2212</b><s>{esc(line[1:])}</s></span>')
        else:
            lines.append(f'<span class="ctx">{esc(line)}</span>')
    out = '<pre class="list">' + "".join(lines) + "</pre>"
    if len(all_lines) > MAX_DIFF_LINES:
        out += f'<div class="notice error">{len(all_lines) - MAX_DIFF_LINES} more lines not shown.</div>'
    return out


def _change_time(at: datetime) -> str:
    """When a change was made, in the Lookout's time zone like every other page ("2026-12-03 22:44"); as given when not known."""
    live = current_live()
    if live is not None and live.zone and at.tzinfo is not None:
        try:
            at = at.astimezone(ZoneInfo(live.zone))
        except (ValueError, OverflowError, OSError, KeyError):
            pass
    return at.strftime("%Y-%m-%d %H:%M")


def changes_page(
    changes: Iterable,
    shadows: Iterable[tuple[str, str, list[tuple[str, str]]]],
    token: str,
    flash,
    shadow_jobs: int = 0,
    names: dict[str, str] | None = None,
) -> str:
    parts = [flash_html(flash), "<h2>Recent changes</h2>"]
    n = 0
    for c in changes:
        n += 1
        what = "Undone" if c.kind == "undo" else "Changed"
        count = len(c.files)
        parts.append(
            f'<section class="card"><h3>{esc(c.summary)}</h3>'
            f'<p class="muted">{what} {esc(_change_time(c.at))} by {esc(_from_name(c.module, names))}, '
            f"{count} file{'' if count == 1 else 's'}{' (earlier copies removed)' if c.pruned else ''}</p>"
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
        parts.append(
            '<p class="muted">Jobs in shadow show here after their first run.</p>' if shadow_jobs
            else '<p class="muted">No jobs are running in shadow.</p>'
        )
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
