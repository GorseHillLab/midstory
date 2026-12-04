#!/usr/bin/env python3
"""record_narration: record the demo video's voiceover, one clip per scene, in the terminal. Standard library and Swift.

  uv run python tools/record_narration.py --out DIR [--scene ID] [--redo]

For each scene of the demo video (the list lives in tools/demo_video.py, STORYBOARD) it shows the scene's number, what is on
screen and the line to read. You press Enter to start, read the line, press Enter to stop. The clip is played back, and you keep
it, redo it, skip the scene or quit. Clips are saved as DIR/<scene id>.wav (mono, 48 kHz, 24-bit); `demo_video.py --narration
DIR` uses them. Scenes that already have a clip are skipped unless you pass --redo. A clip is only replaced when you keep a new
take.

It records with macOS's own recorder (tools/mic_record.swift, built with swiftc the first time into a temporary folder; swiftc
comes with Apple's command line tools, the ones git uses), from the input chosen in System Settings, Sound, Input. Not ffmpeg:
its Mac capture keeps one chunk of sound at a time and loses about one in eight when it falls behind, which sounds like pops.
Nothing is written inside the repository unless you choose a folder there with --out, and nothing is sent anywhere. The first
time, macOS asks whether your terminal app may use the microphone; say yes (System Settings, Privacy & Security, Microphone, if
you said no by mistake).

Exit codes: 0 done (or quit), 1 a recording failed, 2 usage error (or not macOS, or no swiftc).
"""
from __future__ import annotations

import argparse
import hashlib
import select
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_video  # noqa: E402  (the one place the scenes and their lines live)

AUDIO_EXTS = demo_video.AUDIO_EXTS
SWIFT_SOURCE = Path(__file__).resolve().parent / "mic_record.swift"
MIC_NOTE = ("The first time, macOS asks whether your terminal app (Terminal, or the editor you run this in) may use the "
            "microphone. Say yes, then redo that first take. If you said no by mistake: System Settings, Privacy & Security, "
            "Microphone, and switch that app on. It records from the input chosen in System Settings, Sound, Input.")


def compile_command(swiftc: str, src: Path, exe: Path) -> list[str]:
    return [swiftc, "-O", "-o", str(exe), str(src)]


def recorder_program(swiftc: str, cache: Path | None = None, src: Path = SWIFT_SOURCE) -> Path:
    """Build mic_record.swift once (named by the source's hash, so an edited source is built again) and return the program."""
    exe = (cache or Path(tempfile.gettempdir())) / f"midstory-mic-record-{hashlib.sha256(src.read_bytes()).hexdigest()[:12]}"
    if not exe.exists():
        done = subprocess.run(compile_command(swiftc, src, exe), capture_output=True, text=True)  # noqa: S603
        if done.returncode != 0 or not exe.exists():
            raise RuntimeError("could not build the recorder: " + (done.stderr.strip().splitlines() or ["no message"])[-1])
    return exe


