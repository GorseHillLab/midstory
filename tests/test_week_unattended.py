"""A simulated week of Midstory left alone: 8 days of ticks, 15 minutes apart, across the clocks going back.

The home is made the way `docs/first-hour.md` makes it (`midstory init`, the three demo modules allowed, the demo transcripts as
a source, the demo notes as the notes) with a fake `claude` that replays the demo's recorded answers. Fake time only, temporary
folders, no network. Nobody answers anything; two gaps have no tick (the computer asleep one night, then shut for a whole day).
Invented data only.
"""

import json
import os
import re
import shutil
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from midstory import asks, homegit, scheduler, status
from midstory.cli import background, main
from midstory.cli.common import open_home
from test_first_hour import snapshot, write_fake_claude

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
ZONE = ZoneInfo("America/New_York")
UTC = timezone.utc
STEP = timedelta(minutes=15)

pytestmark = pytest.mark.skipif(homegit.git_path() is None, reason="git is not installed")

# Friday 30 Oct 2026 at midnight, New York, to the end of Saturday 7 Nov: the clocks go back on Sunday 1 Nov (a 25-hour day).
START = datetime(2026, 10, 30, 0, 0, tzinfo=ZONE)
END = datetime(2026, 11, 7, 23, 45, tzinfo=ZONE)
# The computer asleep from 23:00 on Monday 2 Nov to 09:00 (past the 07:15 slots), then shut from Wednesday 4 Nov 22:00 to
# Friday 6 Nov 08:00, which is the whole of Thursday 5 Nov.
GAPS = [(datetime(2026, 11, 2, 23, 0, tzinfo=ZONE), datetime(2026, 11, 3, 9, 0, tzinfo=ZONE)),
        (datetime(2026, 11, 4, 22, 0, tzinfo=ZONE), datetime(2026, 11, 6, 8, 0, tzinfo=ZONE))]

MAX_OPEN_ASKS = 3        # the three daily jobs each make one clean-week offer; nothing else should be waiting
MAX_FILES = 400          # files under the home after 8 days (a week measured 151)
MAX_BYTES = 1024 * 1024    # (a week measured about 250 KB)


def tick_times():
    t = START.astimezone(UTC)
    while t <= END.astimezone(UTC):
        if not any(a.astimezone(UTC) <= t < b.astimezone(UTC) for a, b in GAPS):
            yield t
        t += STEP


def footprint(home: Path):
    """(files, bytes, the top folder holding the most bytes and its size)."""
    sizes, files = Counter(), 0
    for dirpath, _, names in os.walk(home):
        for n in names:
            p = Path(dirpath) / n
            try:
                size = p.lstat().st_size
            except OSError:
                continue
            files += 1
            rel = p.relative_to(home).parts
            sizes[rel[0] if len(rel) > 1 else "(top level)"] += size
    top, top_size = (sizes.most_common(1) or [("(none)", 0)])[0]
    return files, sum(sizes.values()), top, top_size


def run_records(home: Path):
    out = []
    for p in (home / "runs").glob("*/record.json"):
        rec = json.loads(p.read_text())
        if not rec.get("dry_run"):
            out.append(rec)
    return out


