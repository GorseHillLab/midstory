"""`midstory report`: useful facts in, no private string out. Invented data, temporary folders, no network, no real claude."""

import json
import socket
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from midstory import asks, homegit, report
from midstory.agents import CLAUDE_FLAGS
from midstory.cli import main
from midstory.cli import setup as setup_cli

CAL = "https://calendar.example.com/ical/zx81-private-feed-token/basic.ics"
TOPIC = "https://ntfy.example.com/pat-example-topic-zq7"
EMAIL = "pat.example@example.com"
HOSTNAME = "pats-laptop-7"
IP = "192.0.2.44"
IP6 = "2001:db8::1f"
TITLE = "Quarterly Plan for Pat Example"
FOLDER = "Clients of Pat"
ASK_TITLE = "Reply to Pat Example about the budget"
NOTE_BODY = "Pat Example said the secret launch is in March."
ICS_TEXT = "SUMMARY:Secret offsite with Example Corp"
TRANSCRIPT = "we discussed the confidential merger"

SECRETS = [CAL, "zx81-private-feed-token", "ntfy.example.com", "pat-example-topic-zq7", EMAIL, "pat.example", HOSTNAME, IP, IP6,
           TITLE, FOLDER, ASK_TITLE, "Pat Example", NOTE_BODY, ICS_TEXT, TRANSCRIPT, "patuser", "pat-user",
           "/opt/elsewhere", "Documents", "abcdef0123456789abcdef", "Quarterly Plan", "launch is in March"]

