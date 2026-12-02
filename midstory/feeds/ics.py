"""Read an iCalendar (ICS) feed and list the events in a window, repeats expanded. Standard library only.

Everything in an invitation is someone else's text: this module copies and reshapes it and never acts on it. A malformed event
is skipped; an unsupported repeat rule makes the event appear once with `rule_unsupported` set; a size limit is an error.
"""

from __future__ import annotations

import calendar as _cal
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Iterator
from zoneinfo import ZoneInfo

from midstory.feeds.files import FeedError

MAX_BYTES = 10 * 1024 * 1024
MAX_OCCURRENCES = 5000
_MAX_CANDIDATES = 200_000

WINDOWS_ZONES = {
    "Eastern Standard Time": "America/New_York",
    "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver",
    "Pacific Standard Time": "America/Los_Angeles",
    "US Mountain Standard Time": "America/Phoenix",
    "Hawaiian Standard Time": "Pacific/Honolulu",
    "Atlantic Standard Time": "America/Halifax",
    "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin",
    "Central Europe Standard Time": "Europe/Budapest",
    "Romance Standard Time": "Europe/Paris",
    "Central European Standard Time": "Europe/Warsaw",
    "FLE Standard Time": "Europe/Helsinki",
    "Russian Standard Time": "Europe/Moscow",
    "India Standard Time": "Asia/Kolkata",
    "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "New Zealand Standard Time": "Pacific/Auckland",
    "UTC": "UTC",
}


class IcsError(FeedError):
    """The calendar data is over a limit. The message is one plain sentence."""


@dataclass(frozen=True)
class Event:
    uid: str
    summary: str
    start: datetime  # aware, in the zone asked for; all-day events start at local midnight
    end: datetime  # exclusive
    all_day: bool = False
    location: str = ""
    description: str = ""
    organizer: str = ""
    attendees: tuple[str, ...] = ()
    zone_guessed: bool = False
    rule_unsupported: bool = False


# ---- text level ----

def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _parse_line(line: str) -> tuple[str, dict[str, str], str] | None:
    m = re.match(r"[A-Za-z0-9-]+", line)
    if not m:
        return None
    name = m.group(0).upper()
    i = m.end()
    params: dict[str, str] = {}
    while i < len(line) and line[i] == ";":
        eq = line.find("=", i)
        if eq < 0:
            return None
        pname = line[i + 1:eq].upper()
        j = eq + 1
        if line[j:j + 1] == '"':
            end = line.find('"', j + 1)
            if end < 0:
                return None
            pval = line[j + 1:end]
            j = end + 1
        else:
            k = j
            while k < len(line) and line[k] not in ";:":
                k += 1
            pval = line[j:k]
            j = k
        params[pname] = pval
        i = j
    if line[i:i + 1] != ":":
        return None
    return name, params, line[i + 1:]


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


# ---- dates and zones ----

def _zone(name: str, fallback: ZoneInfo) -> tuple[ZoneInfo, bool]:
    name = name.strip()
    candidates = [WINDOWS_ZONES.get(name, name)]
    parts = name.strip("/").split("/")
    if len(parts) > 2:
        candidates.append("/".join(parts[-2:]))
    for cand in candidates:
        try:
            return ZoneInfo(cand), False
        except Exception:
            continue
    return fallback, True


def _parse_value(value: str, params: dict[str, str], home: ZoneInfo) -> tuple[date | datetime, tzinfo, bool] | None:
    """A DATE or DATE-TIME value as (date or aware datetime, its zone, zone_guessed). None if it is not one."""
    value = value.strip()
    try:
        if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
            return datetime.strptime(value, "%Y%m%d").date(), home, False
        if re.fullmatch(r"\d{8}T\d{6}Z", value):
            return datetime.strptime(value[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc), timezone.utc, False
        if re.fullmatch(r"\d{8}T\d{6}", value):
            naive = datetime.strptime(value, "%Y%m%dT%H%M%S")
            if "TZID" in params:
                tz, guessed = _zone(params["TZID"], home)
                return naive.replace(tzinfo=tz), tz, guessed
            return naive.replace(tzinfo=home), home, False
    except ValueError:
        return None
    return None


def _parse_duration(value: str) -> timedelta | None:
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip().upper())
    if not m or not any(m.group(i) for i in range(2, 7)):
        return None
    w, d, h, mi, s = (int(m.group(i) or 0) for i in range(2, 7))
    delta = timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)
    return -delta if m.group(1) == "-" else delta


