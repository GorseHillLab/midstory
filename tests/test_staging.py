"""Staging: only plain allowed files are copied, never through a symlink; bases are recorded; the size cap refuses."""

import os
import stat
from datetime import timedelta

import pytest
from runner_env import NOW, Env

from midstory import asks, config, jobstate
from midstory.ids import new_run_id
from midstory.staging import StagingError, stage
from midstory.storage.files import FileStorage


def do_stage(env, full_id, now=NOW, run_id=None):
    module, _, job_id = full_id.partition(".")
    job = next(j for j in env.modules[module].jobs if j.id == job_id)
    cfg = config.load(env.home)
    storage = FileStorage(cfg.notes_root, env.home)
    return stage(env.home, job, env.modules, cfg, storage, run_id or new_run_id(now), env.cache, now)


def test_stages_inputs_and_bases(tmp_path):
    env = Env(tmp_path)
    s = do_stage(env, "meeting-notes.daily")
    assert stat.S_IMODE(os.stat(s.run_dir).st_mode) == 0o700
    assert sorted(s.files["transcripts"]) == ["inputs/transcripts/budget-review.vtt", "inputs/transcripts/weekly-planning.md"]
    assert "inputs/notes/People/Pat Example.md" in s.files["notes"]
    assert "inputs/notes/Meetings/2026-11-24 Kickoff.md" in s.files["notes"]
    assert not any("Projects" in f for f in s.files["notes"])
    assert "inputs/notes/Daily/2026-12-02.md" in s.files["notes"]  # the job checks today's daily note before linking to it
    assert set(s.bases) == {"People/Pat Example.md", "People/Sam Sample.md", "Meetings/2026-11-24 Kickoff.md",
                            "Daily/2026-12-01.md", "Daily/2026-12-02.md"}
    import hashlib

    data = (env.notes / "People/Pat Example.md").read_bytes()
    assert s.bases["People/Pat Example.md"] == hashlib.sha256(data).hexdigest()
    assert (s.run_dir / "inputs/notes/People/Pat Example.md").read_bytes() == data


def test_calendar_and_own_answers(tmp_path):
    env = Env(tmp_path)
    ask = asks.raise_ask(
        env.home, module="morning-brief", title="Keep the brief short?", body="One line each.",
        options=[asks.Option("yes", "Yes, short", True), asks.Option("no", "No")], dedupe_key="t1", now=NOW,
    )
    asks.answer(env.home, ask.id, option="yes", text="Keep it to five lines", nonce=ask.nonce, via="test", handlers={}, now=NOW)
    other = asks.raise_ask(
        env.home, module="meeting-notes", title="Another module question?", body="b",
        options=[asks.Option("yes", "Yes", True), asks.Option("no", "No")], dedupe_key="t2", now=NOW,
    )
    asks.answer(env.home, other.id, option="no", nonce=other.nonce, via="test", handlers={}, now=NOW)
    s = do_stage(env, "morning-brief.daily")
    assert s.files["calendar"] == ["inputs/calendar/2026-12-02.md"]
    text = (s.run_dir / "inputs/own_answers/answers.txt").read_text()
    assert "Yes, short" in text and "Keep it to five lines" in text and "Another module" not in text


def test_only_allowed_plain_files_are_staged(tmp_path):
    env = Env(tmp_path)
    cal = env.home / "feeds" / "calendar"
    (cal / "2026-12-05.md").write_text("ok\n")
    (cal / "data.json").write_text("{}")
    (cal / ".hidden.md").write_text("hidden")
    (cal / "big.txt").write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    outside = tmp_path / "secret.md"
    outside.write_text("secret")
    os.symlink(outside, cal / "link.md")
    s = do_stage(env, "morning-brief.daily")
    assert sorted(s.files["calendar"]) == ["inputs/calendar/2026-12-02.md", "inputs/calendar/2026-12-05.md"]
    assert not list(s.run_dir.rglob("secret*"))


def test_symlinked_feed_folder_is_not_followed(tmp_path):
    env = Env(tmp_path)
    real = tmp_path / "elsewhere"
    (env.home / "feeds" / "calendar").rename(real)
    os.symlink(real, env.home / "feeds" / "calendar")
    s = do_stage(env, "morning-brief.daily")
    assert "calendar" not in s.files or s.files["calendar"] == []


