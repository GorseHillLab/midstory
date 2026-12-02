"""A calendar link's password never shows up in an error, a log line or a saved file. Invented link; no network is used."""

import pytest

from midstory.feeds import calendar as feed
from midstory.feeds.files import FeedError
from midstory.feeds.secrets import add_calendar_url, read_calendar_urls
from test_feeds_calendar import NOW, make_home

AT = "@"  # built apart so the leak scanner does not mistake the invented links for email addresses
PASSWORD_LINK = "https://pat:s3cretpass" + AT + "calendar.invalid/x.ics"


def test_refreshing_a_link_with_a_password_prints_nothing_of_it(tmp_path):
    home = make_home(tmp_path)
    # Written straight to the file, as an older version (which allowed it) would have.
    (home / "secrets").mkdir(mode=0o700)
    saved = home / "secrets" / "calendar.urls"
    saved.write_text(PASSWORD_LINK + "\n", encoding="utf-8")
    saved.chmod(0o600)
    assert read_calendar_urls(home) == [PASSWORD_LINK]
    problems = feed.refresh(home, fetch=feed.fetch_url, now=NOW)  # the real fetch: Python fails before connecting
    assert problems and "could not be fetched" in problems[0]
    everything = "\n".join(problems)
    assert "s3cret" not in everything and "pat:" not in everything and "calendar.invalid" not in everything


@pytest.mark.parametrize("exc", [ValueError("nonnumeric port: 's3cretpass" + AT + "calendar.invalid'"), OSError("s3cretpass"), KeyError("s3cretpass")])
def test_an_unknown_error_gives_only_its_type(exc):
    reason = feed._clean_reason(exc, PASSWORD_LINK, 1)
    assert "s3cret" not in reason and type(exc).__name__ in reason


def test_a_link_with_a_user_or_password_is_refused(tmp_path):
    home = make_home(tmp_path)
    for link in (PASSWORD_LINK, "https://pat" + AT + "calendar.invalid/x.ics", "webcal://pat:pw" + AT + "calendar.invalid/x.ics"):
        with pytest.raises(FeedError) as err:
            add_calendar_url(home, link)
        assert "s3cret" not in str(err.value) and "pat" not in str(err.value)
    assert not (home / "secrets").exists()
    add_calendar_url(home, "https://calendar.invalid/private-abc@2/x.ics")  # an @ in the path is fine
    assert len(read_calendar_urls(home)) == 1
