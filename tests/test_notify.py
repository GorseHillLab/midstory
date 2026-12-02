"""ntfy notifications: a fake `post`, temporary homes, no network."""

import os
import stat

import pytest

from midstory import notify
from midstory.status import Alert

URL = "https://ntfy.example.com/pat-example-topic-4f9c"


def alert(kind="needs_you", title="Two questions are waiting", body="Open the Lookout."):
    return Alert(kind=kind, key="k", title=title, body=body)


def test_save_and_read_with_private_modes(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    assert notify.read_topic_url(tmp_path) == URL
    assert stat.S_IMODE(os.stat(tmp_path / "secrets" / "ntfy.url").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "secrets").st_mode) == 0o700
    assert notify.read_topic_url(tmp_path / "nowhere") is None


def test_open_file_is_refused_without_the_url(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    os.chmod(tmp_path / "secrets" / "ntfy.url", 0o644)
    with pytest.raises(notify.NotifyError) as exc:
        notify.read_topic_url(tmp_path)
    assert URL not in str(exc.value) and "chmod 600" in str(exc.value)
    problems = notify.send_alerts(tmp_path, [alert()], post=lambda *a: pytest.fail("must not send"))
    assert problems and URL not in " ".join(problems)


def test_symlink_is_refused(tmp_path):
    (tmp_path / "secrets").mkdir()
    real = tmp_path / "real.txt"
    real.write_text(URL + "\n")
    os.chmod(real, 0o600)
    (tmp_path / "secrets" / "ntfy.url").symlink_to(real)
    with pytest.raises(notify.NotifyError):
        notify.read_topic_url(tmp_path)


@pytest.mark.parametrize("bad", ["http://ntfy.example.com/t", "ftp://x/y", "ntfy.example.com/t", "https://a b", "", "https://"])
def test_https_only(tmp_path, bad):
    with pytest.raises(notify.NotifyError) as exc:
        notify.save_topic_url(tmp_path, bad)
    assert "https://" in str(exc.value)
    assert not (tmp_path / "secrets" / "ntfy.url").exists()


def test_send_alerts_title_body_priority(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    sent = []
    problems = notify.send_alerts(
        tmp_path,
        [alert("critical", "Backup stopped", "No backup for 7 days."), alert("needs_you")],
        post=lambda url, title, body, priority: sent.append((url, title, body, priority)),
    )
    assert problems == []
    assert sent[0] == (URL, "Backup stopped", "No backup for 7 days.", "high")
    assert sent[1][3] == "default" and sent[1][1] == "Two questions are waiting"


def test_failed_send_has_no_url_and_does_not_stop_others(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    calls = []

    def post(url, title, body, priority):
        calls.append(title)
        if title == "First":
            raise RuntimeError(f"could not reach {url}")
        if title == "Second":
            raise notify.NotifyError(f"The service refused {url}.")

    problems = notify.send_alerts(tmp_path, [alert(title="First"), alert(title="Second"), alert(title="Third")], post=post)
    assert calls == ["First", "Second", "Third"] and len(problems) == 2
    assert URL not in " ".join(problems) and "ntfy.example.com" not in " ".join(problems)


def test_no_topic_means_nothing_sent(tmp_path):
    assert notify.send_alerts(tmp_path, [alert()], post=lambda *a: pytest.fail("must not send")) == []


def test_private_sends_only_a_count_or_a_look_never_the_text(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    sent = []
    alerts = [
        Alert("needs_you", "needs_you", "Pat Example's tax question", "Details about Example Corp.", 3),
        Alert("failing", "failing:a", "mail-triage has been failing for 7 hours", "Secret reason."),
        Alert("critical", "c", "A change to your notes was put back", "Notes/People/Pat Example.md"),
        Alert("failing", "failing:b", "another job", "more"),
    ]
    problems = notify.send_alerts(
        tmp_path, alerts, private=True, click="https://laptop.example.com/",
        post=lambda url, title, body, priority, click=None: sent.append((title, body, priority, click)),
    )
    assert problems == []
    assert sent == [
        ("Midstory", "3 questions waiting", "default", "https://laptop.example.com/"),
        ("Midstory", "Midstory needs a look", "high", "https://laptop.example.com/"),
    ]
    assert "Example" not in repr(sent) and "Secret" not in repr(sent)


def test_private_one_question_is_singular(tmp_path):
    notify.save_topic_url(tmp_path, URL)
    sent = []
    notify.send_alerts(tmp_path, [Alert("needs_you", "n", "t", "b", 1)], private=True, post=lambda u, t, b, p, **k: sent.append((b, k)))
    assert sent == [("1 question waiting", {})]


def test_private_failure_message_has_no_alert_text_or_url(tmp_path):
    notify.save_topic_url(tmp_path, URL)

    def boom(url, *a, **k):
        raise notify.NotifyError(f"refused {url}")

    problems = notify.send_alerts(tmp_path, [alert(title="Pat Example secret")], private=True, post=boom)
    assert problems and URL not in " ".join(problems) and "secret" not in " ".join(problems)


def test_post_url_adds_a_click_header_only_when_given(monkeypatch):
    seen = []

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def open(self, request, timeout=None):
            seen.append(dict(request.header_items()))
            return Resp()

    monkeypatch.setattr(notify.urllib.request, "build_opener", lambda *a: Opener())
    notify.post_url(URL, "Midstory", "1 question waiting", "default", "https://laptop.example.com/")
    notify.post_url(URL, "Midstory", "1 question waiting", "default")
    assert seen[0]["Click"] == "https://laptop.example.com/" and "Click" not in seen[1]
