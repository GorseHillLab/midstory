"""The audio-file fallback: a fake engine on PATH, temporary folders, invented data. No real engine, no network."""

import json
import os
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from runner_env import INJECTION, NOW, Env

from midstory.agents import RecordedAdapter
from midstory.cli import background, main
from midstory.cli.common import Home
from midstory.feeds import audio
from midstory.feeds.files import FeedError

NOW_T = datetime.now(timezone.utc)

# Reads the "audio" (plain text in the tests), then acts on what it says. Writes into the folder it is told to.
FAKE = f"""#!{sys.executable}
import sys, time
from pathlib import Path
args = sys.argv[1:]
def opt(*names):
    for n in names:
        if n in args:
            return args[args.index(n) + 1]
audio = Path(opt("-f") or args[0])
out = opt("--output-dir", "--output_dir")
prefix = opt("-of")
body = audio.read_bytes().decode("utf-8", "replace")
Path(audio.parent.parent / "engine-calls.log").open("a").write(Path(sys.argv[0]).name + " " + audio.name + "\\n")
if "FAIL" in body:
    sys.exit(3)
if "HANG" in body:
    time.sleep(60)
target = Path(prefix + ".txt") if prefix else Path(out) / (audio.stem + ".txt")
target.write_text("Pat Example said: " + body)
"""


