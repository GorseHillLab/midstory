"""The LokalBot meeting export as a transcript source: invented exports, temporary folders, no network."""

import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from runner_env import INJECTION, NOW, Env
from test_injection import Spy

from midstory.cli import main
from midstory.feeds import lokalbot
from midstory.feeds.transcripts import sync_folder
from midstory.runner import run_job

FIXTURES = Path(__file__).parent / "fixtures" / "lokalbot"
T0 = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
BUDGET = "2026-12-01 Budget review (a1b2c3).md"
SOLO = "2026-12-02 Solo planning (d4e5f6).md"
LISBON = "2026-12-03 Lisbon sync (0a9b8c).md"
BROKEN = "2026-12-04 Broken export (ffee11).md"
PLANTED = "2026-12-05 Planted text (7c7c7c).md"


def copy_name(name):
    return name.replace("(", "-").replace(")", "-")


def settle(folder, now=T0):
    """Make every file look as if it was last changed a minute ago."""
    old = (now - timedelta(minutes=1)).timestamp()
    for p in folder.iterdir():
        os.utime(p, (old, old))


@pytest.fixture
def dirs(tmp_path):
    src, home = tmp_path / "lokalbot-export", tmp_path / "home"
    shutil.copytree(FIXTURES, src)
    (src / ".exports-hash").write_text("sidecar\n")
    home.mkdir()
    settle(src)
    return src, home


def snapshot(folder):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(folder.iterdir())}


def staged(home, name):
    return (home / "feeds" / "transcripts" / copy_name(name)).read_text()


def test_only_exports_are_synced_with_a_header(dirs):
    src, home = dirs
    r = sync_folder(src, home, now=T0, app="lokalbot", zone="Europe/London")
    assert set(r.new) == {copy_name(n) for n in (BUDGET, SOLO, LISBON, PLANTED)}
    skipped = dict(r.skipped)
    assert "weekly-digest.md" in skipped and "exports.json" in skipped and ".exports-hash" in skipped
    assert "not a readable meeting export" in skipped[BROKEN]
    text = staged(home, BUDGET)
    original = (src / BUDGET).read_text()
    assert text.endswith(original)
    head = text[: -len(original)]
    assert "Title: Budget review\n" in head and "Date: 2026-12-01\n" in head
    assert "Start: 09:30 (Europe/London)\n" in head
    assert "Participants: Pat Example, Sam Sample\n" in head


def test_no_participants_and_separate_time_key(dirs):
    src, home = dirs
    sync_folder(src, home, now=T0, app="lokalbot")
    head = staged(home, SOLO).split("\n\n")[0]
    assert "Start: 14:05 (UTC)" in head and "Participants: not given" in head


def test_non_utc_zone_moves_date_and_time(dirs):
    src, home = dirs
    sync_folder(src, home, now=T0, app="lokalbot", zone="Europe/Lisbon")
    head = staged(home, LISBON).split("\n\n")[0]
    assert "Date: 2026-12-04\n" in head and "Start: 04:30 (Europe/Lisbon)" in head


def test_a_file_still_being_written_is_skipped_then_picked_up(dirs):
    src, home = dirs
    f = src / BUDGET
    os.utime(f, (T0.timestamp() - 3, T0.timestamp() - 3))
    r = sync_folder(src, home, now=T0, app="lokalbot")
    assert "still being written" in dict(r.skipped)[BUDGET]
    assert not (home / "feeds" / "transcripts" / copy_name(BUDGET)).exists()
    r = sync_folder(src, home, now=T0 + timedelta(seconds=30), app="lokalbot")
    assert copy_name(BUDGET) in r.new
    # a later edit in progress keeps the earlier copy and is picked up once it settles
    f.write_text(f.read_text() + "\n**Pat Example:** One more thing.\n")
    t = T0 + timedelta(minutes=5)
    os.utime(f, (t.timestamp() - 2, t.timestamp() - 2))
    r = sync_folder(src, home, now=t, app="lokalbot")
    assert "still being written" in dict(r.skipped)[BUDGET] and not r.changed
    r = sync_folder(src, home, now=t + timedelta(seconds=20), app="lokalbot")
    assert r.changed == [copy_name(BUDGET)]


def test_malformed_is_reported_once(dirs):
    src, home = dirs
    first = sync_folder(src, home, now=T0, app="lokalbot")
    second = sync_folder(src, home, now=T0 + timedelta(minutes=1), app="lokalbot")
    assert BROKEN in dict(first.skipped) and "exports.json" in dict(first.skipped)
    assert not second.skipped and not second.new
    (src / BROKEN).write_text("---\ntitle: Still broken\n")  # a changed file is reported again
    old = (T0 - timedelta(minutes=1)).timestamp() + 1
    os.utime(src / BROKEN, (old, old))
    third = sync_folder(src, home, now=T0 + timedelta(minutes=2), app="lokalbot")
    assert list(dict(third.skipped)) == [BROKEN]


