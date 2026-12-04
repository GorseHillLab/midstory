"""Claude Code signs out in the middle of a week of unattended ticks (and, in a short second case, hits its usage limit).

The home is made as in `test_week_unattended.py` with a fake `claude` that, while a marker file exists, answers the way Claude Code
does when it is signed out (an error on stderr, exit 1), and otherwise replays the demo's recorded answers. Ticks three hours apart on fake
time, temporary folders, no network. Invented data only.
"""

import json
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from midstory import asks, homegit, scheduler, status
from midstory.cli import background, main
from midstory.cli.common import open_home
from test_first_hour import snapshot, write_fake_claude
from test_week_unattended import ROOT, run_records

DEMO = ROOT / "demo"
ZONE = ZoneInfo("America/New_York")
UTC = timezone.utc
STEP = timedelta(hours=3)

pytestmark = pytest.mark.skipif(homegit.git_path() is None, reason="git is not installed")

# Monday 5 Oct 2026 (no clock change in these weeks). Signed out from Tuesday 06:00 to Thursday 12:00; the last tick is Saturday 17 Oct.
START = datetime(2026, 10, 5, 0, 0, tzinfo=ZONE)
OUT_FROM = datetime(2026, 10, 6, 6, 0, tzinfo=ZONE)
OUT_TO = datetime(2026, 10, 8, 12, 0, tzinfo=ZONE)
END = datetime(2026, 10, 17, 21, 0, tzinfo=ZONE)

SIGNED_OUT = "Invalid API key \u00b7 Please run /login"
LIMIT = "Claude AI usage limit reached|1770000000"


def wrap_fake_claude(bindir: Path, marker: Path) -> None:
    """`claude` fails with the text in `marker` (on stderr, exit 1) while that file exists; otherwise the demo fake answers."""
    write_fake_claude(bindir)
    (bindir / "claude").rename(bindir / "claude-works")
    script = bindir / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        f"marker, works = {str(marker)!r}, {str(bindir / 'claude-works')!r}\n"
        "if os.path.exists(marker) and not ('--version' in sys.argv or '--help' in sys.argv):\n"
        "    sys.stdin.read()\n"
        "    sys.stderr.write(open(marker).read() + '\\n')\n"
        "    sys.exit(1)\n"
        "os.execv(works, [works] + sys.argv[1:])\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def make_world(tmp_path, monkeypatch, capsys):
    user, midhome, notes, bindir = tmp_path / "user", tmp_path / "midstory-home", tmp_path / "Notes", tmp_path / "bin"
    for d in (user, bindir, tmp_path / "scratch"):
        d.mkdir()
    (tmp_path / "gitconfig").write_text("")
    (bindir / "git").symlink_to(homegit.git_path())
    marker = tmp_path / "claude-error.txt"
    wrap_fake_claude(bindir, marker)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "scratch"))
    for k, v in (("HOME", user), ("MIDSTORY_HOME", midhome), ("GIT_CONFIG_GLOBAL", tmp_path / "gitconfig"),
                 ("GIT_CONFIG_NOSYSTEM", "1"), ("PATH", bindir), ("TZ", "UTC")):
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    shutil.copytree(DEMO / "notes", notes)

    def run(*argv):
        code = main([str(a) for a in argv])
        out = capsys.readouterr()
        assert code == 0, out.out + out.err
        return out.out

    run("init", midhome, "--vault", notes, "--zone", "America/New_York")
    run("transcripts", "folder", DEMO / "feeds" / "transcripts")
    for short in re.findall(r"\[([0-9a-z]{6})\] .*?\(question\)", run("ask")):
        run("ask", "answer", short, "allow")
    home = open_home(midhome)
    return type("World", (), {"home": home, "path": midhome, "notes": notes, "marker": marker})


def status_text(w, now):
    return status.render_text(status.summary(w.path, background.job_states(w.home), now.astimezone(UTC)))


def week(w, capsys, outage, stops=(), end=END):
    """Tick every STEP from START to `end`; `outage` is (from, to, error text). Returns {time: status text} at the times in `stops`."""
    shown, t = {}, START
    while t <= end:
        w.marker.unlink(missing_ok=True)
        if outage[0] <= t < outage[1]:
            w.marker.write_text(outage[2])
        background.tick_once(w.home, t.astimezone(UTC), watch_stamp=False)
        if t in stops:
            shown[t] = status_text(w, t)
        t += STEP
    capsys.readouterr()
    return shown


