"""The calendar feed: fetch the saved calendar links and write one text file per local day into `feeds/calendar/`.

Plain code, no AI. Writes only inside the home's `feeds/calendar/`; never a note. Event text is other people's words: it is
copied and trimmed, never acted on. A calendar link is a password and never appears in anything returned or raised here.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from midstory import config as _config
from midstory.feeds.files import FeedError, atomic_write_text
from midstory.feeds.ics import Event, events_between
from midstory.feeds.secrets import read_calendar_urls

MAX_FETCH_BYTES = 10 * 1024 * 1024
FETCH_TIMEOUT = 30
DESCRIPTION_LIMIT = 500
_DAY_FILE = re.compile(r"\d{4}-\d{2}-\d{2}\.md")


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise FeedError("The calendar server redirected to an address that is not https.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_url(url: str) -> bytes:
    """Fetch a calendar over https (webcal: is read as https:). 30 s timeout, 10 MB cap."""
    if url[:9].lower() == "webcal://":
        url = "https://" + url[9:]
    if not url.lower().startswith("https://"):
        raise FeedError("only https: and webcal: links are used")
    opener = urllib.request.build_opener(_HttpsOnly)
    request = urllib.request.Request(url, headers={"User-Agent": "midstory-calendar-feed"})
    with opener.open(request, timeout=FETCH_TIMEOUT) as response:  # noqa: S310 - https only, checked above
        data = response.read(MAX_FETCH_BYTES + 1)
    if len(data) > MAX_FETCH_BYTES:
        raise FeedError("the calendar is larger than 10 MB")
    return data


def _clean_reason(exc: BaseException, url: str, number: int) -> str:
    """A fixed sentence for the failure. Never the exception's own text, which can hold the link or its password
    (Python's own errors quote the address); only our FeedError sentences, which are constants, are passed on."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"the server answered {exc.code}"
    if isinstance(exc, TimeoutError):
        return "it took too long to answer"
    if isinstance(exc, urllib.error.URLError):
        return "the server could not be reached"
    if isinstance(exc, FeedError):
        return " ".join(str(exc).split())[:200] if not _mentions_link(str(exc), url) else "the calendar could not be read"
    return f"an unexpected error ({type(exc).__name__}); check the link"


def _mentions_link(text: str, url: str) -> bool:
    return bool(re.search(r"(?i)(?:https?|webcal)://\S+|@", text)) or url.split("://", 1)[-1] in text


def _day_text(day: date, events: list[Event], zone: ZoneInfo) -> str:
    lines = [f"# {day.strftime('%A')}, {day.isoformat()}", ""]
    midnight = datetime.combine(day, time(), tzinfo=zone)
    todays = [e for e in events if e.start < midnight + timedelta(days=1) and e.end > midnight or e.start == midnight == e.end]
    todays.sort(key=lambda e: (not e.all_day, e.start, e.summary))
    if not todays:
        lines.append("(no events)")
    for ev in todays:
        who = ", ".join(dict.fromkeys(p for p in [ev.organizer, *ev.attendees] if p))
        if ev.all_day:
            when = "all day"
        elif ev.start < midnight:
            when = f"(continued) until {ev.end.astimezone(zone).strftime('%H:%M')}"
        else:
            end = ev.end.astimezone(zone)
            more = "" if end.date() == day else f"(+{(end.date() - day).days}d)"
            when = f"{ev.start.strftime('%H:%M')}-{end.strftime('%H:%M')}{more}"
        line = f"- {when} {ev.summary or '(no title)'}"
        if who:
            line += f" ({who})"
        if ev.location:
            line += f" @ {ev.location}"
        if ev.zone_guessed:
            line += " [time zone guessed]"
        if ev.rule_unsupported:
            line += " [repeat rule not supported; shown once]"
        lines.append(line)
        desc = ev.description
        if desc:
            if len(desc) > DESCRIPTION_LIMIT:
                desc = desc[:DESCRIPTION_LIMIT].rstrip() + " [...]"
            lines.extend("  " + part.rstrip() for part in desc.splitlines() if part.strip())
    return "\n".join(lines) + "\n"


def refresh(
    home: Path,
    *,
    fetch: Callable[[str], bytes] = fetch_url,
    now: datetime | None = None,
    days_back: int = 1,
    days_ahead: int = 14,
) -> list[str]:
    """Fetch every saved link and rewrite the day files. Returns plain-sentence problems (empty if all went well).

    If every link fails nothing is touched, so the last good copy stays. If some fail, the others are written but no
    old day file is removed.
    """
    home = Path(home)
    urls = read_calendar_urls(home)
    zone = ZoneInfo(_config.load(home).zone)
    now = now or datetime.now(zone)
    today = (now.astimezone(zone) if now.tzinfo else now.replace(tzinfo=zone)).date()
    first, last = today - timedelta(days=days_back), today + timedelta(days=days_ahead)
    w_start = datetime.combine(first, time(), tzinfo=zone)
    w_end = datetime.combine(last + timedelta(days=1), time(), tzinfo=zone)

    problems: list[str] = []
    merged: dict[tuple, Event] = {}
    good = 0
    for number, url in enumerate(urls, start=1):
        try:
            data = fetch(url)
        except Exception as exc:  # noqa: BLE001 - one bad link must not stop the others
            problems.append(f"calendar link {number} could not be fetched: {_clean_reason(exc, url, number)}.")
            continue
        try:
            events = events_between(data, w_start, w_end, zone)
        except FeedError as exc:
            problems.append(f"calendar link {number} could not be read: {_clean_reason(exc, url, number)}.")
            continue
        good += 1
        for ev in events:
            merged.setdefault((ev.uid, ev.start, ev.summary) if ev.uid else (id(ev),), ev)
    if not urls:
        return ["No calendar links are saved yet; add one to secrets/calendar.urls."]
    if not good:
        return problems

    folder = home / "feeds" / "calendar"
    events = sorted(merged.values(), key=lambda e: (e.start, not e.all_day, e.summary))
    day = first
    while day <= last:
        atomic_write_text(folder / f"{day.isoformat()}.md", _day_text(day, events, zone))
        day += timedelta(days=1)
    if not problems and folder.is_dir():
        keep = {f"{first + timedelta(days=n)}.md" for n in range((last - first).days + 1)}
        for path in folder.iterdir():
            if _DAY_FILE.fullmatch(path.name) and path.name not in keep and path.is_file() and not path.is_symlink():
                path.unlink()
    return problems
