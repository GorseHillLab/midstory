"""The calendar feed: fake fetch only, tmp_path homes, invented people."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from midstory.feeds import calendar as feed
from midstory.feeds.files import FeedError
from midstory.feeds.secrets import add_calendar_url

LINK1 = "https://calendar.example.com/private-abc123/basic.ics"
LINK2 = "webcal://calendar.example.com/private-def456/other.ics"
NOW = datetime(2026, 1, 12, 8, 0, tzinfo=ZoneInfo("Europe/London"))


def make_home(tmp_path, zone="Europe/London"):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text(
        f'schema = "midstory.config/1"\n[notes]\nroot = "/tmp/example-notes"\n[time]\nzone = "{zone}"\n', encoding="utf-8")
    return home


def ics(*events):
    body = "".join(f"BEGIN:VEVENT\r\n{e.strip()}\r\nEND:VEVENT\r\n" for e in events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{body}END:VCALENDAR\r\n".encode()


MEETING = (
    "UID:m1\nDTSTART:20260112T090000Z\nDTEND:20260112T093000Z\nSUMMARY:Budget follow-up\nLOCATION:Room 2\n"
    "ORGANIZER;CN=Pat Example:mailto:pat@example.com\nATTENDEE;CN=Sam Sample:mailto:sam@example.com\n"
    "DESCRIPTION:Bring the Q1 numbers"
)
ALLDAY = "UID:d1\nDTSTART;VALUE=DATE:20260112\nSUMMARY:Offsite day"


def day_file(home, day):
    return home / "feeds" / "calendar" / f"{day}.md"


def test_writes_day_files(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    assert feed.refresh(home, fetch=lambda url: ics(MEETING, ALLDAY), now=NOW) == []
    text = day_file(home, "2026-01-12").read_text()
    assert text.splitlines()[0] == "# Monday, 2026-01-12"
    lines = text.splitlines()
    assert lines[2] == "- all day Offsite day"
    assert lines[3] == "- 09:00-09:30 Budget follow-up (Pat Example, Sam Sample) @ Room 2"
    assert lines[4] == "  Bring the Q1 numbers"
    assert "(no events)" in day_file(home, "2026-01-13").read_text()
    assert day_file(home, "2026-01-11").exists() and day_file(home, "2026-01-26").exists()
    assert not day_file(home, "2026-01-10").exists() and not day_file(home, "2026-01-27").exists()


def test_long_description_cut_with_marker(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    long = MEETING.replace("Bring the Q1 numbers", "word " * 200)
    feed.refresh(home, fetch=lambda url: ics(long), now=NOW)
    desc = day_file(home, "2026-01-12").read_text().splitlines()[3]
    assert desc.endswith("[...]") and len(desc) <= 2 + 500 + 6


def test_unchanged_not_rewritten_and_stale_removed(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    fetch = lambda url: ics(MEETING)  # noqa: E731
    feed.refresh(home, fetch=fetch, now=NOW)
    target = day_file(home, "2026-01-12")
    os.utime(target, (1_000_000, 1_000_000))
    feed.refresh(home, fetch=fetch, now=NOW)
    assert target.stat().st_mtime == 1_000_000
    stale = day_file(home, "2025-12-01")
    stale.write_text("old")
    keep = home / "feeds" / "calendar" / "notes.txt"
    keep.write_text("mine")
    feed.refresh(home, fetch=fetch, now=NOW)
    assert not stale.exists() and keep.exists()
    # moving the day forward drops the first day and adds a new one
    feed.refresh(home, fetch=fetch, now=datetime(2026, 1, 14, 8, 0, tzinfo=ZoneInfo("Europe/London")))
    assert not day_file(home, "2026-01-12").exists() and day_file(home, "2026-01-28").exists()
    assert not list((home / "feeds" / "calendar").glob(".tmp-*"))


def test_two_links_one_fails_link_never_shown(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    add_calendar_url(home, LINK2)
    seen = []

    def fetch(url):
        seen.append(url)
        if url == LINK2:
            raise OSError(f"cannot reach {url} right now")
        return ics(MEETING)

    result = feed.refresh(home, fetch=fetch, now=NOW)
    assert seen == [LINK1, LINK2]
    assert len(result) == 1 and result[0].startswith("calendar link 2 could not be fetched: ")
    everything = "\n".join(result) + "".join(p.read_text() for p in (home / "feeds" / "calendar").iterdir())
    assert "private-" not in everything and "example.com/private" not in everything
    assert "Budget follow-up" in day_file(home, "2026-01-12").read_text()


def test_all_links_fail_keeps_old_files(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    feed.refresh(home, fetch=lambda u: ics(MEETING), now=NOW)

    def boom(url):
        raise TimeoutError()

    result = feed.refresh(home, fetch=boom, now=NOW)
    assert result and "calendar link 1 could not be fetched" in result[0] and LINK1 not in result[0]
    assert "Budget follow-up" in day_file(home, "2026-01-12").read_text()


def test_bad_calendar_data_reported_without_link(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    add_calendar_url(home, LINK2)
    big = b"x" * (11 * 1024 * 1024)
    result = feed.refresh(home, fetch=lambda u: big if u == LINK2 else ics(MEETING), now=NOW)
    assert len(result) == 1 and result[0].startswith("calendar link 2 could not be read") and "10 MB" in result[0]


def test_same_event_in_two_links_listed_once(tmp_path):
    home = make_home(tmp_path)
    add_calendar_url(home, LINK1)
    add_calendar_url(home, LINK2)
    feed.refresh(home, fetch=lambda u: ics(MEETING), now=NOW)
    assert day_file(home, "2026-01-12").read_text().count("Budget follow-up") == 1


def test_no_links_and_unreadable_secrets(tmp_path):
    home = make_home(tmp_path)
    assert "No calendar links" in feed.refresh(home, fetch=lambda u: b"", now=NOW)[0]
    add_calendar_url(home, LINK1)
    os.chmod(home / "secrets" / "calendar.urls", 0o644)
    with pytest.raises(FeedError, match="chmod 600"):
        feed.refresh(home, fetch=lambda u: b"", now=NOW)


def test_event_in_home_zone_and_overnight(tmp_path):
    home = make_home(tmp_path, "America/New_York")
    add_calendar_url(home, LINK1)
    night = "UID:n\nDTSTART:20260113T020000Z\nDTEND:20260113T120000Z\nSUMMARY:Long one\nSTATUS:CONFIRMED"
    feed.refresh(home, fetch=lambda u: ics(night), now=NOW)
    assert "- 21:00-07:00(+1d) Long one" in day_file(home, "2026-01-12").read_text()
    assert "(continued) until 07:00 Long one" in day_file(home, "2026-01-13").read_text()


def test_fetch_url_refuses_non_https():
    with pytest.raises(FeedError):
        feed.fetch_url("http://calendar.example.com/a.ics")
