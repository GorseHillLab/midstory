"""tools/record_narration.py: building the Swift recorder, starting and stopping it, and the keep, redo, skip and quit loop,
with a fake recorder and fake input.

No microphone, no swiftc run and no playback: the recorder, the compiler, the input and the player are replaced.
"""

import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
SPEC = importlib.util.spec_from_file_location("record_narration", TOOLS / "record_narration.py")
rn = importlib.util.module_from_spec(SPEC)
sys.modules["record_narration"] = rn
SPEC.loader.exec_module(rn)
dv = rn.demo_video

SCENES = dv.STORYBOARD[:3]


class FakeRecorder:
    def __init__(self, empty=False):
        self.started, self.stopped, self.empty, self.dest = [], 0, empty, None

    def start(self, dest):
        self.dest = dest
        self.started.append(dest.name)

    def stop(self):
        self.stopped += 1
        if self.dest is not None and not self.empty:
            self.dest.write_bytes(b"take %d" % len(self.started))


def keys(*answers):
    """A fake input: each call gives the next answer (an empty string is a bare Enter); running out ends the input."""
    queue = list(answers)

    def fake(prompt=""):
        if not queue:
            raise EOFError
        return queue.pop(0)
    return fake


def run(tmp_path, *answers, scenes=SCENES, recorder=None, **kw):
    lines = []
    played = []
    rec = recorder or FakeRecorder()
    status = rn.record_all(scenes, tmp_path, rec, input_fn=keys(*answers), say=lines.append,
                           play=lambda path, say: played.append(path.name), **kw)
    return status, rec, lines, played


# ---------------------------------------------------------------- the commands

class _Proc:
    """A stand-in for the mic_record process: what it prints first, and what it is sent."""

    def __init__(self, first_line=b"recording\n", returncode=0):
        r, w = os.pipe()
        os.write(w, first_line)
        os.close(w)
        self.stdout = os.fdopen(r, "rb")
        self.stderr = io.BytesIO(b"mic_record: the microphone did not start\n")
        self.sent, self.returncode, self.killed = [], returncode, False
        proc = self

        class Stdin:
            def write(self, b): proc.sent.append(b)
            def flush(self): pass
            def close(self): proc.sent.append("closed")

        self.stdin = Stdin()

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True


def test_the_recorder_starts_on_recording_and_stops_by_sending_q(monkeypatch):
    proc = _Proc()
    monkeypatch.setattr(rn.subprocess, "Popen", lambda cmd, **kw: proc)
    r = rn.MicRecorder(Path("mic_record"))
    r.start(Path("x.wav"), wait=1)
    r.stop()
    assert proc.sent == [b"q", "closed"]
    r.stop()  # a second stop does nothing


def test_a_recorder_that_never_says_recording_is_an_error(monkeypatch):
    proc = _Proc(first_line=b"", returncode=1)
    monkeypatch.setattr(rn.subprocess, "Popen", lambda cmd, **kw: proc)
    with pytest.raises(RuntimeError, match="did not start"):
        rn.MicRecorder(Path("mic_record")).start(Path("x.wav"), wait=1)
    assert proc.killed


def test_the_recorder_is_built_once_per_source(tmp_path, monkeypatch):
    src = tmp_path / "mic_record.swift"
    src.write_text("print(1)\n")
    built = []

    def run(cmd, **kw):
        built.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"program")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(rn.subprocess, "run", run)
    exe = rn.recorder_program("swiftc", tmp_path, src)
    assert rn.recorder_program("swiftc", tmp_path, src) == exe and len(built) == 1  # the second call reuses it
    assert built[0] == ["swiftc", "-O", "-o", str(exe), str(src)]
    src.write_text("print(2)\n")
    assert rn.recorder_program("swiftc", tmp_path, src) != exe and len(built) == 2  # an edited source is built again


def test_a_failed_build_is_an_error(tmp_path, monkeypatch):
    src = tmp_path / "mic_record.swift"
    src.write_text("broken\n")
    monkeypatch.setattr(rn.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "error: nope\n"))
    with pytest.raises(RuntimeError, match="nope"):
        rn.recorder_program("swiftc", tmp_path, src)


def test_the_swift_recorder_is_in_the_repo():
    text = rn.SWIFT_SOURCE.read_text(encoding="utf-8")
    assert "AVAudioRecorder" in text and 'print("recording")' in text and "48000" in text


# ---------------------------------------------------------------- the loop

