"""tools/record_narration.py: the ffmpeg commands, and the keep, redo, skip and quit loop, with a fake recorder and fake input.

No microphone, no ffmpeg run and no playback: the recorder, the input and the player are replaced.
"""

import importlib.util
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

def test_record_command_is_mono_48k_wav_from_the_chosen_microphone(tmp_path):
    cmd = rn.record_command("ffmpeg", 2, tmp_path / "title.wav")
    assert cmd[:1] == ["ffmpeg"] and cmd[cmd.index("-f") + 1] == "avfoundation" and cmd[cmd.index("-i") + 1] == ":2"
    assert cmd[cmd.index("-ac") + 1] == "1" and cmd[cmd.index("-ar") + 1] == "48000" and cmd[-1] == str(tmp_path / "title.wav")


def test_list_devices_command():
    cmd = rn.list_devices_command("ffmpeg")
    assert cmd[cmd.index("-f") + 1] == "avfoundation" and "-list_devices" in cmd and cmd[-2:] == ["-i", ""]


def test_the_recorder_stops_ffmpeg_by_sending_q(monkeypatch):
    sent = []

    class Proc:
        returncode = 0
        stderr = None

        class stdin:
            write = staticmethod(lambda b: sent.append(b))
            flush = staticmethod(lambda: None)
            close = staticmethod(lambda: sent.append("closed"))

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return None  # still recording; x.wav never fills, so start() waits out its short limit

    monkeypatch.setattr(rn.subprocess, "Popen", lambda cmd, **kw: Proc())
    r = rn.FfmpegRecorder("ffmpeg", 0)
    r.start(Path("x.wav"), wait=0.1)
    r.stop()
    assert sent == [b"q", "closed"]
    r.stop()  # a second stop does nothing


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

def test_main_needs_a_mac_and_an_out_folder(tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(rn.demo_video, "find_ffmpeg", lambda given=None: "/x/ffmpeg")
    assert rn.main(["--out", str(tmp_path)], platform="linux", say=lines.append) == 2 and "macOS only" in lines[-1]
    assert rn.main([], platform="darwin", say=lines.append) == 2 and "--out" in lines[-1]
    assert rn.main(["--out", str(tmp_path), "--scene", "nope"], platform="darwin", say=lines.append) == 2


def test_main_records_with_the_permission_note_and_a_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(rn.demo_video, "find_ffmpeg", lambda given=None: "/x/ffmpeg")
    lines = []
    made = []

    def factory(ffmpeg, device):
        made.append((ffmpeg, device))
        return FakeRecorder()

    out = tmp_path / "voice"
    code = rn.main(["--out", str(out), "--scene", "undo", "--device", "3"], platform="darwin", recorder_factory=factory,
                   input_fn=keys("", "", ""), say=lines.append, play=lambda p, s: None)
    assert code == 0 and made == [("/x/ffmpeg", 3)] and (out / "undo.wav").exists()
    assert "microphone" in lines[0] and "Terminal" in lines[0]  # told once, at the start
    assert "Still to record" in lines[-1]


def test_list_devices_runs_ffmpegs_list_and_records_nothing(monkeypatch):
    monkeypatch.setattr(rn.demo_video, "find_ffmpeg", lambda given=None: "/x/ffmpeg")
    calls = []

    class Done:
        stderr, stdout = "[AVFoundation] [0] Example Microphone", ""

    monkeypatch.setattr(rn.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done())
    lines = []
    assert rn.main(["--list-devices"], platform="darwin", say=lines.append) == 0
    assert calls == [rn.list_devices_command("/x/ffmpeg")] and "Example Microphone" in lines[-1]


def test_start_returns_once_sound_reaches_the_file(tmp_path, monkeypatch):
    dest = tmp_path / "take.wav"

    class Proc:
        def poll(self):
            dest.write_bytes(b"\0" * 8192)  # the microphone opened: samples are arriving
            return None

    monkeypatch.setattr(rn.subprocess, "Popen", lambda cmd, **kw: Proc())
    started = rn.time.time()
    rn.FfmpegRecorder("ffmpeg", 0).start(dest, wait=5)
    assert rn.time.time() - started < 1
