"""Calendar links file: modes, refusal messages and the link never appearing in text."""

import os
import stat

import pytest

from midstory.errors import MidstoryError
from midstory.feeds.files import FeedError
from midstory.feeds.secrets import add_calendar_url, read_calendar_urls

LINK = "https://calendar.example.com/private-abc123/basic.ics"


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def test_missing_file_means_no_links(tmp_path):
    assert read_calendar_urls(tmp_path) == []


def test_add_creates_private_folder_and_file(tmp_path):
    add_calendar_url(tmp_path, LINK)
    assert mode(tmp_path / "secrets") == 0o700
    assert mode(tmp_path / "secrets" / "calendar.urls") == 0o600
    assert read_calendar_urls(tmp_path) == [LINK]


def test_add_appends_once_and_keeps_comments(tmp_path):
    add_calendar_url(tmp_path, LINK)
    path = tmp_path / "secrets" / "calendar.urls"
    path.write_text("# mine\n" + LINK, encoding="utf-8")  # no trailing newline
    add_calendar_url(tmp_path, LINK)
    add_calendar_url(tmp_path, "webcal://calendar.example.com/second.ics")
    assert read_calendar_urls(tmp_path) == [LINK, "webcal://calendar.example.com/second.ics"]
    assert path.read_text().startswith("# mine\n")


def test_group_readable_file_refused_without_link(tmp_path):
    add_calendar_url(tmp_path, LINK)
    path = tmp_path / "secrets" / "calendar.urls"
    os.chmod(path, 0o640)
    with pytest.raises(FeedError) as err:
        read_calendar_urls(tmp_path)
    text = str(err.value)
    assert isinstance(err.value, MidstoryError)
    assert "chmod 600 secrets/calendar.urls" in text and LINK not in text and str(tmp_path) not in text
    os.chmod(path, 0o400)
    assert read_calendar_urls(tmp_path) == [LINK]


def test_symlink_refused(tmp_path):
    (tmp_path / "secrets").mkdir()
    real = tmp_path / "real.urls"
    real.write_text(LINK + "\n")
    os.chmod(real, 0o600)
    (tmp_path / "secrets" / "calendar.urls").symlink_to(real)
    with pytest.raises(FeedError, match="plain file") as err:
        read_calendar_urls(tmp_path)
    assert LINK not in str(err.value)


@pytest.mark.parametrize("bad", ["", "ftp://x.example.com/a", "https://a.example.com/x y", "not a link"])
def test_bad_link_rejected_without_echo(tmp_path, bad):
    with pytest.raises(FeedError) as err:
        add_calendar_url(tmp_path, bad)
    assert bad.strip() == "" or bad not in str(err.value)
