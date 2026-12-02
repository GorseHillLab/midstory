"""Staging (CONTRACTS.md section 3, step 2): plain code, no AI.

Makes a fresh run folder outside the home and the notes root and copies the job's declared inputs into `inputs/<kind>/`:
regular, non-hidden `.md`, `.txt`, `.vtt` and `.srt` files only, never through a symlink. Notes come through the storage
interface only; the hash of each staged note is kept as the `base` a later `replace` needs. A run whose inputs exceed the
size cap is refused, not cut.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import itemnotes, jobstate
from midstory.asks import Ask
from midstory.config import Config
from midstory.errors import MidstoryError
from midstory.manifest import Job, Module
from midstory.names import fold
from midstory.storage import Storage

EXTENSIONS = (".md", ".txt", ".vtt", ".srt")
MAX_FILE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_INPUT_MB = 5.0
FIRST_RUN_DAYS = 2


class StagingError(MidstoryError):
    """The inputs could not be staged (too big, an unsafe run folder). The message is one plain sentence."""


@dataclass
class Staged:
    run_dir: Path
    files: dict[str, list[str]] = field(default_factory=dict)  # input kind -> paths relative to run_dir
    bases: dict[str, str] = field(default_factory=dict)  # note path (relative to the notes root) -> SHA-256
    total_bytes: int = 0
    requests: list[str] = field(default_factory=list)  # ids of the reword requests shown to the job
    stale_requests: list[str] = field(default_factory=list)  # ids of requests whose line is gone (not shown)

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in self.files.items()}


def default_cache_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "midstory" / "runs"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / ".cache"
    return base / "midstory" / "runs"


def max_input_bytes(config: Config) -> int:
    section = config.extra.get("runner", {})
    value = section.get("max_input_mb", DEFAULT_MAX_INPUT_MB) if isinstance(section, dict) else DEFAULT_MAX_INPUT_MB
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise StagingError("In config.toml, max_input_mb in [runner] must be a number above 0.")
    return int(value * 1024 * 1024)


REFUSED_NAMES = frozenset(fold(n) for n in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", "SKILL.md"))


def _allowed_name(name: str) -> bool:
    return not name.startswith(".") and name.lower().endswith(EXTENSIONS) and fold(name) not in REFUSED_NAMES


def _read_regular(path: Path) -> bytes | None:
    """The bytes of a regular file, never through a symlink; None if it is anything else or too big."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE_BYTES:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(MAX_FILE_BYTES + 1)
        return data if len(data) <= MAX_FILE_BYTES else None
    except OSError:
        return None
    finally:
        os.close(fd)