def test_symlinked_transcript_is_not_copied(tmp_path):
    env = Env(tmp_path)
    t = env.home / "feeds" / "transcripts" / "weekly-planning.md"
    outside = tmp_path / "other.md"
    outside.write_text("outside")
    t.unlink()
    os.symlink(outside, t)
    s = do_stage(env, "meeting-notes.daily")
    assert s.files["transcripts"] == ["inputs/transcripts/budget-review.vtt"]


def test_transcripts_selected_by_last_success(tmp_path):
    env = Env(tmp_path)
    # Both were first seen one hour before NOW. A success after that leaves none; one before it leaves both.
    jobstate.record_success(env.home, "meeting-notes.daily", NOW - timedelta(minutes=30))
    assert do_stage(env, "meeting-notes.daily").files["transcripts"] == []
    jobstate.record_success(env.home, "meeting-notes.daily", NOW - timedelta(hours=2))
    assert len(do_stage(env, "meeting-notes.daily").files["transcripts"]) == 2


def test_first_run_takes_two_days(tmp_path):
    env = Env(tmp_path)
    assert len(do_stage(env, "meeting-notes.daily", now=NOW + timedelta(days=1)).files["transcripts"]) == 2
    assert do_stage(env, "meeting-notes.daily", now=NOW + timedelta(days=3)).files["transcripts"] == []


def test_over_the_size_cap_is_refused_not_cut(tmp_path):
    env = Env(tmp_path, extra="[runner]\nmax_input_mb = 0.0001\n")
    with pytest.raises(StagingError, match="bigger than the limit"):
        do_stage(env, "meeting-notes.daily")
    assert not any(env.cache.iterdir())  # the half-made run folder is gone


def test_default_cap_is_five_megabytes(tmp_path):
    env = Env(tmp_path)
    cal = env.home / "feeds" / "calendar"
    for i in range(3):
        (cal / f"d{i}.txt").write_bytes(b"x" * (2 * 1024 * 1024))
    with pytest.raises(StagingError):
        do_stage(env, "morning-brief.daily")


def test_run_folder_must_be_outside_home_and_notes(tmp_path):
    env = Env(tmp_path)
    env.cache = env.home / "cache"
    with pytest.raises(StagingError):
        do_stage(env, "meeting-notes.daily")


def test_refused_names_are_never_staged(tmp_path):
    env = Env(tmp_path)
    for name in ("CLAUDE.md", "claude.local.md", "Agents.md", "GEMINI.md", "SKILL.md"):
        (env.home / "feeds" / "calendar" / name).write_text("rules")
        (env.notes / "People" / name).write_text("rules")
    names = [f.rsplit("/", 1)[-1] for kind in ("calendar", "notes") for f in do_stage_all(env)[kind]]
    assert not [n for n in names if n.lower() in ("claude.md", "claude.local.md", "agents.md", "gemini.md", "skill.md")]
    assert "2026-12-02.md" in names and "Pat Example.md" in names


def do_stage_all(env):
    # a job that reads both: the meeting-notes job reads notes; the morning brief reads the calendar
    a, b = do_stage(env, "meeting-notes.daily").files, do_stage(env, "morning-brief.daily").files
    return {"calendar": b["calendar"], "notes": a["notes"]}


def test_a_note_that_cannot_be_read_is_left_out_and_the_run_still_returns_a_record(tmp_path):
    from midstory.agents import AgentResult
    from midstory.runner import run_job

    env = Env(tmp_path)
    (env.notes / "People" / "Broken.md").write_bytes(b"\xff\xfe not utf-8 \x80")
    s = do_stage(env, "meeting-notes.daily")
    assert "inputs/notes/People/Broken.md" not in s.files["notes"] and "inputs/notes/People/Pat Example.md" in s.files["notes"]

    class Boom:
        name = "boom"

        def run(self, *a):
            return AgentResult({"summary": "s", "ops": [], "notes_for_user": [], "sources": []}, 0.0, [], "", "ok")

    rec = run_job(env.home, "meeting-notes.daily", modules=env.modules, adapter=Boom(), now=NOW, cache_dir=env.cache)
    assert rec.status == "ok"
