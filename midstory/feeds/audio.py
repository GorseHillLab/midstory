"""The audio-file fallback: turn recordings dropped in a folder into transcripts, on this computer.

Plain code, no AI, no network. Each audio file is handed to a speech-to-text program already installed on this machine
(never a shell, always an argument list); the text it writes goes to `<home>/feeds/audio-transcripts/`, and the existing
transcripts sync (`sync_folder`) carries it into the home from there. The recordings are only ever read: never changed, moved,
deleted or sent anywhere. What the engine writes is untrusted text and is stored as plain data.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from midstory.feeds.files import FeedError, atomic_write_bytes
from midstory.feeds.transcripts import AUDIO_FOLDER_NAME, _safe_name

SCHEMA = "midstory.audio/1"
EXTENSIONS = (".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus", ".webm", ".mp4")
OUTPUT_EXTENSIONS = ("txt", "vtt", "srt", "json")  # in order of preference
DEFAULT_PER_TICK = 3
DEFAULT_MAX_MB = 1000
MAX_TRIES = 3
SETTLE_SECONDS = 10
MAX_TRANSCRIPT_BYTES = 2 * 1024 * 1024  # the transcripts sync skips anything larger
BASE_TIMEOUT = 120  # seconds, plus PER_MB for each megabyte of audio, up to the cap
PER_MB = 10
MAX_TIMEOUT = 2 * 60 * 60

# (program, arguments); `{model}` is filled from MIDSTORY_WHISPER_MODEL or the `whisper_model` setting.
ENGINES = (
    ("parakeet-mlx", ["{input}", "--output-dir", "{output_dir}", "--output-format", "txt"]),
    ("mlx_whisper", ["{input}", "--output-dir", "{output_dir}", "--output-format", "txt"]),
    ("whisper-cli", ["-m", "{model}", "-f", "{input}", "-otxt", "-of", "{output_dir}/transcript"]),
    ("whisper", ["{input}", "--output_dir", "{output_dir}", "--output_format", "txt"]),
)


@dataclass
class Engine:
    name: str
    command: list[str]  # still holding `{input}` and `{output_dir}`


@dataclass
class AudioResult:
    engine: str | None = None
    lines: list[str] = field(default_factory=list)  # one plain line per file
    transcribed: list[str] = field(default_factory=list)  # transcript file names written
    notes: list[str] = field(default_factory=list)
    failed: int = 0  # files the engine was run on this time and failed
    busy: bool = False  # another run held the lock, so this one did nothing (not a failure)


# ------------------------------------------------------------------ settings and engines


def install_hint() -> str:
    if sys.platform == "darwin":
        return "on a Mac, `uv tool install parakeet-mlx` is the easiest"
    return "`uv tool install openai-whisper` is the easiest"


def no_engine_sentence() -> str:
    return f"No speech-to-text program was found on this computer, so audio files wait; install one ({install_hint()})."


def read_settings(home: Path) -> dict:
    """The `[audio]` table of config.toml: `command`, `whisper_model`, `max_files_per_tick`, `max_mb`. Checked here, read-only."""
    from midstory import config

    table = config.load(home).extra.get("audio", {})
    if not isinstance(table, dict):
        raise FeedError("In config.toml, [audio] must be a table; fix it and try again.")
    for key in table:
        if key not in ("command", "whisper_model", "max_files_per_tick", "max_mb"):
            raise FeedError(f'In config.toml, [audio] has an unknown key "{key}"; check the spelling or remove it.')
    command = table.get("command")
    if command is not None:
        if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
            raise FeedError('In config.toml, command in [audio] must be a list of text values such as ["my-stt", "{input}"].')
        joined = "\0".join(command)
        if "{input}" not in joined or "{output_dir}" not in joined:
            raise FeedError("In config.toml, command in [audio] must contain {input} and {output_dir}.")
    if not isinstance(table.get("whisper_model", ""), str):
        raise FeedError("In config.toml, whisper_model in [audio] must be text.")
    for key in ("max_files_per_tick", "max_mb"):
        v = table.get(key, 1)
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise FeedError(f"In config.toml, {key} in [audio] must be a whole number, 1 or more.")
    return dict(table)


NEEDS_MODEL = "whisper-cli was found but needs a model file; set MIDSTORY_WHISPER_MODEL to its path, or whisper_model in [audio]."


def find_engine(settings: dict | None = None) -> tuple[Engine | None, str | None]:
    """The engine to use, or (None, a plain reason). An explicit command in the settings always wins."""
    settings = settings or {}
    command = settings.get("command")
    if command:
        path = shutil.which(command[0])
        if path is None:
            return None, f"The speech-to-text command set in config.toml ({command[0]}) was not found on this computer."
        return Engine(os.path.basename(command[0]), [path, *command[1:]]), None
    model = os.environ.get("MIDSTORY_WHISPER_MODEL") or settings.get("whisper_model") or ""
    saw_cli = False
    for name, args in ENGINES:
        path = shutil.which(name)
        if path is None:
            continue
        if "{model}" in args:
            if not model or not Path(model).expanduser().is_file():
                saw_cli = True
                continue
            args = [str(Path(model).expanduser()) if a == "{model}" else a for a in args]
        return Engine(name, [path, *args]), None
    if saw_cli:
        return None, NEEDS_MODEL
    return None, no_engine_sentence()


# ------------------------------------------------------------------ the drop folder and its state


def audio_folder(home: Path) -> Path | None:
    try:
        value = json.loads((Path(home) / "state" / "sources.json").read_text(encoding="utf-8")).get("audio_folder")
    except (OSError, ValueError, AttributeError):
        return None
    return Path(value) if isinstance(value, str) and value else None


def output_folder(home: Path) -> Path:
    return Path(home) / "feeds" / AUDIO_FOLDER_NAME


def _state_path(home: Path) -> Path:
    return Path(home) / "state" / "audio.json"


def _read_state(home: Path) -> dict:
    try:
        data = json.loads(_state_path(home).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        data = {}
    return {"schema": SCHEMA, **{k: data[k] if isinstance(data.get(k), dict) else {} for k in ("files", "done", "failed")}}


def _write_state(home: Path, state: dict) -> None:
    atomic_write_bytes(_state_path(home), (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def timeout_for(size: int) -> int:
    return int(min(MAX_TIMEOUT, BASE_TIMEOUT + PER_MB * size / (1024 * 1024)))


# ------------------------------------------------------------------ running an engine


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        proc.kill()


def run_engine(engine: Engine, audio: Path, out_dir: Path, timeout: float) -> tuple[bool, str]:
    argv = [a.replace("{input}", str(audio)).replace("{output_dir}", str(out_dir)) for a in engine.command]
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=out_dir,
            start_new_session=True,  # output is never used, so it is not held in memory
        )
    except OSError:
        return False, "the speech-to-text program could not be started"
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return False, f"the speech-to-text program ran past its time limit ({int(timeout)} seconds) and was stopped"
    if proc.returncode != 0:
        return False, f"the speech-to-text program stopped with an error (code {proc.returncode})"
    return True, ""


def read_output(out_dir: Path) -> tuple[str, str] | str:
    """(extension, text) from what the engine wrote, or a plain reason string."""
    found: dict[str, Path] = {}
    for p in sorted(out_dir.iterdir()):
        ext = p.suffix.lower().lstrip(".")
        if ext in OUTPUT_EXTENSIONS and p.is_file() and not p.is_symlink():
            found.setdefault(ext, p)
    for ext in OUTPUT_EXTENSIONS:
        if ext not in found:
            continue
        try:
            if found[ext].stat().st_size > MAX_TRANSCRIPT_BYTES:
                return "the transcript is larger than 2 MB"
            text = found[ext].read_bytes().decode("utf-8", errors="replace")
        except OSError:
            return "the transcript could not be read"
        if ext == "json":
            try:
                data = json.loads(text)
                if isinstance(data.get("text"), str):
                    text = data["text"]
                else:
                    text = "\n".join(str(s.get("text", "")).strip() for s in data.get("segments", []) if isinstance(s, dict))
            except (ValueError, AttributeError, TypeError):
                return "the transcript was not readable"
            ext = "txt"
        if not text.strip():
            return "the transcript was empty"
        return ext, text
    return "the speech-to-text program wrote no transcript"


# The names this module had before they were public (kept so nothing that used them breaks).
_run_engine = run_engine
_read_output = read_output


# ------------------------------------------------------------------ the run


def _plain(text: str) -> str:
    """A file name for the screen and the state: control characters become a visible `?`."""
    return "".join("?" if unicodedata.category(c) == "Cc" else c for c in text)


def _candidates(folder: Path, result: AudioResult, max_bytes: int, now: datetime) -> list[tuple[str, Path, os.stat_result]]:
    """Regular audio files directly in `folder` that are ready; each skip is a line with its reason."""
    ready = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        raise FeedError("The audio folder could not be read; check the folder you set.") from None
    for name in names:
        if name.startswith(".") or not name.lower().endswith(EXTENSIONS):
            continue
        label = _plain(name.encode("utf-8", "replace").decode("utf-8"))
        path = folder / name
        try:
            info = os.lstat(path)
        except OSError:
            result.lines.append(f"{label}: skipped, could not be read")
            continue
        if stat.S_ISLNK(info.st_mode):
            result.lines.append(f"{label}: skipped, is a symbolic link")
        elif not stat.S_ISREG(info.st_mode):
            result.lines.append(f"{label}: skipped, is not a regular file")
        elif info.st_size > max_bytes:
            result.lines.append(f"{label}: skipped, is larger than {max_bytes // (1024 * 1024)} MB")
        elif now.timestamp() - info.st_mtime < SETTLE_SECONDS:
            result.lines.append(f"{label}: skipped for now, it was changed in the last {SETTLE_SECONDS} seconds (still being written?)")
        else:
            ready.append((label, path, info))
    return ready


def _output_name(home: Path, stem: str, ext: str, sha: str, done: dict) -> str:
    """A transcript name not used by another recording, nor by a transcript from the main transcripts folder."""
    ours = {v.get("output"): k for k, v in done.items()}
    try:
        index = json.loads((Path(home) / "feeds" / "transcripts" / "index.json").read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError, AttributeError):
        index = {}
    name = f"{_safe_name(stem)[:100]}.{ext}"
    if (name in ours and ours[name] != sha) or (name in index and name not in ours):
        name = f"{_safe_name(stem)[:100]}-{sha[:8]}.{ext}"
    return name


@contextlib.contextmanager
def _run_lock(home: Path):
    """A non-blocking lock on `state/audio.lock` for a whole run; yields False when another run holds it."""
    path = Path(home) / "state" / "audio.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)  # closing releases the lock


def run(home: Path, folder: Path, *, settings: dict | None = None, limit: int | None = None, now: datetime | None = None,
        timeout: float | None = None) -> AudioResult:
    """Transcribe new audio files in `folder`, at most `limit` of them. Returns one line per file; never deletes anything.

    Only one run at a time per home: if another holds the lock, this one does nothing and says so in `notes`.
    """
    with _run_lock(Path(home)) as got:
        if not got:
            return AudioResult(notes=["Another audio run is already running, so this one did nothing."], busy=True)
        return _run_locked(home, folder, settings=settings, limit=limit, now=now, timeout=timeout)


def _run_locked(home: Path, folder: Path, *, settings: dict | None, limit: int | None, now: datetime | None,
                timeout: float | None) -> AudioResult:
    home, folder = Path(home), Path(folder)
    now = now or datetime.now(timezone.utc)
    settings = settings if settings is not None else read_settings(home)
    result = AudioResult()
    try:
        top = os.lstat(folder)
    except OSError:
        raise FeedError("The audio folder could not be found; check the folder you set.") from None
    if stat.S_ISLNK(top.st_mode) or not stat.S_ISDIR(top.st_mode):
        raise FeedError("The audio folder must be a real folder, not a symbolic link or a file.")

    max_bytes = int(settings.get("max_mb", DEFAULT_MAX_MB)) * 1024 * 1024
    ready = _candidates(folder, result, max_bytes, now)
    state = _read_state(home)
    engine, problem = find_engine(settings)
    result.engine = engine.name if engine else None
    stamp = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cache = {k: v for k, v in state["files"].items() if k in {label for label, _, _ in ready}}
    state["files"] = cache
    attempts = 0
    for label, path, info in ready:
        known = cache.get(label)
        if known and known.get("size") == info.st_size and known.get("mtime_ns") == info.st_mtime_ns:
            sha = known["sha256"]
        else:
            try:
                sha = _sha256(path)
                after = os.lstat(path)
            except OSError:
                result.lines.append(f"{label}: skipped, could not be read")
                continue
            if (after.st_size, after.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
                result.lines.append(f"{label}: skipped for now, it is still being written")
                continue
            cache[label] = {"size": info.st_size, "mtime_ns": info.st_mtime_ns, "sha256": sha}
        if sha in state["done"]:
            result.lines.append(f"{label}: already transcribed as {state['done'][sha]['output']}")
            continue
        failed = state["failed"].get(sha, {})
        if failed.get("tries", 0) >= MAX_TRIES:
            result.lines.append(f"{label}: gave up after {MAX_TRIES} tries; last problem: {failed.get('reason', 'unknown')}")
            continue
        if engine is None:
            continue
        if limit is not None and attempts >= limit:
            result.lines.append(f"{label}: waiting, the limit of {limit} files for one run was reached")
            continue
        attempts += 1
        with tempfile.TemporaryDirectory(prefix="midstory-audio-") as tmp:
            out_dir = Path(tmp)
            ok, reason = run_engine(engine, path, out_dir, timeout if timeout is not None else timeout_for(info.st_size))
            output = read_output(out_dir) if ok else reason
        if isinstance(output, str):
            tries = failed.get("tries", 0) + 1
            result.failed += 1
            state["failed"][sha] = {"source": label, "tries": tries, "reason": output, "last": stamp}
            tail = "will try again later" if tries < MAX_TRIES else "giving up"
            result.lines.append(f"{label}: failed ({output}); try {tries} of {MAX_TRIES}, {tail}")
            continue
        ext, text = output
        name = _output_name(home, Path(label).stem, ext, sha, state["done"])
        atomic_write_bytes(output_folder(home) / name, text.encode("utf-8"))
        state["done"][sha] = {"source": label, "output": name, "at": stamp, "engine": engine.name}
        state["failed"].pop(sha, None)
        result.transcribed.append(name)
        result.lines.append(f"{label}: transcribed as {name}")
    if engine is None:
        result.notes.append(problem or no_engine_sentence())
    _write_state(home, state)
    return result


def doctor_line(home: Path) -> tuple[bool | None, str] | None:
    """For `doctor`: (True, line) naming the engine, (None, note) when none is found, or None when no audio folder is set."""
    folder = audio_folder(home)
    if folder is None:
        return None
    try:
        engine, problem = find_engine(read_settings(home))
    except FeedError as exc:
        return False, str(exc)
    if engine is None:
        return None, f"Audio files in {folder} can't be transcribed yet. {problem}"
    return True, f"Audio files in {folder} are transcribed on this computer with {engine.name}."