def test_claude_signed_out_for_two_days(tmp_path, monkeypatch, capsys):
    w = make_world(tmp_path, monkeypatch, capsys)
    notes_before = snapshot(w.notes)
    mid = datetime(2026, 10, 7, 21, 0, tzinfo=ZONE)    # Wednesday evening, signed out since Tuesday
    quiet = datetime(2026, 10, 9, 21, 0, tzinfo=ZONE)  # Friday evening, signed in again and every job has run since
    shown = week(w, capsys, (OUT_FROM, OUT_TO, SIGNED_OUT), stops={mid, quiet})
    print("\nSTATUS WHILE SIGNED OUT:\n" + shown[mid])

    # ---- while signed out: the cause once, with the right next step
    text = shown[mid]
    assert text.count("Claude Code is not signed in") == 1, text
    assert "sign in" in text
    assert "look at its log" not in text and "Run it again" not in text, text
    assert re.search(r"^3 jobs could not run since .*: Claude Code is not signed in: run `claude` once and sign in\. "
                     r"They will run again at their next time\.$", text, re.M), text
    assert not re.search(r"^\S+ failed", text, re.M), "one line per job"
    log = w.path / "logs" / "tick.log"
    assert not (log.exists() and log.read_text().strip()), f"a failed run is not a tick failure: {log.read_text()}"
    assert snapshot(w.notes) == notes_before, "nothing is written to the notes"

    # ---- after sign-in: each job runs once per due slot, with no burst of catch-up runs; the status goes quiet
    records = run_records(w.path)
    out_to = OUT_TO.astimezone(UTC)
    specs = {j: scheduler.parse_spec(s) for j, s in background._defaults(w.home).items()}
    for job, spec in specs.items():
        mine = sorted((r for r in records if r["job"] == job), key=lambda r: r["started"])
        started = [datetime.fromisoformat(r["started"]) for r in mine]
        slots = [scheduler.latest_slot(spec, t, ZONE) for t in started]
        assert len(slots) == len(set(slots)), f"{job} ran twice for one slot"
        assert all(r["status"] == "failed" for r, t in zip(mine, started) if OUT_FROM.astimezone(UTC) <= t < out_to)
        assert all(r["status"] == "ok" for r, t in zip(mine, started) if t >= out_to), f"{job} failed after sign-in"
        # one run per slot after sign-in: the slots due in the outage are not made up in a burst
        in_out = [t for t in started if t >= out_to]
        assert len({s for s, t in zip(slots, started) if t >= out_to}) == len(in_out)
    assert "not signed in" not in shown[quiet], shown[quiet]
    final = status.summary(w.path, background.job_states(w.home), END.astimezone(UTC))
    assert not any(h.failing for h in final.jobs) and not final.problems and not final.critical
    assert len(asks.list_open(w.path, END.astimezone(UTC))) <= 3

    # ---- the clean-week offer waits for 7 clean days after the last failure, and comes once
    last_fail = {}
    for r in records:
        if r["status"] == "failed":
            last_fail[r["job"]] = max(last_fail.get(r["job"], datetime.min.replace(tzinfo=UTC)), datetime.fromisoformat(r["started"]))
    assert last_fail, "no run failed while signed out"
    offers = [json.loads(p.read_text()) for sub in ("open", "done") for p in (w.path / "asks" / sub).glob("*.json")]
    offers = [a for a in offers if str(a.get("dedupe_key", "")).startswith("offer:")]
    keys = [a["dedupe_key"] for a in offers]
    assert keys and len(keys) == len(set(keys)), f"offers: {keys}"
    for a in offers:
        job = a["dedupe_key"].split(":")[1]
        raised = datetime.fromisoformat(a["created"])
        assert raised - last_fail[job] >= timedelta(days=7), f"the offer for {job} came {raised - last_fail[job]} after its last failure"


def test_usage_limit_says_wait_for_the_reset(tmp_path, monkeypatch, capsys):
    w = make_world(tmp_path, monkeypatch, capsys)
    mid = datetime(2026, 10, 7, 21, 0, tzinfo=ZONE)
    shown = week(w, capsys, (OUT_FROM, OUT_TO, LIMIT), stops={mid}, end=mid)
    text = shown[mid]
    print("\nSTATUS WHILE AT THE LIMIT:\n" + text)
    assert text.count("usage limit") == 1, text
    assert "wait for it to reset" in text and "look at its log" not in text, text