# ---- repeat rules ----

_DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
_SUPPORTED_PARTS = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}


class _Unsupported(Exception):
    pass


class _TooMany(Exception):
    pass


@dataclass
class _Rule:
    freq: str
    interval: int
    count: int | None
    until: str | None
    byday: list[tuple[int, int]]
    bymonthday: list[int]
    bymonth: list[int]
    wkst: int


def _ints(text: str, hi: int) -> list[int]:
    out = []
    for piece in text.split(","):
        n = int(piece)
        if n == 0 or abs(n) > hi:
            raise ValueError
        out.append(n)
    return out


def _parse_rule(text: str) -> _Rule:
    parts: dict[str, str] = {}
    for piece in text.split(";"):
        if not piece:
            continue
        key, sep, val = piece.partition("=")
        if not sep:
            raise _Unsupported
        parts[key.upper()] = val
    if not set(parts) <= _SUPPORTED_PARTS or parts.get("FREQ", "").upper() not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        raise _Unsupported
    try:
        interval = int(parts.get("INTERVAL", "1"))
        count = int(parts["COUNT"]) if "COUNT" in parts else None
        if interval < 1 or (count is not None and count < 1):
            raise ValueError
        byday = []
        if parts.get("BYDAY"):
            for piece in parts["BYDAY"].upper().split(","):
                m = re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", piece.strip())
                if not m:
                    raise ValueError
                byday.append((int(m.group(1) or 0), _DAYS.index(m.group(2))))
        bymonthday = _ints(parts["BYMONTHDAY"], 31) if parts.get("BYMONTHDAY") else []
        bymonth = _ints(parts["BYMONTH"], 12) if parts.get("BYMONTH") else []
        if any(n < 0 for n in bymonth):
            raise ValueError
        wkst = _DAYS.index(parts.get("WKST", "MO").upper())
    except (ValueError, KeyError):
        raise _Unsupported from None
    freq = parts["FREQ"].upper()
    if freq in ("DAILY", "WEEKLY") and any(o for o, _ in byday):
        raise _Unsupported
    return _Rule(freq, interval, count, parts.get("UNTIL"), byday, bymonthday, bymonth, wkst)


