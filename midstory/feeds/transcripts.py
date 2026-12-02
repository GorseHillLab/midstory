"""The transcripts folder feed: copy transcripts an app writes into the home's `feeds/transcripts/`.

Plain code, no AI. Transcripts are untrusted text: they are copied (never run, never followed), and nothing is written outside
`feeds/transcripts/`. Symlinks are never followed; the source is only read.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from midstory.feeds.files import FeedError, atomic_write_bytes, atomic_write_text

SCHEMA = "midstory.transcripts-index/1"
EXTENSIONS = (".md", ".txt", ".vtt", ".srt")
MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 500
MAX_DEPTH = 3


@dataclass
class SyncResult:
    new: list[str] = field(default_factory=list)  # copy names
    changed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (source name, plain reason)
    notes: list[str] = field(default_factory=list)


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 \-_.]", "-", name)


def _clean(text: str) -> str:
    return text.encode("utf-8", "replace").decode("utf-8")


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _walk(root: Path, result: SyncResult) -> list[tuple[str, Path]]:
    """Regular transcript files under `root` as (relative name, path), in a stable order. Skips are noted in `result`."""
    found: list[tuple[str, Path]] = []

    def visit(folder: Path, rel: str, depth: int) -> None:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            result.skipped.append((rel or ".", "the folder could not be read"))
            return
        for name in names:
            label = _clean(f"{rel}/{name}" if rel else name)
            if name.startswith("."):
                result.skipped.append((label, "hidden name"))
                continue
            path = folder / name
            try:
                info = os.lstat(path)
            except OSError:
                result.skipped.append((label, "could not be read"))
                continue
            if stat.S_ISLNK(info.st_mode):
                result.skipped.append((label, "is a symbolic link"))
            elif stat.S_ISDIR(info.st_mode):
                if depth >= MAX_DEPTH:
                    result.skipped.append((label, f"folder is deeper than {MAX_DEPTH} levels"))
                else:
                    visit(path, label, depth + 1)
            elif not stat.S_ISREG(info.st_mode):
                result.skipped.append((label, "is not a regular file"))
            elif not name.lower().endswith(EXTENSIONS):
                result.skipped.append((label, "is not a .md, .txt, .vtt or .srt file"))
            else:
                found.append((label, path))

    visit(root, "", 0)
    return found


def _read_index(path: Path, result: SyncResult) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        files = data["files"]
        if data.get("schema") != SCHEMA or not isinstance(files, dict):
            raise ValueError
        return {k: v for k, v in files.items() if isinstance(v, dict)}
    except (OSError, ValueError, KeyError, TypeError):
        result.notes.append("index.json could not be read, so it was started again; first-seen times were lost.")
        return {}


def _read_source(path: Path) -> bytes | str:
    """The file's bytes, or a plain reason string if it must be skipped."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return "could not be opened"
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            return "is not a regular file"
        if info.st_size > MAX_BYTES:
            return "is larger than 2 MB"
        data = handle.read(MAX_BYTES + 1)
    return "is larger than 2 MB" if len(data) > MAX_BYTES else data


def sync_folder(source: Path, home: Path, *, now: datetime | None = None) -> SyncResult:
    """Copy new or changed transcripts from `source` into `<home>/feeds/transcripts/` and update its index."""
    source, home = Path(source), Path(home)
    now = now or datetime.now(timezone.utc)
    try:
        top = os.lstat(source)
    except OSError:
        raise FeedError("The transcripts folder could not be found; check the folder you set.") from None
    if stat.S_ISLNK(top.st_mode) or not stat.S_ISDIR(top.st_mode):
        raise FeedError("The transcripts folder must be a real folder, not a symbolic link or a file.")

    result = SyncResult()
    dest = home / "feeds" / "transcripts"
    index_path = dest / "index.json"
    files = _read_index(index_path, result)
    by_source = {v.get("source"): name for name, v in files.items()}
    taken = set(files)
    stamp = _stamp(now)

    candidates = _walk(source, result)
    if len(candidates) > MAX_FILES:
        for label, _ in candidates[MAX_FILES:]:
            result.skipped.append((label, f"is past the limit of {MAX_FILES} files in one sync"))
        candidates = candidates[:MAX_FILES]

    for label, path in candidates:
        raw = _read_source(path)
        if isinstance(raw, str):
            result.skipped.append((label, raw))
            continue
        digest = hashlib.sha256(raw).hexdigest()
        copy = by_source.get(label)
        if copy is None:
            copy = _safe_name(path.name)
            if copy in taken:
                stem, dot, ext = copy.rpartition(".")
                short = hashlib.sha256(label.encode("utf-8", "replace")).hexdigest()[:8]
                copy = f"{stem[:100]}-{short}.{ext}"
            taken.add(copy)
            by_source[label] = copy
        entry = files.get(copy)
        if entry is not None and entry.get("sha256") == digest and (dest / copy).is_file():
            entry["last_seen"] = stamp
            result.unchanged.append(copy)
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
            result.notes.append(f"{label} is not valid UTF-8; unreadable bytes were replaced with a replacement character.")
        atomic_write_text(dest / copy, text)
        if entry is None:
            files[copy] = {"source": label, "sha256": digest, "size": len(raw), "first_seen": stamp, "last_seen": stamp}
            result.new.append(copy)
        else:
            entry.update(sha256=digest, size=len(raw), last_seen=stamp)
            result.changed.append(copy)

    index = {"schema": SCHEMA, "files": dict(sorted(files.items()))}
    atomic_write_bytes(index_path, (json.dumps(index, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))
    return result