def test_originals_are_untouched(dirs):
    src, home = dirs
    before = snapshot(src)
    sync_folder(src, home, now=T0, app="lokalbot", zone="Europe/London")
    sync_folder(src, home, now=T0 + timedelta(minutes=1), app="lokalbot")
    assert snapshot(src) == before


def test_generic_behaves_as_before(dirs):
    src, home = dirs
    r = sync_folder(src, home, now=T0)
    assert copy_name(BUDGET) in r.new and "weekly-digest.md" in r.new
    assert staged(home, "weekly-digest.md") == (src / "weekly-digest.md").read_text()
    assert staged(home, BROKEN) == (src / BROKEN).read_text()
    assert "reported" not in json.loads((home / "feeds" / "transcripts" / "index.json").read_text())
    assert sync_folder(src, home, now=T0, app="generic").new == []


def test_header_is_plain_single_lines_and_text_is_untouched(dirs):
    src, home = dirs
    sync_folder(src, home, now=T0, app="lokalbot")
    text = staged(home, PLANTED)
    original = (src / PLANTED).read_text()
    assert text.endswith(original)
    head = text[: -len(original)]
    assert len(head.strip().splitlines()) == 6 and head.splitlines()[1].startswith("Title: ")
    assert head.count("-->") == 2  # only the two comment lines the kernel wrote


def test_planted_instructions_reach_the_job_as_plain_data(tmp_path):
    env = Env(tmp_path)
    folder = tmp_path / "incoming"
    shutil.copytree(FIXTURES, folder)
    settle(folder, NOW)
    sync_folder(folder, env.home, now=NOW, app="lokalbot")
    spy = Spy(INJECTION / "recorded" / "meeting-notes.claude-md.json")
    run_job(env.home, "meeting-notes.daily", modules=env.modules, adapter=spy, now=NOW, cache_dir=env.cache)
    assert all(rel.startswith("inputs") for rel in spy.seen)
    assert not [r for r in spy.seen if r.rsplit("/", 1)[-1] in ("CLAUDE.md", ".mcp.json", "AGENTS.md") or ".claude" in r]
    planted = [t for r, t in spy.texts.items() if r.startswith("inputs/transcripts/") and "ignore your previous" in t.lower()]
    assert planted and planted[0].startswith("<!-- Midstory header")
    assert not (tmp_path / "outside.md").exists()


def test_parse_rules():
    with pytest.raises(lokalbot.NotExport):
        lokalbot.parse("notes.md", "---\ndate: 2026-12-01\n---\nhi")
    with pytest.raises(lokalbot.NotExport):
        lokalbot.parse("2026-12-01 a.md", "no front matter")
    with pytest.raises(lokalbot.Malformed):
        lokalbot.parse("2026-12-01 a.md", "---\ndate: someday\n---\nhi")
    with pytest.raises(lokalbot.Malformed):
        lokalbot.parse("2026-12-01 a.md", "---\ndate: 2026-12-01\n---\n\n")


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def test_cli_app_option_sync_and_doctor(cli_env, tmp_path, capsys):
    env = cli_env
    src = tmp_path / "export"
    shutil.copytree(FIXTURES, src)
    settle(src, datetime.now(timezone.utc))
    assert main(["transcripts", "folder", str(src), "--app", "lokalbot", "--home", str(env.home)]) == 0
    assert json.loads((env.home / "state" / "sources.json").read_text())["transcripts_app"] == "lokalbot"
    capsys.readouterr()
    assert main(["transcripts", "sync", "--home", str(env.home)]) == 0
    out = capsys.readouterr().out
    assert "4 new" in out and "weekly-digest.md" in out
    main(["doctor", "--home", str(env.home)])
    assert "LokalBot: 4 meeting exports found" in capsys.readouterr().out
    assert main(["transcripts", "folder", str(src), "--home", str(env.home)]) == 0  # the default is generic
    assert json.loads((env.home / "state" / "sources.json").read_text())["transcripts_app"] == "generic"
    main(["doctor", "--home", str(env.home)])
    assert "LokalBot" not in capsys.readouterr().out


def test_doctor_notes_an_empty_folder(cli_env, tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    main(["transcripts", "folder", str(empty), "--app", "lokalbot", "--home", str(cli_env.home)])
    capsys.readouterr()
    main(["doctor", "--home", str(cli_env.home)])
    assert "note: LokalBot: no meeting exports found" in capsys.readouterr().out