def _byday_match(d: date, byday: list[tuple[int, int]], month_len: int) -> bool:
    for ordinal, wd in byday:
        if d.weekday() != wd:
            continue
        if ordinal == 0 or ordinal in ((d.day - 1) // 7 + 1, -((month_len - d.day) // 7 + 1)):
            return True
    return False


def _nth(same: list[date], ordinal: int) -> list[date]:
    if ordinal == 0:
        return same
    idx = ordinal - 1 if ordinal > 0 else ordinal
    return [same[idx]] if -len(same) <= idx < len(same) else []


def _month_days(y: int, m: int, rule: _Rule, default_day: int) -> list[date]:
    n = _cal.monthrange(y, m)[1]
    if rule.bymonthday:
        days = {d if d > 0 else n + 1 + d for d in rule.bymonthday}
        days = {d for d in days if 1 <= d <= n}
        if rule.byday:
            days = {d for d in days if _byday_match(date(y, m, d), rule.byday, n)}
        return [date(y, m, d) for d in sorted(days)]
    if rule.byday:
        found: set[date] = set()
        for ordinal, wd in rule.byday:
            same = [date(y, m, d) for d in range(1, n + 1) if date(y, m, d).weekday() == wd]
            found.update(_nth(same, ordinal))
        return sorted(found)
    return [date(y, m, default_day)] if default_day <= n else []


def _in_monthdays(d: date, monthdays: list[int]) -> bool:
    n = _cal.monthrange(d.year, d.month)[1]
    return d.day in monthdays or (d.day - n - 1) in monthdays


def _expand(rule: _Rule, start: datetime, horizon: date) -> Iterator[datetime]:
    """Naive wall-clock occurrences of a rule, in order, until a period starts after `horizon`."""
    t = start.time()
    d0 = start.date()
    weekdays = {wd for _, wd in rule.byday}
    i = 0
    while True:
        if i >= _MAX_CANDIDATES:
            raise _Unsupported
        try:
            if rule.freq == "DAILY":
                period_start = d0 + timedelta(days=i * rule.interval)
                days = [period_start]
            elif rule.freq == "WEEKLY":
                period_start = d0 - timedelta(days=(d0.weekday() - rule.wkst) % 7) + timedelta(weeks=i * rule.interval)
                wds = sorted(weekdays or {d0.weekday()}, key=lambda w: (w - rule.wkst) % 7)
                days = [period_start + timedelta(days=(w - rule.wkst) % 7) for w in wds]
            elif rule.freq == "MONTHLY":
                y, m0 = divmod(d0.year * 12 + d0.month - 1 + i * rule.interval, 12)
                period_start = date(y, m0 + 1, 1)
                days = _month_days(y, m0 + 1, rule, d0.day)
            else:
                y = d0.year + i * rule.interval
                period_start = date(y, 1, 1)
                days = []
                if rule.byday and not rule.bymonth and not rule.bymonthday:
                    every = [period_start + timedelta(days=n) for n in range(366 if _cal.isleap(y) else 365)]
                    for ordinal, wd in rule.byday:
                        days += _nth([d for d in every if d.weekday() == wd], ordinal)
                    days.sort()
                else:
                    months = rule.bymonth or (list(range(1, 13)) if rule.bymonthday else [d0.month])
                    for m in sorted(months):
                        days += _month_days(y, m, rule, d0.day)
        except (ValueError, OverflowError):
            return
        if period_start > horizon:
            return
        i += 1
        for d in days:
            if d < d0:
                continue
            if rule.freq in ("DAILY", "WEEKLY"):
                if rule.bymonth and d.month not in rule.bymonth:
                    continue
                if rule.bymonthday and not _in_monthdays(d, rule.bymonthday):
                    continue
                if rule.freq == "DAILY" and weekdays and d.weekday() not in weekdays:
                    continue
            elif rule.freq == "MONTHLY" and rule.bymonth and d.month not in rule.bymonth:
                continue
            yield datetime.combine(d, t)


# ---- events ----

@dataclass
class _Raw:
    props: dict[str, list[tuple[dict[str, str], str]]]

    def first(self, name: str) -> tuple[dict[str, str], str] | None:
        got = self.props.get(name)
        return got[0] if got else None

    def text(self, name: str) -> str:
        got = self.first(name)
        return _unescape(got[1]) if got else ""


def _raw_events(text: str) -> list[_Raw]:
    events: list[_Raw] = []
    current: _Raw | None = None
    depth = 0
    for line in _unfold(text):
        parsed = _parse_line(line)
        if parsed is None:
            continue
        name, params, value = parsed
        if name == "BEGIN":
            if current is not None:
                depth += 1
            elif value.strip().upper() == "VEVENT":
                current = _Raw({})
        elif name == "END":
            if current is not None:
                if depth:
                    depth -= 1
                else:
                    events.append(current)
                    current = None
        elif current is not None and depth == 0:
            current.props.setdefault(name, []).append((params, value))
    return events


def _person(params: dict[str, str]) -> str:
    return " ".join(_unescape(params.get("CN", "")).split())


def _key(value: date | datetime):
    return value if not isinstance(value, datetime) else value.astimezone(timezone.utc)


def events_between(ics_bytes: bytes, start: datetime, end: datetime, zone: ZoneInfo | str) -> list[Event]:
    """The events overlapping [start, end), sorted by start; repeats expanded; times in `zone`."""
    if len(ics_bytes) > MAX_BYTES:
        raise IcsError("The calendar is larger than 10 MB, which is more than Midstory reads; use a smaller calendar.")
    home = ZoneInfo(zone) if isinstance(zone, str) else zone
    start = start if start.tzinfo else start.replace(tzinfo=home)
    end = end if end.tzinfo else end.replace(tzinfo=home)
    raws = _raw_events(ics_bytes.decode("utf-8-sig", errors="replace"))

    overrides: dict[str, set] = {}
    for raw in raws:
        rid = raw.first("RECURRENCE-ID")
        parsed = _parse_value(rid[1], rid[0], home) if rid else None
        if parsed:
            overrides.setdefault(raw.text("UID"), set()).add(_key(parsed[0]))

    out: list[Event] = []
    for raw in raws:
        if raw.text("STATUS").strip().upper() == "CANCELLED":
            continue
        try:
            _emit(raw, start, end, home, overrides, out)
        except _TooMany:
            raise IcsError(
                f"The calendar has more than {MAX_OCCURRENCES:,} events in the window asked for; use a shorter window."
            ) from None
    out.sort(key=lambda e: (e.start, not e.all_day, e.summary))
    return out


def _emit(raw: _Raw, w_start: datetime, w_end: datetime, home: ZoneInfo, overrides: dict[str, set], out: list[Event]) -> None:
    ds = raw.first("DTSTART")
    parsed = _parse_value(ds[1], ds[0], home) if ds else None
    if not parsed:
        return
    dtstart, tz, guessed = parsed
    all_day = not isinstance(dtstart, datetime)

    length: timedelta | None = None
    de, dur = raw.first("DTEND"), raw.first("DURATION")
    pe = _parse_value(de[1], de[0], home) if de else None
    if pe and isinstance(pe[0], datetime) != all_day:
        length = pe[0] - dtstart if all_day else pe[0].astimezone(timezone.utc) - dtstart.astimezone(timezone.utc)
        guessed = guessed or pe[2]
    if length is None and dur:
        length = _parse_duration(dur[1])
    if length is None or length < timedelta(0):
        length = timedelta(days=1) if all_day else timedelta(0)

    wall0 = datetime.combine(dtstart, time()) if all_day else dtstart.replace(tzinfo=None)
    uid = raw.text("UID")
    is_override = raw.first("RECURRENCE-ID") is not None
    replaced = overrides.get(uid, set()) if (uid and not is_override) else set()
    horizon = w_end.astimezone(tz).date() + timedelta(days=2)

    occurrences = [wall0]
    unsupported = False
    excluded: set = set()
    rr = raw.first("RRULE")
    if rr and not is_override:
        try:
            rule = _parse_rule(rr[1])
            until = None
            if rule.until:
                pu = _parse_value(rule.until, {}, tz)  # type: ignore[arg-type]
                if pu is None:
                    raise _Unsupported
                until = pu[0]
                if not isinstance(until, datetime):
                    until = datetime.combine(until, time(23, 59, 59)).replace(tzinfo=tz)
            occurrences = []
            for wall in _expand(rule, wall0, horizon):
                if until is not None and wall.replace(tzinfo=tz) > until:
                    break
                occurrences.append(wall)
                if rule.count is not None and len(occurrences) >= rule.count:
                    break
        except _Unsupported:
            unsupported = True
            occurrences = [wall0]
    if not unsupported and not is_override:
        for params, value in raw.props.get("RDATE", []):
            for piece in value.split(","):
                pv = _parse_value(piece, params, home)
                if pv is not None:
                    v = pv[0]
                    wall = v.astimezone(tz).replace(tzinfo=None) if isinstance(v, datetime) else datetime.combine(v, time())
                    occurrences.append(wall)
        for params, value in raw.props.get("EXDATE", []):
            for piece in value.split(","):
                pv = _parse_value(piece, params, home)
                if pv is not None:
                    excluded.add(_key(pv[0]))
        occurrences = sorted(set(occurrences))

    organizer = raw.first("ORGANIZER")
    for wall in occurrences:
        if all_day:
            key = wall.date()
            s = wall.replace(tzinfo=home)
            e = s + length
        else:
            aware = wall.replace(tzinfo=tz)
            key = aware.astimezone(timezone.utc)
            s = aware.astimezone(home)
            e = (key + length).astimezone(home)
        if key in excluded or key in replaced:
            continue
        if not (s < w_end and (e > w_start or s >= w_start)):
            continue
        if len(out) >= MAX_OCCURRENCES:
            raise _TooMany
        out.append(Event(
            uid=uid,
            summary=" ".join(raw.text("SUMMARY").split()),
            start=s,
            end=e,
            all_day=all_day,
            location=" ".join(raw.text("LOCATION").split()),
            description=raw.text("DESCRIPTION").strip(),
            organizer=_person(organizer[0]) if organizer else "",
            attendees=tuple(n for n in (_person(p) for p, _ in raw.props.get("ATTENDEE", [])) if n),
            zone_guessed=guessed,
            rule_unsupported=unsupported,
        ))