class MicRecorder:
    """Runs mic_record on one take: start() returns once it says "recording"; stop() sends `q` and waits for it to finish."""

    def __init__(self, program: Path) -> None:
        self.program = program
        self.proc: subprocess.Popen | None = None

    def start(self, dest: Path, wait: float = 10.0) -> None:
        self.proc = subprocess.Popen([str(self.program), str(dest)], stdin=subprocess.PIPE,  # noqa: S603
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ready, _, _ = select.select([self.proc.stdout], [], [], wait)
        if not ready or self.proc.stdout.readline().strip() != b"recording":
            proc, self.proc = self.proc, None
            proc.kill()
            proc.wait()
            err = (proc.stderr.read().decode("utf-8", "replace").strip().splitlines() or ["it did not say so in time"])[-1]
            raise RuntimeError(f"the microphone did not start: {err}")

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.write(b"q")
            proc.stdin.flush()
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass  # it already ended; its exit code says why
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
        if proc.returncode != 0:
            err = (proc.stderr.read().decode("utf-8", "replace").strip().splitlines() or ["no message"])[-1] if proc.stderr else "no message"
            raise RuntimeError(f"the recorder stopped with an error: {err}")


def existing_clip(out: Path, scene_id: str) -> Path | None:
    """The clip already saved for a scene, in any of the formats the video tool reads."""
    for f in sorted(out.iterdir()) if out.is_dir() else []:
        if f.is_file() and f.stem == scene_id and f.suffix.lower() in AUDIO_EXTS:
            return f
    return None


def show_scene(scene, number: int, total: int, say) -> None:
    say("")
    say("=" * 64)
    say(f"  Line {number} of {total}  -  {scene.id}")
    if scene.shows:
        say(f"  On screen: {scene.shows}")
    say("=" * 64)
    say("")
    for line in textwrap.wrap(scene.caption, 56):
        say("    " + line)
    say("")


def play_clip(path: Path, say, afplay: str | None = None) -> None:
    afplay = shutil.which("afplay") if afplay is None else afplay
    if not afplay:
        say("(No afplay here, so no playback. Listen to the file yourself if you like.)")
        return
    subprocess.run([afplay, str(path)], check=False)  # noqa: S603


def record_all(scenes, out: Path, recorder, *, redo: bool = False, only: str | None = None, input_fn=input, say=print,
               play=play_clip) -> dict[str, bool]:
    """Walk the scenes. Returns {scene id: has a clip}. The recorder needs start(dest) and stop(); `input_fn` and `play` can be
    replaced in tests. A new take goes to a temporary file and replaces the clip only when you keep it."""
    ids = [s.id for s in scenes]
    if only is not None and only not in ids:
        raise ValueError(f"no scene called {only!r}")
    out.mkdir(parents=True, exist_ok=True)
    quit_now = False
    for number, scene in enumerate(scenes, 1):
        if quit_now:
            break
        if only is not None and scene.id != only:
            continue
        have = existing_clip(out, scene.id)
        if have is not None and not redo and only is None:
            say(f"{scene.id}: already recorded ({have.name}); skipped. Use --redo to record it again.")
            continue
        while True:
            show_scene(scene, number, len(scenes), say)
            take = out / f"{scene.id}.take.wav"
            try:
                input_fn("Press Enter to start recording.  ")
                recorder.start(take)
                input_fn("Recording: read the line now. Press Enter when you have finished.  ")
            except (EOFError, KeyboardInterrupt):
                recorder.stop()
                take.unlink(missing_ok=True)
                quit_now = True
                break
            recorder.stop()
            if not take.exists() or take.stat().st_size == 0:
                say("Nothing was recorded. Check the input in System Settings, Sound, and the permission note above.")
                take.unlink(missing_ok=True)
                answer = "r"
            else:
                play(take, say)
                try:
                    answer = input_fn("Enter = keep, r = redo, s = skip, q = quit:  ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    answer = "q"
            if answer == "r":
                take.unlink(missing_ok=True)
                continue
            if answer == "s":
                take.unlink(missing_ok=True)
                break
            if answer == "q":
                take.unlink(missing_ok=True)
                quit_now = True
                break
            if have is not None:
                have.unlink()  # the new take replaces the old clip, whatever its format
            take.replace(out / f"{scene.id}.wav")
            say(f"Saved {scene.id}.wav")
            break
    return {i: existing_clip(out, i) is not None for i in ids}


def summary(status: dict[str, bool], say=print) -> None:
    say("")
    done = [i for i, ok in status.items() if ok]
    left = [i for i, ok in status.items() if not ok]
    say(f"Recorded ({len(done)}): " + (", ".join(done) or "none"))
    say(f"Still to record ({len(left)}): " + (", ".join(left) or "none"))


def main(argv: list[str] | None = None, *, platform: str | None = None, recorder_factory=None, input_fn=input, say=print,
         play=play_clip) -> int:
    p = argparse.ArgumentParser(prog="record_narration", description="Record the demo video's voiceover, one clip per scene.")
    p.add_argument("--out", help="the folder for the clips (not inside the repository; it is created if needed)")
    p.add_argument("--scene", metavar="ID", help="record only this scene's line")
    p.add_argument("--redo", action="store_true", help="record scenes that already have a clip too")
    args = p.parse_args(argv)
    if (platform or sys.platform) != "darwin":
        say("record_narration works on macOS only (it records with macOS's own recorder). Record on a Mac, or record the lines "
            "any other way and name each file <scene id>.wav or .m4a.")
        return 2
    if not args.out:
        say("--out DIR is required (a folder outside the repository, for example ~/Movies/midstory-narration).")
        return 2
    scenes = demo_video.STORYBOARD
    if args.scene and args.scene not in [s.id for s in scenes]:
        say(f"No scene called {args.scene!r}. The scenes are: " + ", ".join(s.id for s in scenes))
        return 2
    swiftc = shutil.which("swiftc")
    if recorder_factory is None and not swiftc:
        say("No swiftc found. It comes with Apple's command line tools: run  xcode-select --install")
        return 2
    out = Path(args.out).expanduser().resolve()
    say(MIC_NOTE)
    try:
        recorder = recorder_factory() if recorder_factory else MicRecorder(recorder_program(swiftc))
        status = record_all(scenes, out, recorder, redo=args.redo, only=args.scene, input_fn=input_fn, say=say, play=play)
    except RuntimeError as exc:
        say(f"record_narration: {exc}")
        return 1
    summary(status, say)
    return 0


if __name__ == "__main__":
    sys.exit(main())