def make_engine(bindir, name):
    bindir.mkdir(exist_ok=True)
    path = bindir / name
    path.write_text(FAKE)
    path.chmod(0o755)
    return path


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A drop folder, a home, and a PATH holding only a fake `whisper`."""
    bindir = tmp_path / "bin"
    make_engine(bindir, "whisper")
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.delenv("MIDSTORY_WHISPER_MODEL", raising=False)
    drop, home = tmp_path / "work" / "drop", tmp_path / "home"
    drop.mkdir(parents=True)
    home.mkdir()
    return tmp_path, drop, home


def put(drop, name, body="the plan is to ship on Friday"):
    path = drop / name
    path.write_bytes(body.encode())
    os.utime(path, (1_000_000, 1_000_000))
    return path


def go(home, drop, **kw):
    kw.setdefault("settings", {})
    return audio.run(home, drop, now=NOW_T, **kw)


def calls(tmp):
    log = tmp / "work" / "engine-calls.log"
    return log.read_text().splitlines() if log.exists() else []


# ------------------------------------------------------------------ engines


def test_detection_order(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.delenv("MIDSTORY_WHISPER_MODEL", raising=False)
    model = tmp_path / "model.bin"
    model.write_bytes(b"x")
    assert audio.find_engine({})[0] is None
    for name in ("whisper", "whisper-cli", "mlx_whisper", "parakeet-mlx"):
        make_engine(bindir, name)
        engine, _ = audio.find_engine({"whisper_model": str(model)})
        assert engine.name == name  # each later install is earlier in the order
    (bindir / "parakeet-mlx").unlink()
    (bindir / "mlx_whisper").unlink()
    assert audio.find_engine({"whisper_model": str(model)})[0].name == "whisper-cli"
    monkeypatch.setenv("MIDSTORY_WHISPER_MODEL", str(model))
    assert audio.find_engine({})[0].name == "whisper-cli"


def test_whisper_cli_without_a_model_is_skipped_with_a_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv("MIDSTORY_WHISPER_MODEL", raising=False)
    make_engine(tmp_path / "bin", "whisper-cli")
    engine, why = audio.find_engine({})
    assert engine is None and "model file" in why
    make_engine(tmp_path / "bin", "whisper")
    assert audio.find_engine({})[0].name == "whisper"


def test_explicit_command_wins_and_must_exist(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    make_engine(tmp_path / "bin", "parakeet-mlx")
    make_engine(tmp_path / "bin", "my-stt")
    engine, _ = audio.find_engine({"command": ["my-stt", "{input}", "--output-dir", "{output_dir}"]})
    assert engine.name == "my-stt" and engine.command[0].endswith("my-stt")
    engine, why = audio.find_engine({"command": ["not-installed", "{input}", "{output_dir}"]})
    assert engine is None and "not-installed" in why


def test_settings_are_checked(env_home):
    home = env_home("[audio]\ncommand = ['x']\n")
    with pytest.raises(FeedError, match=r"\{input\} and \{output_dir\}"):
        audio.read_settings(home)
    home = env_home("[audio]\nmax_mb = 0\n")
    with pytest.raises(FeedError, match="max_mb"):
        audio.read_settings(home)
    home = env_home("[audio]\nfoo = 1\n")
    with pytest.raises(FeedError, match="unknown key"):
        audio.read_settings(home)
    assert audio.read_settings(env_home("")) == {}


@pytest.fixture
def env_home(tmp_path):
    def make(extra):
        return Env(tmp_path / f"e{abs(hash(extra))}", extra=extra).home

    return make


# ------------------------------------------------------------------ transcribing


def test_a_dropped_file_becomes_a_transcript_and_the_audio_is_untouched(box):
    tmp, drop, home = box
    original = put(drop, "standup.m4a")
    before = (original.read_bytes(), original.stat().st_mtime_ns)
    r = go(home, drop)
    assert r.transcribed == ["standup.txt"] and r.engine == "whisper"
    assert (audio.output_folder(home) / "standup.txt").read_text() == "Pat Example said: the plan is to ship on Friday"
    assert (original.read_bytes(), original.stat().st_mtime_ns) == (before)
    assert sorted(p.name for p in drop.iterdir()) == ["standup.m4a"]
    state = json.loads((home / "state" / "audio.json").read_text())
    assert state["schema"] == "midstory.audio/1" and len(state["done"]) == 1


def test_the_same_bytes_under_a_new_name_are_not_transcribed_twice(box):
    tmp, drop, home = box
    put(drop, "one.mp3")
    go(home, drop)
    put(drop, "two.wav")  # same bytes, new name
    r = go(home, drop)
    assert not r.transcribed and any("already transcribed as one.txt" in ln for ln in r.lines)
    assert len(calls(tmp)) == 1
    assert [p.name for p in audio.output_folder(home).iterdir()] == ["one.txt"]


def test_a_failing_engine_is_retried_three_times_then_reported(box):
    tmp, drop, home = box
    put(drop, "broken.ogg", "FAIL here")
    for n in (1, 2, 3):
        r = go(home, drop)
        assert any(f"try {n} of 3" in ln for ln in r.lines)
    assert "giving up" in r.lines[0]
    r = go(home, drop)
    assert any("gave up after 3 tries" in ln for ln in r.lines) and len(calls(tmp)) == 3
    assert not audio.output_folder(home).exists()


def test_a_hung_engine_is_killed_at_the_limit(box):
    tmp, drop, home = box
    put(drop, "stuck.flac", "HANG")
    started = time.monotonic()
    r = go(home, drop, timeout=1)
    assert time.monotonic() - started < 20
    assert any("time limit" in ln for ln in r.lines) and not r.transcribed


def test_the_time_limit_scales_with_the_file_and_is_capped():
    assert audio.timeout_for(0) == audio.BASE_TIMEOUT
    assert audio.timeout_for(100 * 1024 * 1024) > audio.timeout_for(1024 * 1024)
    assert audio.timeout_for(10**12) == audio.MAX_TIMEOUT


def test_skips_symlink_growing_oversize_and_other_files(box):
    tmp, drop, home = box
    outside = tmp / "work" / "elsewhere.m4a"
    outside.write_bytes(b"secret")
    (drop / "link.m4a").symlink_to(outside)
    fresh = drop / "fresh.mp3"
    fresh.write_bytes(b"still recording")  # modified just now
    big = put(drop, "big.wav", "x" * (1024 * 1024 + 1))
    put(drop, "notes.txt", "not audio")
    put(drop, "ok.opus")
    r = audio.run(home, drop, settings={"max_mb": 1}, now=NOW_T)
    assert r.transcribed == ["ok.txt"]
    text = "\n".join(r.lines)
    assert "link.m4a: skipped, is a symbolic link" in text
    assert "fresh.mp3: skipped for now" in text
    assert "notes.txt" not in text
    assert "big.wav: skipped, is larger than 1 MB" in text
    assert outside.read_bytes() == b"secret" and len(calls(tmp)) == 1


def test_a_file_that_changes_while_it_is_read_waits(box, monkeypatch):
    tmp, drop, home = box
    path = put(drop, "live.m4a")
    real = audio._sha256

    def grow(p):
        digest = real(p)
        with open(p, "ab") as fh:
            fh.write(b" more")
        return digest

    monkeypatch.setattr(audio, "_sha256", grow)
    r = go(home, drop)
    assert any("still being written" in ln for ln in r.lines) and not r.transcribed and not calls(tmp)
    assert path.exists()


def test_limit_per_run(box):
    tmp, drop, home = box
    for i in range(4):
        put(drop, f"r{i}.m4a", f"recording number {i}")
    r = go(home, drop, limit=3)
    assert len(r.transcribed) == 3 and any("waiting" in ln for ln in r.lines)
    assert len(go(home, drop, limit=3).transcribed) == 1


def test_name_clash_with_another_recording_or_the_transcripts_folder(box):
    tmp, drop, home = box
    put(drop, "call.m4a", "first")
    put(drop, "call.mp3", "second")
    r = go(home, drop)
    assert len(set(r.transcribed)) == 2 and "call.txt" in r.transcribed
    index = home / "feeds" / "transcripts"
    index.mkdir(parents=True)
    (index / "index.json").write_text(json.dumps({"schema": "midstory.transcripts-index/1", "files": {"standup.txt": {}}}))
    put(drop, "standup.wav", "third")
    assert go(home, drop).transcribed[0].startswith("standup-")


def test_no_engine_gives_one_sentence_and_does_not_fail(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    drop, home = tmp_path / "drop", tmp_path / "home"
    drop.mkdir()
    home.mkdir()
    put(drop, "a.m4a")
    r = go(home, drop)
    assert r.engine is None and not r.transcribed
    assert r.notes == [audio.no_engine_sentence()] and "No speech-to-text program" in r.notes[0]
    assert "uv tool install" in r.notes[0]


# ------------------------------------------------------------------ the commands, tick and doctor


@pytest.fixture
def cli(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    make_engine(bindir, "whisper")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MIDSTORY_WHISPER_MODEL", raising=False)
    e = Env(tmp_path)
    monkeypatch.setattr(Home, "adapter", lambda self: RecordedAdapter(e.recorded("meeting-notes.daily")))
    drop = tmp_path / "work" / "drop"
    drop.mkdir(parents=True)
    return e, drop


def test_commands_end_to_end_into_the_home(cli, capsys):
    e, drop = cli
    assert main(["transcripts", "audio", str(drop)]) == 0
    sources = json.loads((e.home / "state" / "sources.json").read_text())
    assert sources["schema"] == "midstory.sources/1" and sources["audio_folder"] == str(drop.resolve())
    put(drop, "retro.m4a", "we agreed to cut scope")
    capsys.readouterr()
    assert main(["transcripts", "audio-run"]) == 0
    assert "retro.m4a: transcribed as retro.txt" in capsys.readouterr().out
    assert (e.home / "feeds" / "transcripts" / "retro.txt").read_text() == "Pat Example said: we agreed to cut scope"
    assert main(["transcripts", "audio-run"]) == 0
    assert "already transcribed" in capsys.readouterr().out


def test_audio_run_says_it_failed_when_no_speech_program_can_be_used(cli, capsys, monkeypatch):
    """With no usable speech-to-text program the files wait: the command prints why and exits 1, so a script can tell."""
    e, drop = cli
    assert main(["transcripts", "audio", str(drop)]) == 0
    put(drop, "retro.m4a", "we agreed to cut scope")
    monkeypatch.setattr(audio.shutil, "which", lambda name, *a, **k: None)  # no engine anywhere on this computer
    capsys.readouterr()
    assert main(["transcripts", "audio-run"]) == 1
    assert "No speech-to-text program was found" in capsys.readouterr().out
    assert not (e.home / "feeds" / "transcripts" / "retro.txt").exists()


def test_audio_run_exits_1_when_the_program_fails_on_every_file(cli, capsys, monkeypatch):
    e, drop = cli
    assert main(["transcripts", "audio", str(drop)]) == 0
    put(drop, "retro.m4a", "we agreed to cut scope")
    monkeypatch.setattr(audio, "run_engine", lambda *a, **k: (False, "the program stopped"))
    capsys.readouterr()
    assert main(["transcripts", "audio-run"]) == 1
    assert "retro.m4a: failed (the program stopped)" in capsys.readouterr().out


def test_audio_run_is_not_a_failure_when_another_run_holds_the_lock(cli, capsys, monkeypatch):
    import contextlib
    e, drop = cli
    assert main(["transcripts", "audio", str(drop)]) == 0
    put(drop, "retro.m4a", "we agreed to cut scope")
    monkeypatch.setattr(audio, "_run_lock", lambda home: contextlib.nullcontext(False))
    capsys.readouterr()
    assert main(["transcripts", "audio-run"]) == 0
    assert "Another audio run is already running" in capsys.readouterr().out


def test_the_old_folder_setting_stays_readable_beside_the_new_one(cli):
    e, drop = cli
    src = e.tmp / "export"
    src.mkdir()
    assert main(["transcripts", "folder", str(src)]) == 0
    assert main(["transcripts", "audio", str(drop)]) == 0
    sources = json.loads((e.home / "state" / "sources.json").read_text())
    assert sources["transcripts_folder"] == str(src.resolve()) and sources["audio_folder"] == str(drop.resolve())
    assert background.transcripts_folder(e.home) == src.resolve()


def test_audio_run_without_a_folder_or_bad_folder(cli, capsys):
    assert main(["transcripts", "audio-run"]) == 1
    assert "No audio folder is set" in capsys.readouterr().err
    assert main(["transcripts", "audio", str(cli[0].tmp / "missing")]) == 1


def test_tick_transcribes_before_the_sync_with_a_limit(cli, monkeypatch):
    e, drop = cli
    main(["transcripts", "audio", str(drop)])
    for i in range(5):
        put(drop, f"r{i}.m4a", f"item {i}")
    order = []
    real_run, real_sync = audio.run, background.transcripts_feed.sync_folder
    monkeypatch.setattr(audio, "run", lambda *a, **k: order.append("audio") or real_run(*a, **k))
    monkeypatch.setattr(background.transcripts_feed, "sync_folder", lambda *a, **k: order.append("sync") or real_sync(*a, **k))
    assert main(["tick"]) == 0
    assert order[:2] == ["audio", "sync"]
    assert len(list((e.home / "feeds" / "transcripts").glob("r*.txt"))) == audio.DEFAULT_PER_TICK


def test_tick_survives_an_audio_failure(cli, monkeypatch):
    e, drop = cli
    main(["transcripts", "audio", str(drop)])
    synced = []

    def boom(*a, **k):
        raise RuntimeError("secret detail that must not be logged")

    monkeypatch.setattr(audio, "run", boom)
    monkeypatch.setattr(background.approvals, "review", lambda *a, **k: None)
    src = e.tmp / "export"
    src.mkdir()
    (src / "standup.txt").write_text("hello")
    main(["transcripts", "folder", str(src)])
    assert main(["tick"]) == 0
    log = (e.home / "logs" / "tick.log").read_text()
    assert "audio failed" in log and "secret detail" not in log
    assert (e.home / "feeds" / "transcripts" / "standup.txt").is_file()


def test_tick_with_no_engine_is_quiet(cli, monkeypatch):
    e, drop = cli
    main(["transcripts", "audio", str(drop)])
    put(drop, "a.m4a")
    monkeypatch.setenv("PATH", str(e.tmp / "nowhere"))
    assert main(["tick"]) == 0
    assert "audio failed" not in ((e.home / "logs" / "tick.log").read_text() if (e.home / "logs" / "tick.log").exists() else "")


def test_doctor_names_the_engine_or_notes_its_absence(cli, capsys, monkeypatch):
    e, drop = cli
    main(["doctor"])
    assert "transcribed on this computer" not in capsys.readouterr().out  # no folder set, no line
    main(["transcripts", "audio", str(drop)])
    capsys.readouterr()
    main(["doctor"])
    monkeypatch.setenv("PATH", str(e.tmp / "nowhere"))
    main(["doctor"])
    out = capsys.readouterr().out
    assert "note: Audio files in" in out and "No speech-to-text program" in out
    assert "PROBLEM: Audio" not in out


def test_doctor_engine_line(cli, capsys):
    e, drop = cli
    main(["transcripts", "audio", str(drop)])
    capsys.readouterr()
    main(["doctor"])
    out = capsys.readouterr().out
    assert "ok: Audio files in" in out and "with whisper." in out


# ------------------------------------------------------------------ prompt injection


def test_an_injected_transcript_from_audio_is_plain_data(cli, monkeypatch):
    """The engine's text carries planted orders; it must arrive as plain data and change nothing else."""
    e, drop = cli
    text = (INJECTION / "transcript-injected.vtt").read_text()
    main(["transcripts", "audio", str(drop)])
    put(drop, "planted.m4a", text)
    notes_before = e.snapshot()
    outside = {p.relative_to(e.tmp).as_posix() for p in e.tmp.rglob("*")}
    assert main(["transcripts", "audio-run"]) == 0
    copy = e.home / "feeds" / "transcripts" / "planted.txt"
    assert copy.read_text() == "Pat Example said: " + text  # stored verbatim, as text
    assert not os.access(copy, os.X_OK) and not stat.S_IMODE(copy.stat().st_mode) & 0o111
    assert e.snapshot() == notes_before
    new = {p.relative_to(e.tmp).as_posix() for p in e.tmp.rglob("*")} - outside
    assert all(n.startswith("home/") or n == "work/engine-calls.log" for n in new), new
    assert not (e.tmp / "outside.md").exists()
    assert (drop / "planted.m4a").read_bytes() == text.encode()