def _real_dir(path: Path) -> bool:
    """True if `path` is a real folder (not a symlink)."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _inside(path: Path, other: Path) -> bool:
    a, b = os.path.realpath(path), os.path.realpath(other)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def _parse_stamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


class _Stager:
    def __init__(self, run_dir: Path, limit: int) -> None:
        self.s = Staged(run_dir)
        self.limit = limit
        self._seen: set[str] = set()

    def put(self, kind: str, rel: str, data: bytes) -> None:
        """Write one file under inputs/<kind>/; counts it toward the cap (refusing, not cutting)."""
        parts = rel.split("/")
        if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            return
        key = f"{kind}/{rel}"
        if key in self._seen:
            return
        self._seen.add(key)
        self.s.total_bytes += len(data)
        if self.s.total_bytes > self.limit:
            raise StagingError(
                "The inputs for this job are bigger than the limit in max_input_mb, so the run was not started; "
                "nothing was cut. Raise the limit in [runner] or use fewer inputs."
            )
        dest = self.s.run_dir / "inputs" / kind / rel
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        self.s.files.setdefault(kind, []).append(f"inputs/{kind}/{rel}")


def _stage_transcripts(st: _Stager, home: Path, cutoff: datetime) -> None:
    folder = home / "feeds" / "transcripts"
    if not (_real_dir(home / "feeds") and _real_dir(folder)):
        return
    try:
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        entries = index["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    if not isinstance(entries, dict):
        return
    for name in sorted(entries):
        entry = entries[name]
        seen = _parse_stamp(entry.get("first_seen")) if isinstance(entry, dict) else None
        if seen is None or seen <= cutoff or "/" in name or not _allowed_name(name):
            continue
        data = _read_regular(folder / name)
        if data is not None:
            st.put("transcripts", name, data)


def _stage_calendar(st: _Stager, home: Path) -> None:
    folder = home / "feeds" / "calendar"
    if not (_real_dir(home / "feeds") and _real_dir(folder)):
        return
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for name in names:
        if _allowed_name(name):
            data = _read_regular(folder / name)
            if data is not None:
                st.put("calendar", name, data)


def _stage_notes(st: _Stager, storage: Storage, folder: str) -> None:
    for path in storage.list(folder, "**/*.md"):
        if not _allowed_name(path.rsplit("/", 1)[-1]):
            continue
        try:
            note = storage.read(path)
        except MidstoryError:
            continue  # a note the storage layer refuses to read (bad encoding, odd name) is left out
        if note is None or len(note.data) > MAX_FILE_BYTES:
            continue
        st.s.bases[note.path] = note.sha256
        st.put("notes", note.path, note.data)


def _own_answers_text(home: Path, module: str) -> str:
    done = home / "asks" / "done"
    rows: list[tuple[str, str]] = []
    try:
        names = sorted(os.listdir(done))
    except OSError:
        return ""
    for name in names:
        if not name.endswith(".json") or name.startswith("."):
            continue
        raw = _read_regular(done / name)
        if raw is None:
            continue
        try:
            ask = Ask.load(json.loads(raw.decode("utf-8")))
        except Exception:  # an unreadable ask file is left out, never fatal
            continue
        a = ask.answer
        if ask.module != module or a is None or a.dismissed or a.expired or ask.is_card:
            continue
        label = next((o.label for o in ask.options if o.id == a.option), None) if a.option else None
        lines = [f"Question: {ask.title}"]
        if label:
            lines.append(f"Chosen: {label}")
        if a.text:
            lines.append(f"Written reply: {a.text}")
        lines.append(f"Date: {a.at}")
        rows.append((a.at, "\n".join(lines)))
    rows.sort(key=lambda r: r[0])
    return "\n\n".join(r[1] for r in rows)


def stage(
    home: Path,
    job: Job,
    modules: dict[str, Module],
    config: Config,
    storage: Storage,
    run_id: str,
    cache_dir: Path | None,
    now: datetime,
) -> Staged:
    """Make `cache_dir/<run_id>/` and copy the job's inputs into it. Raises StagingError if they are over the cap."""
    home = Path(home)
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    limit = max_input_bytes(config)
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    run_dir = cache_dir / run_id
    for guarded in (home, config.notes_root):
        if _inside(run_dir, guarded) or _inside(guarded, run_dir):
            raise StagingError("The run folder would be inside your home or notes folder, so the run was not started.")
    run_dir.mkdir(mode=0o700)
    os.chmod(run_dir, 0o700)
    st = _Stager(run_dir, limit)
    last_success = jobstate.last_success(home, job.full_id)
    cutoff = last_success if last_success is not None else now - timedelta(days=FIRST_RUN_DAYS)
    try:
        for inp in job.inputs:
            kind = "own_answers" if inp == "own_answers" else inp.split(":", 1)[0]
            (run_dir / "inputs" / kind).mkdir(parents=True, exist_ok=True, mode=0o700)
            st.s.files.setdefault(kind, [])
            if inp == "transcripts":
                _stage_transcripts(st, home, cutoff.astimezone(timezone.utc))
            elif inp == "calendar":
                _stage_calendar(st, home)
            elif inp.startswith("notes:"):
                _stage_notes(st, storage, inp[len("notes:"):])
            elif inp == "requests":
                text, st.s.requests, st.s.stale_requests = itemnotes.stage_requests(home, storage, job.module)
                if text:
                    st.put("requests", "requests.txt", text.encode("utf-8"))
            elif inp == "own_answers":
                text = _own_answers_text(home, job.module)
                if text:
                    st.put("own_answers", "answers.txt", text.encode("utf-8"))
    except BaseException:
        import shutil

        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    return st.s