def test_a_week_left_alone(tmp_path, monkeypatch, capsys):
    user, midhome, notes, bindir = tmp_path / "user", tmp_path / "midstory-home", tmp_path / "Notes", tmp_path / "bin"
    for d in (user, bindir, tmp_path / "scratch"):
        d.mkdir()
    (tmp_path / "gitconfig").write_text("")
    (bindir / "git").symlink_to(homegit.git_path())
    write_fake_claude(bindir)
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
    home = open_home(midhome)
    for short in re.findall(r"\[([0-9a-z]{6})\] .*?\(question\)", run("ask")):  # the person allows each module, as in the guide
        run("ask", "answer", short, "allow")
    notes_before = snapshot(notes)
    specs = {j: scheduler.parse_spec(s) for j, s in background._defaults(home).items()}

    ticks = list(tick_times())
    for t in ticks:
        background.tick_once(home, t, watch_stamp=False)
    capsys.readouterr()
    end = ticks[-1]

    # ---- no step ever failed, and the status is quiet
    log = midhome / "logs" / "tick.log"
    failures = log.read_text().splitlines() if log.exists() else []
    assert not failures, f"{len(failures)} line(s) in logs/tick.log; the first: {failures[0]}"
    summary = status.summary(midhome, background.job_states(home), end)
    assert not summary.critical and not summary.problems, f"status is not quiet: {summary.critical} {summary.problems}"
    assert not any(h.failing for h in summary.jobs), f"a job is failing: {[h for h in summary.jobs if h.failing]}"
    assert summary.blockers == 0, f"{summary.blockers} question(s) block something after a week alone"

    # ---- each job ran once for each slot it was due, never twice, across the clock change
    records = run_records(midhome)
    assert {r["status"] for r in records} == {"ok"}, f"runs that did not end ok: {Counter(r['status'] for r in records)}"
    seen_first = {job: scheduler.latest_slot(spec, ticks[0], ZONE) for job, spec in specs.items()}
    for job, spec in specs.items():
        # the slot already past at the first tick is only recorded, not run
        due = sorted({scheduler.latest_slot(spec, t, ZONE) for t in ticks} - {seen_first[job]})
        ran = [datetime.fromisoformat(r["started"]) for r in records if r["job"] == job]
        slots = [scheduler.latest_slot(spec, t, ZONE) for t in ran]
        dupes = [s for s, n in Counter(slots).items() if n > 1]
        label = lambda ss: [s.astimezone(ZONE).strftime("%a %d %b %H:%M") for s in sorted(ss)]  # noqa: E731
        assert not dupes, f"{job} ran twice for the same slot: {label(dupes)}"
        assert sorted(set(slots)) == due, f"{job} ran for {label(slots)} but was due for {label(due)}"
        if spec.kind == "daily":
            days = Counter(t.astimezone(ZONE).date() for t in ran)
            assert max(days.values(), default=0) <= 1, f"{job} ran twice in one day: {[(t.astimezone(ZONE).isoformat(), s.isoformat()) for t, s in zip(ran, slots) if days[t.astimezone(ZONE).date()] > 1]}"

    # ---- nothing piles up
    open_asks = asks.list_open(midhome, end)
    titles = [a.title for a in open_asks]
    assert len(open_asks) <= MAX_OPEN_ASKS, f"{len(open_asks)} asks are open after a week: {titles}"
    assert len(titles) == len(set(titles)), f"the same ask is open more than once: {titles}"
    files, size, top, top_size = footprint(midhome)
    assert files <= MAX_FILES, f"{files} files under the home after 8 days (limit {MAX_FILES}); largest folder: {top}/ ({top_size} bytes)"
    assert size <= MAX_BYTES, f"{size} bytes under the home after 8 days (limit {MAX_BYTES}); largest folder: {top}/ ({top_size} bytes)"
    print(f"week-unattended: {len(ticks)} ticks, {len(records)} runs, {len(open_asks)} open asks, {files} files, {size} bytes; "
          f"largest folder {top}/ {top_size}")

    # ---- the clean-week offer comes once, after the shadow week
    offers = [json.loads(p.read_text()) for sub in ("open", "done") for p in (midhome / "asks" / sub).glob("*.json")]
    offers = [a for a in offers if str(a.get("dedupe_key", "")).startswith("offer:")]
    keys = Counter(a["dedupe_key"] for a in offers)
    assert keys, "no clean-week offer after 8 days of clean runs"
    assert all(n == 1 for n in keys.values()), f"an offer was raised more than once: {keys}"
    for a in offers:
        job = a["dedupe_key"].split(":")[1]
        first_run = min(datetime.fromisoformat(r["started"]) for r in records if r["job"] == job)
        raised = datetime.fromisoformat(a["created"])
        assert raised - first_run >= timedelta(days=7), f"the offer for {job} came {raised - first_run} after its first run (a week is 7 days)"

    # ---- the notes are as they were
    assert snapshot(notes) == notes_before, "a job in shadow changed the notes folder"