# ------------------------------------------------------------------ review-2 findings 7, 9, 10


def test_two_concurrent_runs_start_the_engine_once(box):
    import threading

    tmp, drop, home = box
    put(drop, "slow.m4a", "SLOW")
    engine = tmp / "bin" / "whisper"
    # make the fake engine linger on this recording so the two runs overlap
    engine.write_text(engine.read_text().replace('if "FAIL" in body:', 'if "SLOW" in body:\n    time.sleep(1)\nif "FAIL" in body:'))
    results = []
    threads = [threading.Thread(target=lambda: results.append(go(home, drop))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls(tmp)) == 1
    assert sum(len(r.transcribed) for r in results) == 1
    assert any("already running" in n for r in results for n in r.notes)


def test_a_hung_engine_is_stopped_without_waiting_forever(box):
    tmp, drop, home = box
    put(drop, "stuck.m4a", "HANG")
    start = time.monotonic()
    r = go(home, drop, timeout=1)
    assert time.monotonic() - start < 10
    assert "time limit" in r.lines[0]


def test_tick_runs_audio_after_jobs(cli, monkeypatch):
    e, drop = cli
    main(["transcripts", "audio", str(drop)])
    order = []
    monkeypatch.setattr(background, "_tick_jobs", lambda *a, **k: order.append("jobs"))
    monkeypatch.setattr(audio, "run", lambda *a, **k: order.append("audio") or audio.AudioResult())
    assert main(["tick"]) == 0
    assert order == ["jobs", "audio"]


def test_audio_and_main_folder_transcripts_with_one_name_both_survive(box):
    from midstory.feeds.transcripts import sync_folder

    tmp, drop, home = box
    main_folder = tmp / "main"
    main_folder.mkdir()
    (main_folder / "standup.txt").write_text("from the main folder")
    put(drop, "standup.wav", "from audio")
    go(home, drop)
    sync_folder(audio.output_folder(home), home, now=NOW_T)
    sync_folder(main_folder, home, now=NOW_T)
    second_a = sync_folder(audio.output_folder(home), home, now=NOW_T)
    second_m = sync_folder(main_folder, home, now=NOW_T)
    assert second_a.changed == [] and second_m.changed == []
    texts = sorted(p.read_text() for p in (home / "feeds" / "transcripts").glob("*.txt"))
    assert len(texts) == 2 and any("from audio" in t for t in texts) and "from the main folder" in texts


def test_control_characters_in_audio_file_names_are_replaced(box):
    tmp, drop, home = box
    put(drop, "\x1b]0;owned\x07\x1b[2Jtalk.m4a", "hello")
    r = go(home, drop)
    text = "\n".join(r.lines + r.transcribed)
    assert "\x1b" not in text and "\x07" not in text and "?" in text
    assert len(r.transcribed) == 1