def test_keep_saves_the_take_as_the_scene_clip(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "", scenes=SCENES[:1])  # start, stop, keep (Enter)
    assert (tmp_path / "title.wav").read_bytes() == b"take 1" and status == {"title": True}
    assert not list(tmp_path.glob("*.take.wav")) and played == ["title.take.wav"]
    shown = "\n".join(lines)
    assert "Line 1 of 1" in shown and "Midstory is a chief of staff" in shown and "On screen: the title card" in shown


def test_redo_records_again_and_only_the_kept_take_is_saved(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "r", "", "", "", scenes=SCENES[:1])
    assert rec.started == ["title.take.wav"] * 2 and (tmp_path / "title.wav").read_bytes() == b"take 2"


def test_skip_leaves_no_clip_and_the_next_scene_goes_on(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "s", "", "", "", scenes=SCENES[:2])
    assert not (tmp_path / "title.wav").exists() and (tmp_path / f"{SCENES[1].id}.wav").exists()
    assert status == {SCENES[0].id: False, SCENES[1].id: True}


def test_quit_stops_the_walk(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "q", scenes=SCENES)
    assert rec.started == ["title.take.wav"] and not any(status.values()) and not list(tmp_path.glob("*.take.wav"))


def test_closing_the_input_in_the_middle_quits_and_drops_the_take(tmp_path):
    status, rec, lines, played = run(tmp_path, "", scenes=SCENES[:1])  # Enter to start, then the input ends
    assert rec.stopped >= 1 and not list(tmp_path.glob("*.take.wav")) and status == {"title": False}


def test_existing_clips_are_skipped_unless_redo(tmp_path):
    (tmp_path / "title.m4a").write_bytes(b"old")
    status, rec, lines, played = run(tmp_path, "", "", "", scenes=SCENES[:2])
    assert (tmp_path / "title.m4a").read_bytes() == b"old" and rec.started == [f"{SCENES[1].id}.take.wav"]
    assert "already recorded" in "\n".join(lines)
    status, rec, lines, played = run(tmp_path, "", "", "", scenes=SCENES[:1], redo=True)
    assert (tmp_path / "title.wav").read_bytes() == b"take 1" and not (tmp_path / "title.m4a").exists()  # the new take replaces it


def test_an_old_clip_stays_until_a_new_take_is_kept(tmp_path):
    (tmp_path / "title.wav").write_bytes(b"old")
    run(tmp_path, "", "", "s", scenes=SCENES[:1], redo=True)
    assert (tmp_path / "title.wav").read_bytes() == b"old"


def test_one_scene_only(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "", only="diff", scenes=dv.STORYBOARD)
    assert rec.started == ["diff.take.wav"] and (tmp_path / "diff.wav").exists() and status["title"] is False
    with pytest.raises(ValueError):
        run(tmp_path, only="nope")


def test_an_empty_recording_is_not_kept(tmp_path):
    status, rec, lines, played = run(tmp_path, "", "", "", scenes=SCENES[:1], recorder=FakeRecorder(empty=True))
    assert not (tmp_path / "title.wav").exists() and "Nothing was recorded" in "\n".join(lines)


def test_the_summary_lists_both_kinds():
    lines = []
    rn.summary({"a": True, "b": False}, lines.append)
    assert "Recorded (1): a" in lines[-2] and "Still to record (1): b" in lines[-1]


# ---------------------------------------------------------------- main

def test_main_needs_a_mac_an_out_folder_and_swiftc(tmp_path, monkeypatch):
    lines = []
    assert rn.main(["--out", str(tmp_path)], platform="linux", say=lines.append) == 2 and "macOS only" in lines[-1]
    assert rn.main([], platform="darwin", say=lines.append) == 2 and "--out" in lines[-1]
    assert rn.main(["--out", str(tmp_path), "--scene", "nope"], platform="darwin", say=lines.append) == 2
    monkeypatch.setattr(rn.shutil, "which", lambda name: None)
    assert rn.main(["--out", str(tmp_path)], platform="darwin", say=lines.append) == 2 and "xcode-select" in lines[-1]


def test_main_records_with_the_permission_note_and_a_summary(tmp_path):
    lines = []
    out = tmp_path / "voice"
    code = rn.main(["--out", str(out), "--scene", "undo"], platform="darwin", recorder_factory=FakeRecorder,
                   input_fn=keys("", "", ""), say=lines.append, play=lambda p, s: None)
    assert code == 0 and (out / "undo.wav").exists()
    assert "microphone" in lines[0] and "Terminal" in lines[0]  # told once, at the start
    assert "Still to record" in lines[-1]
