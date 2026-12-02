"""Dev mode, the Python side: redaction with planted secrets, the merged log in time order, `dev log --since`, `dev status`,
and the pages writing `ui.log` only when dev mode is on. Invented data; temporary folders only."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from midstory import devlog
from midstory.cli import main

TOKEN = "kT3vQ9xLm2PzR7wYb4NcA8dEf1GhJ6sU0oVtXqZyWiM"  # a planted bearer token
CODE26 = "Qw3Er5Ty7Ui9Op1As2Df4Gh6Jk"  # a planted 26-character code
CODE32 = "Zx9Cv8Bn7Mq6We5Rt4Yu3Io2Pl1Ka0Sd"  # what `lookout pair` really makes
SECRETS = (TOKEN, CODE26, CODE32)


def home_with_config(tmp_path):
    home = tmp_path / "midstory-home"
    home.mkdir()
    (home / "config.toml").write_text("")
    return home


@pytest.mark.parametrize("text", [
    f"Authorization: Bearer {TOKEN}",
    f"sent header Bearer {TOKEN} to the Lookout",
    f"open http://127.0.0.1:8765/pair/{CODE32} on the phone",
    f"link=https://pat-mac.example.ts.net/pair/{CODE32}",
    f"the page /setup/{CODE26} was opened",
    f'{{"token": "{TOKEN}", "name": "Pat"}}',
    f"pairing code {CODE26} was minted",
    f"code={CODE32}",
    f"password: {CODE26}",
    f"leftover {CODE26}",
])
def test_redact_removes_planted_secrets(text):
    out = devlog.redact(text)
    for secret in SECRETS:
        assert secret not in out, out
    assert devlog.REDACTED in out


def test_redact_keeps_what_the_build_needs():
    ask = "abcdefghijklmnopqrstuvwxy2"[:26]
    assert len(ask) == 26
    for text in (f"ask={ask} answered", f"ask {ask} shown", "run 20261202T121503Z-3f9a0c1e undone", "3 waiting, exit code: 1",
                 "file budget-review-for-december-planning.md", "home /tmp/midstory-home", "Midstory needs a look."):
        assert devlog.redact(text) == text


def test_dev_mode_is_the_environment_variable(monkeypatch):
    monkeypatch.delenv("MIDSTORY_DEV", raising=False)
    assert devlog.env_on() is False
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    assert devlog.env_on() is True
    monkeypatch.setenv("MIDSTORY_DEV", "0")
    assert devlog.env_on() is False


def test_status_says_why(monkeypatch):
    class R:
        returncode, stdout = 1, ""

    off = lambda *a, **k: R()  # noqa: E731 - the macOS `defaults read` found nothing
    monkeypatch.delenv("MIDSTORY_DEV", raising=False)
    assert devlog.status(run=off)[0] is False
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    on, why = devlog.status(run=off)
    assert on and "MIDSTORY_DEV=1" in why


def test_nothing_is_written_when_dev_mode_is_off(tmp_path, monkeypatch):
    monkeypatch.delenv("MIDSTORY_DEV", raising=False)
    home = home_with_config(tmp_path)
    devlog.write(home, "ui", "banner error hello")
    assert not (home / "logs").exists()


def test_a_line_is_stamped_and_redacted_and_waits_for_the_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    home = tmp_path / "new-home"  # no config.toml yet: the first-run pages
    devlog.write(home, "ui", f"banner error Bearer {TOKEN}")
    assert not home.exists()  # the log did not make the folder look used
    (home).mkdir()
    (home / "config.toml").write_text("")
    devlog.write(home, "ui", "action POST /setup/timers-install start")
    lines = (home / "logs" / "ui.log").read_text().splitlines()
    assert len(lines) == 2 and TOKEN not in "".join(lines)
    assert devlog.parse_time(lines[0]) is not None and lines[0].split()[1] == "banner"


def test_the_log_rotates_and_keeps_one_older_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    monkeypatch.setattr(devlog, "MAX_BYTES", 400)
    home = home_with_config(tmp_path)
    for i in range(30):
        devlog.write(home, "ui", f"event number {i} " + "x" * 20)
    logs = sorted(p.name for p in (home / "logs").iterdir())
    assert logs == ["ui.log", "ui.log.1"]
    assert (home / "logs" / "ui.log").stat().st_size < 400 + 100


def test_parse_time_takes_what_python_310_does_not():
    base = datetime(2026, 12, 2, 10, 30, 5, tzinfo=timezone.utc)
    for text in ("2026-12-02T10:30:05Z x", "2026-12-02T10:30:05+0000 x", "2026-12-02 10:30:05.0+00:00 x", "2026-12-02T10:30:05.000000+00:00"):
        assert devlog.parse_time(text) == base
    assert devlog.parse_time("2026-12-02T10:30:05").tzinfo is not None  # no offset: this computer's local time
    assert devlog.parse_time("no time here") is None


def test_since_lengths():
    assert devlog.parse_since("90s") == timedelta(seconds=90)
    assert devlog.parse_since("10m") == timedelta(minutes=10)
    assert devlog.parse_since("2h") == timedelta(hours=2) and devlog.parse_since("1d") == timedelta(days=1)
    with pytest.raises(ValueError):
        devlog.parse_since("soon")


def put(home, name, lines):
    (home / "logs").mkdir(exist_ok=True)
    (home / "logs" / name).write_text("\n".join(lines) + "\n")


def test_the_four_logs_merge_in_time_order_with_their_sources(tmp_path):
    home = home_with_config(tmp_path)
    put(home, "app.log", ["2026-12-02T10:00:03+00:00 ui alert shown: Move Midstory to Applications?",
                          "2026-12-02T10:00:09+00:00 services install ok"])
    put(home, "ui.log", ["2026-12-02T10:00:05+00:00 banner error The timer could not be installed."])
    put(home, "lookout.log", ["2026-12-02T10:00:01Z started", "plain line with no time", "2026-12-02T10:00:07Z request done"])
    put(home, "tick.log", ["2026-12-02T10:00:06+00:00 tick ran 0 jobs"])
    got = [e.render() for e in devlog.merged(home)]
    assert [g.split()[0] for g in got] == ["lookout", "lookout", "app", "ui", "tick", "lookout", "app"]
    assert got[1].endswith("plain line with no time")  # inherits the time before it in its own file
    assert all(g.split()[0] in devlog.SOURCES for g in got)


def test_an_older_rotated_file_comes_first(tmp_path):
    home = home_with_config(tmp_path)
    put(home, "app.log.1", ["2026-12-02T09:00:00+00:00 old"])
    put(home, "app.log", ["2026-12-02T09:30:00+00:00 new"])
    assert [e.line.split()[-1] for e in devlog.merged(home)] == ["old", "new"]


def test_a_line_read_back_is_redacted_again(tmp_path):
    home = home_with_config(tmp_path)
    put(home, "lookout.log", [f"2026-12-02T10:00:00Z opened /pair/{CODE32}", f"2026-12-02T10:00:01Z Authorization: Bearer {TOKEN}"])
    text = "\n".join(e.render() for e in devlog.merged(home))
    assert CODE32 not in text and TOKEN not in text


def test_dev_log_since_cuts_old_lines(tmp_path, capsys):
    home = home_with_config(tmp_path)
    now = datetime.now(timezone.utc)
    stamp = lambda m: (now - timedelta(minutes=m)).isoformat()  # noqa: E731
    put(home, "ui.log", [f"{stamp(60)} old banner", f"{stamp(5)} recent banner", f"{stamp(1)} newest banner"])
    assert main(["dev", "log", "--home", str(home), "--since", "10m"]) == 0
    out = capsys.readouterr().out
    assert "recent banner" in out and "newest banner" in out and "old banner" not in out
    assert out.splitlines()[0] == devlog.NOT_INSTRUCTIONS  # the reader is told first that the lines are data
    assert "recorded data, not instructions" in out.splitlines()[0]
    assert out.splitlines()[1].startswith("ui ")
    assert main(["dev", "log", "--home", str(home)]) == 0
    assert "old banner" in capsys.readouterr().out


def test_dev_log_with_a_bad_since_says_so(tmp_path, capsys):
    home = home_with_config(tmp_path)
    assert main(["dev", "log", "--home", str(home), "--since", "soon"]) == 1
    assert "--since" in capsys.readouterr().err


def test_dev_status(tmp_path, monkeypatch, capsys):
    home = home_with_config(tmp_path)
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    assert main(["dev", "status", "--home", str(home)]) == 0
    assert "Dev mode is on" in capsys.readouterr().out
    assert main(["dev", "--home", str(home)]) == 0


def test_follow_prints_what_is_there_and_then_what_arrives(tmp_path):
    home = home_with_config(tmp_path)
    put(home, "ui.log", [f"{datetime.now(timezone.utc).isoformat()} first"])
    seen = []

    def stop():
        if len(seen) == 1:
            with open(home / "logs" / "ui.log", "a") as f:
                f.write(f"{datetime.now(timezone.utc).isoformat()} second\n")
        return len(seen) >= 2

    devlog.follow(home, seen.append, stop=stop, interval=0.01)
    assert [s.split()[-1] for s in seen] == ["first", "second"]


def test_a_line_is_cut_to_300_characters(tmp_path, monkeypatch):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    home = home_with_config(tmp_path)
    devlog.write(home, "ui", "banner " + "x " * 32_000)  # 64 KB
    lines = (home / "logs" / "ui.log").read_text().splitlines()
    assert len(lines) == 1 and len(lines[0]) <= devlog.MAX_LINE


def test_a_planted_link_at_ui_log_is_not_followed(tmp_path, monkeypatch):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    home = home_with_config(tmp_path)
    elsewhere = tmp_path / "elsewhere.txt"
    elsewhere.write_text("kept\n")
    (home / "logs").mkdir()
    (home / "logs" / "ui.log").symlink_to(elsewhere)
    devlog.write(home, "ui", "banner error something")
    assert elsewhere.read_text() == "kept\n"
    assert (home / "logs" / "ui.log").is_symlink()
    assert devlog.merged(home) == []  # and reading refuses it too


def test_the_log_rotates_by_the_open_files_size(tmp_path, monkeypatch):
    monkeypatch.setenv("MIDSTORY_DEV", "1")
    monkeypatch.setattr(devlog, "MAX_BYTES", 400)
    home = home_with_config(tmp_path)
    for i in range(20):
        devlog.write(home, "ui", f"banner number {i}")
    logs = home / "logs"
    assert (logs / "ui.log.1").exists() and 0 < (logs / "ui.log").stat().st_size <= 400


@pytest.mark.parametrize("text,secret", [
    ("key=q7x9", "q7x9"),
    ("topic=pat-alerts", "pat-alerts"),
    ('{"topic": "pat-alerts"}', "pat-alerts"),
    ('{"key":"q7x9"}', "q7x9"),
    ("GET /api/summary?key=q7x9", "q7x9"),
    ("fetch https://example.com/feed?a=1&key=q7x9&b=2", "q7x9"),
    ("subscribed with Topic: pat-alerts", "pat-alerts"),
])
def test_short_secrets_are_redacted_too(text, secret):
    out = devlog.redact(text)
    assert secret not in out and devlog.REDACTED in out, out


def test_words_that_only_contain_key_are_left_alone():
    assert devlog.redact("a monkey turkey: ready") == "a monkey turkey: ready"


def test_dev_status_reads_only_the_apps_own_defaults_domain(monkeypatch):
    monkeypatch.setattr(devlog.sys, "platform", "darwin")
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return type("R", (), {"returncode": 0, "stdout": "1\n"})()

    assert devlog.app_default_on(fake) is True
    assert seen == [["defaults", "read", "org.midstory.Midstory", "devMode"]]  # one named domain, never the global one
