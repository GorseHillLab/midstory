"""Read a LokalBot "meeting note export" folder as a transcript source.

Plain code, no AI. The export is untrusted text: it is only read, and the metadata Midstory relies on (title, date, start time,
participants) is taken from the file's front matter and written as a short kernel-made header above the untouched file.

ASSUMED LAYOUT. LokalBot's public pages say its export writes one Markdown note per meeting into a folder, named with the date,
the title and a short id, with front matter (an id, the date, a duration, a source, tags) and a summary, actions and an optional
transcript. They do not give exact keys. This reader therefore accepts: a `.md` file whose name starts with `YYYY-MM-DD`, with a
`---` front matter block holding `date` (a date, or a date and time), optionally `title`, `start`/`start_time`/`time` and
`participants` (or `attendees`, `people`) as a list. Anything else in the folder (other file types, notes without that name or
front matter, hidden sidecar files) is not a meeting export and is left alone.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

APP = "lokalbot"
EXTENSIONS = (".md",)
SETTLE_SECONDS = 10
MAX_PARTICIPANTS = 40
MAX_BYTES = 2 * 1024 * 1024
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})[ _-]*(.*?)(?:\s*\([0-9A-Za-z]{4,}\))?\.md$", re.IGNORECASE | re.DOTALL)
_TIME_KEYS = ("start", "start_time", "time")
_PEOPLE_KEYS = ("participants", "attendees", "people")


class NotExport(Exception):
    """The file is not a meeting export at all."""


class Malformed(Exception):
    """The file is named like an export but cannot be read as one."""


@dataclass
class Meeting:
    title: str
    date: str
    start: str | None
    participants: list[str]


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def _split_list(body: str) -> list[str]:
    parts, cur, quote, depth = [], "", "", 0
    for ch in body:
        if quote:
            cur += ch
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == "[":
            depth += 1
            cur += ch
        elif ch == "]":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [_unquote(p) for p in parts if p.strip()]


def _front_matter(text: str) -> tuple[dict[str, object], str] | None:
    """(fields, the text after the block), or None if the file has no front matter. Raises Malformed if it never closes."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    out: dict[str, object] = {}
    key = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return out, "\n".join(lines[i + 1 :])
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key is not None:
            cur = out.setdefault(key, [])
            if isinstance(cur, list):
                cur.append(_unquote(item.group(1)))
            continue
        pair = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if not pair:
            continue
        key, value = pair.group(1).lower(), pair.group(2).strip()
        if value.startswith("[") and value.endswith("]"):
            out[key] = _split_list(value[1:-1])
        elif value:
            out[key] = _unquote(value)
        else:
            out[key] = []
    raise Malformed("the front matter is never closed")


def _line(value: object, limit: int = 200) -> str:
    """One plain line: no control characters, no comment markers, no line breaks, bounded length."""
    text = re.sub(r"[\x00-\x1f\x7f  ]+", " ", str(value))
    text = text.replace("<!--", " ").replace("-->", " ")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _person(value: str) -> str:
    m = re.fullmatch(r"\[\[([^\]|]*)(?:\|([^\]]*))?\]\]", value.strip())
    return _line((m.group(2) or m.group(1)) if m else value, 100)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


def _moment(text: str, tz: ZoneInfo) -> tuple[date, time] | None:
    """A date and time in `tz` from an ISO date-and-time. Zone-less times are taken as already in `tz`."""
    try:
        m = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if m.tzinfo is not None:
        m = m.astimezone(tz)
    return m.date(), m.time().replace(second=0, microsecond=0)


def _when(date_text: str, time_text: str | None, tz: ZoneInfo) -> tuple[date, time | None]:
    d_text = date_text.strip()
    if len(d_text) <= 10:
        try:
            day = date.fromisoformat(d_text)
        except ValueError:
            raise Malformed("the date is not a date such as 2026-12-01") from None
        if time_text:
            t = time_text.strip()
            try:
                return day, time.fromisoformat(t).replace(second=0, microsecond=0)
            except ValueError:
                got = _moment(t, tz)
                if got is not None:
                    return got
        return day, None
    got = _moment(d_text, tz)
    if got is None:
        raise Malformed("the date is not a date such as 2026-12-01")
    return got


def parse(name: str, text: str, zone: str = "UTC") -> Meeting:
    """Read one export. Raises NotExport (not a meeting export) or Malformed (named like one but unreadable)."""
    m = _NAME.match(name)
    if m is None:
        raise NotExport("is not a LokalBot meeting export")
    parsed = _front_matter(text)
    if parsed is None:
        raise NotExport("has no front matter, so it is not a meeting export")
    fm, body = parsed
    raw_date = fm.get("date")
    if raw_date is not None and not isinstance(raw_date, str):
        raise Malformed("the date is not a date such as 2026-12-01")
    time_text = next((fm[k] for k in _TIME_KEYS if isinstance(fm.get(k), str) and fm[k]), None)
    tz = _zone(zone)
    day, clock = _when(raw_date or m.group(1), time_text, tz)  # type: ignore[arg-type]
    title = _line(fm["title"] if isinstance(fm.get("title"), str) else m.group(2)) or "Untitled meeting"
    people = next((fm[k] for k in _PEOPLE_KEYS if k in fm), [])
    if isinstance(people, str):
        people = _split_list(people)
    names = [p for p in (_person(str(x)) for x in people[:MAX_PARTICIPANTS]) if p]  # type: ignore[index]
    if not body.strip():
        raise Malformed("there is no text after the front matter")
    start = f"{clock.strftime('%H:%M')} ({tz.key})" if clock else None
    return Meeting(title, day.isoformat(), start, names)


def header(meeting: Meeting) -> str:
    """The kernel-written header: single plain lines, built only from the parsed metadata."""
    people = ", ".join(meeting.participants) if meeting.participants else "not given"
    return (
        "<!-- Midstory header: written by Midstory from the export's metadata; the export itself follows unchanged. -->\n"
        f"Title: {meeting.title}\n"
        f"Date: {meeting.date}\n"
        f"Start: {meeting.start or 'not given'}\n"
        f"Participants: {people}\n"
        "<!-- end of Midstory header -->\n\n"
    )


def is_settling(mtime: float, now: datetime) -> bool:
    """True if the file changed in the last few seconds, so it may still be being written."""
    return now.timestamp() - mtime < SETTLE_SECONDS


def count_exports(folder: Path, walk) -> int:
    """How many readable meeting exports are in `folder` (`walk` is the transcripts folder walker)."""
    count = 0
    for _label, path in walk(folder, EXTENSIONS):
        try:
            with open(path, "rb") as f:
                text = f.read(MAX_BYTES).decode("utf-8", "replace")
            parse(path.name, text)
            count += 1
        except (NotExport, Malformed, OSError):
            continue
    return count


def doctor_line(folder: Path | None, walk) -> tuple[bool | None, str]:
    """The one `doctor` line for a LokalBot source."""
    if folder is None or not folder.is_dir():
        return (None, "LokalBot is the transcripts source, but its export folder is not set or cannot be found.")
    n = count_exports(folder, walk)
    if n:
        return (True, f"LokalBot: {n} meeting export{'s' if n != 1 else ''} found in the transcripts folder.")
    return (None, "LokalBot: no meeting exports found in the transcripts folder yet; turn on Meeting note export in LokalBot and point it there.")