CUSTOM = """schema = "midstory.module/1"

[module]
id = "pats-secret-project"
name = "Pats Secret Project"
version = "0.1.0"
kernel = ">=0.0,<0.2"
summary = "A private module."

[writes]
"Secret" = ["create"]

[[jobs]]
id = "nightly"
schedule = "02:00"
prompt = "prompts/p.md"
inputs = ["notes:Secret"]
model = "small"
max_minutes = 5
max_usd = 0.10
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    user = tmp_path / "pat-user"
    user.mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    git = Path(homegit.git_path() or "")
    if git.name:
        (bindir / "git").symlink_to(git)
    claude = bindir / "claude"
    help_text = "Usage: claude\n" + "\n".join(f"  {f}  x" for f in CLAUDE_FLAGS)
    claude.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "if '--version' in sys.argv: print('2.3.4 (Claude Code)'); sys.exit(0)\n"
        f"print({help_text!r})\n"
    )
    claude.chmod(0o755)
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USER", "patuser")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(socket, "gethostname", lambda: HOSTNAME)
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: [])
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return tmp_path


def seeded(env, capsys):
    notes = env / "pat-user" / "Notes"
    (notes / FOLDER).mkdir(parents=True)
    (notes / FOLDER / f"{TITLE}.md").write_text(NOTE_BODY + "\n")
    home = env / "pat-user" / "midstory-home"
    assert main(["init", str(home), "--vault", str(notes), "--zone", "UTC"]) == 0
    capsys.readouterr()
    (home / "secrets").mkdir(exist_ok=True)
    (home / "secrets" / "calendar.urls").write_text(CAL + "\n")
    (home / "secrets" / "ntfy.url").write_text(TOPIC + "\n")
    (home / "state").mkdir(exist_ok=True)
    (home / "state" / "ics-cache.ics").write_text(ICS_TEXT + "\n")
    (home / "transcripts-inbox").mkdir()
    (home / "transcripts-inbox" / "meeting.txt").write_text(TRANSCRIPT + "\n")
    now = datetime.now(timezone.utc)
    asks.raise_ask(home, module="meeting-notes", title=ASK_TITLE, body=f"Body mentions {EMAIL} and {NOTE_BODY}",
                   options=[asks.Option("yes", "Yes"), asks.Option("no", "No", True)], dedupe_key="a1", now=now)
    asks.add_card(home, module="meeting-notes", title="A card " + TITLE, body="b", dedupe_key="a2", now=now)
    # Run records: allowed fields plus a reason full of secrets.
    for n, status in enumerate(["ok", "failed", "blocked_privacy"], 1):
        rid = f"20261201T0{n}0000Z-0a1b2c3d"
        d = home / "runs" / rid
        d.mkdir(parents=True)
        (d / "record.json").write_text(json.dumps({
            "schema": "midstory.run/1", "run_id": rid, "job": "meeting-notes.daily", "status": status,
            "reason": f"Could not read {home}/x for {EMAIL} on {HOSTNAME} at {IP}: {TITLE}",
            "started": f"2026-12-01T0{n}:00:00+00:00", "finished": f"2026-12-01T0{n}:00:05+00:00",
            "duration_s": 5.25, "cost_usd": 0.0123, "staged": {"notes": 3, "calendar": 1, FOLDER: 9},
        }))
    logs = home / "logs"
    logs.mkdir(exist_ok=True)
    (logs / "tick.log").write_text(
        "\n".join([
            f"2026-12-01T01:00:00+00:00 sync failed: could not fetch {CAL} (OSError)",
            f"2026-12-01T01:01:00+00:00 notify failed: {TOPIC} refused for {EMAIL}",
            f"2026-12-01T01:02:00+00:00 reading {notes}/{FOLDER}/{TITLE}.md at {home}/runs/x from {HOSTNAME} {IP} {IP6}",
            '2026-12-01T01:03:00+00:00 step failed: "Pat Example" patuser /opt/elsewhere/else/file.txt ~/Documents/x',
            f"2026-12-01T01:04:00+00:00 token zx81-private-feed-token and abcdef0123456789abcdef and {TITLE}",
        ]) + "\n"
    )
    (logs / "lookout.log").write_text("\n".join(f"line {i} ok" for i in range(200)) + "\n")
    return home, notes


def test_report_has_the_facts_and_none_of_the_secrets(env, capsys):
    home, notes = seeded(env, capsys)
    assert main(["report", "--home", str(home)]) == 0
    out = capsys.readouterr().out
    path = Path(out.split("Report written to: ", 1)[1].splitlines()[0])
    assert path.parent == home / "logs" and path.name.startswith("midstory-report-")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    text = path.read_text()
    for secret in SECRETS:
        assert secret not in text, secret
    for p in (str(env), str(home), str(notes)):
        assert p not in text
    assert "/Users/" not in text and "/home/" not in text
    # What the reader needs is there.
    assert text.startswith("MIDSTORY PROBLEM REPORT\nLeft out on purpose:")
    assert "read this file through before you send it" in text
    assert "Claude Code: 2.3.4" in text
    assert "Midstory: 0.1.1" in text and "Python: 3." in text and "OS: " in text
    assert "Backend: " in text and "Timers: " in text and "Lookout service: " in text
    assert "ok: Python 3." in text and "<home>" in text
    assert "Job meeting-notes.daily: state shadow, schedule " in text
    assert "failed  5.2s  $0.0123, error kind failed" in text or "failed  5.3s  $0.0123, error kind failed" in text
    assert "error kind blocked_privacy" in text
    assert "Questions: 4" in text and "Cards: 1" in text  # init brings three module-approval questions
    assert "notes: 9" in text and "calendar: 3" in text and "transcripts: 0" in text
    for stand_in in ("<link>", "<email>", "<ip>", "<path>", "<token>"):
        assert stand_in in text
    assert "sync failed" in text and "notify failed" in text  # the useful part of a log line stays
    assert "holds none of your notes" in out


def test_logs_are_cut_to_the_last_fifty_lines(env, capsys):
    home, _ = seeded(env, capsys)
    text = report.build(home)
    assert "line 199 ok" in text and "line 150 ok" in text and "line 149 ok" not in text


def test_only_ten_runs_per_job(env, capsys):
    home, _ = seeded(env, capsys)
    for n in range(20):
        d = home / "runs" / f"20261202T00{n:02d}00Z-0a1b2c3d"
        d.mkdir(parents=True)
        (d / "record.json").write_text(json.dumps({
            "job": "meeting-notes.daily", "status": "ok", "started": f"2026-12-02T00:{n:02d}:00+00:00",
            "duration_s": 1, "cost_usd": 0, "staged": {},
        }))
    text = report.build(home)
    assert text.count("  ok  1.0s") == 10


def test_other_peoples_modules_are_not_named(env, capsys):
    home, _ = seeded(env, capsys)
    mod = home / "modules" / "pats-secret-project"
    (mod / "prompts").mkdir(parents=True)
    (mod / "module.toml").write_text(CUSTOM)
    (mod / "prompts" / "p.md").write_text("Do the thing.\n")
    text = report.build(home)
    assert "pats-secret-project" not in text and "Pats Secret Project" not in text
    assert "custom-module-1" in text and "Module commitments" in text


def test_out_file_and_no_overwrite(env, capsys):
    home, _ = seeded(env, capsys)
    target = env / "report.txt"
    assert main(["report", "--home", str(home), "--out", str(target)]) == 0
    assert target.is_file() and str(target) in capsys.readouterr().out
    assert main(["report", "--home", str(home), "--out", str(target)]) == 1
    assert "already exists" in capsys.readouterr().err


def test_a_missing_home_still_gives_a_report(env):
    gone = env / "no-such-home"
    text = report.build(gone, doctor_lines=[(False, f"There is no Midstory home at {gone}; make one.", None)])
    assert "PROBLEM: There is no Midstory home at <home>" in text
    assert "The home could not be opened" in text and str(env) not in text


def test_feed_folders_with_spaces_and_quoted_transcript_names_do_not_reach_the_report(env, capsys):
    home, notes = seeded(env, capsys)
    audio = env / "pat-user" / "Documents" / "Calls with Example Corp"
    audio.mkdir(parents=True)
    (home / "state" / "sources.json").write_text(json.dumps({"audio_folder": str(audio)}))
    transcript = "2026-12-01 1400 Acquisition of Example Corp with Sam Sample wispr-1a2b3c4d.txt"
    with open(home / "logs" / "scheduler.log", "w") as fh:
        fh.write(f"2026-12-01T01:05:00+00:00 transcripts failed: OSError [Errno 13] '{home}/feeds/transcripts/{transcript}'\n")
    doctor = [(True, f"Audio files in {audio} are being turned into text.", None),
              (True, f"Audio files in ~/Documents/Calls with Example Corp are ready.", None)]
    text = report.build(home, doctor_lines=doctor)
    for leak in ("Calls with Example Corp", "Acquisition", "Sam Sample", "Example Corp", "1a2b3c4d", "Documents"):
        assert leak not in text, leak


@pytest.mark.parametrize("raw,gone", [
    ("see https://example.org/a?b=c now", "example.org"),
    ("mail bob@example.net please", "bob@example.net"),
    ("host 198.51.100.7 down", "198.51.100.7"),
    ("addr fe80::1ff:fe23:4567:890a", "fe80"),
    ("file /var/lib/thing/x.db gone", "/var/lib"),
    ("file ~/Notes/x.md gone", "Notes"),
    ("open Notes/Private Thing.md failed", "Private Thing"),
    ("server nas-example.internal timed out", "nas-example.internal"),
    ('said "Pat Example" twice', "Pat Example"),
    ("failed on 'Pat Example 1400 call.txt' twice", "Pat Example"),
])
def test_patterns(raw, gone):
    assert gone not in report.Scrubber().scrub(raw, quoted=True)


def test_patterns_keep_useful_text():
    line = ("2026-12-01T01:00:00+00:00 run 20261201T010000Z-0a1b2c3d of meeting-notes.daily took 12:30:45 "
            "(python 3.11.2) see logs/tick.log and claude.com")
    assert report.Scrubber().scrub(line) == line
