"""Plain-file storage backend: the v0.1 backend for the storage interface (CONTRACTS.md section 2).

`read`, `list` and `check` never change anything on disk. `apply`, `undo`, `history`, `recover` and `prune` are in
`changes.py` (lock, writer claim, journal, quiet hours and kill switches).

Path identity: each segment is matched against its folder's listing by NFC and case-folding (`names.match_name`). One match
uses the name on disk; none means new; two or more are refused. Every existing segment is checked with `lstat`: symlinks,
hard-linked files, special files and cloud placeholders are refused.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from midstory.errors import ProposalError, Refused
from midstory.names import fold, match_name
from midstory.policy import WritePolicy
from midstory.proposal import HEADING, Proposal, ends_in_unsafe_fence, executable_grew, executable_problem, path_problem, validate
from midstory.storage.changes import ChangesMixin
from midstory.storage import (
    Note,
    Plan,
    PlannedOp,
    Refusal,
    Storage,
    compute_plan_sha256,
)

DATALESS = 0x40000000  # macOS st_flags bit for a file whose contents live only in the cloud
BOM = "﻿"
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
_FM_CLOSE = ("---", "...")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def match_name_unique(wanted: str, names: list[str], what: str) -> str | None:
    """The one name on disk that matches, None if none does; refuses when two or more do."""
    found = match_name(wanted, names)
    if len(found) > 1:
        raise Refused(f"Two names in {what} differ only by capitals or accents ({found[0]!r} and {found[1]!r}); rename one.")
    return found[0] if found else None


def _lines(text: str) -> list[str]:
    return _LINE.findall(text)


def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, text) of every heading outside the front matter and outside fenced code blocks."""
    start = 0
    if lines and lines[0].rstrip() == "---":
        for j in range(1, len(lines)):
            if lines[j].rstrip() in _FM_CLOSE:
                start = j + 1
                break
    found = []
    fence: tuple[str, int] | None = None
    for i in range(start, len(lines)):
        line = lines[i].rstrip("\r\n")
        m = _FENCE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] and m.group(2).strip() == "":
                fence = None
            continue
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = (m.group(1)[0], len(m.group(1)))
            continue
        h = HEADING.match(line)
        if h:
            found.append((i, len(h.group(1)), h.group(2).rstrip()))
    return found


def _eol_of(text: str) -> str:
    crlf = text.count("\r\n")
    return "\r\n" if crlf > text.count("\n") - crlf else "\n"


def _block(content: str, eol: str) -> str:
    """New lines in the file's line ending, ending with a newline."""
    if content == "":
        return ""
    body = content.replace("\r\n", "\n").replace("\r", "\n")
    if not body.endswith("\n"):
        body += "\n"
    return body.replace("\n", eol)


def _with_final_newline(text: str, eol: str) -> str:
    return text if text == "" or text.endswith("\n") else text + eol


def _diff(path: str, before: str, after: str) -> str:
    out = []
    for line in difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True), fromfile=f"a/{path}", tofile=f"b/{path}"
    ):
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


def _insert_under(text: str, under: str, content: str, eol: str) -> str:
    lines = _lines(text)
    level = len(under) - len(under.lstrip("#"))
    wanted = (level, under[level + 1 :].rstrip())
    heads = _headings(lines)
    hits = [h for h in heads if (h[1], h[2]) == wanted]
    if not hits:
        raise Refused(f'The note has no heading "{under.rstrip()}" outside its front matter and code blocks.')
    if len(hits) > 1:
        raise Refused(f'The note has "{under.rstrip()}" more than once, so it is unclear where to add the text.')
    idx = hits[0][0]
    end = len(lines)
    for i, lvl, _t in heads:
        if i > idx and lvl <= level:
            end = i
            break
    last = idx
    for i in range(idx + 1, end):
        if lines[i].strip():
            last = i
    lines[last] = _with_final_newline(lines[last], eol)
    return "".join(lines[: last + 1]) + _block(content, eol) + "".join(lines[last + 1 :])


@dataclass
class _File:
    disk: str
    present: bool
    base: str
    bom: bool
    text: str
    eol: str
    touched: bool = False


def _glob_regex(glob: str) -> re.Pattern:
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


class FileStorage(ChangesMixin, Storage):
    """Notes as plain Markdown files under the notes root.

    `lock_timeout` is how long a write waits for the writer lock; `clock` returns the current time with a UTC offset (tests fix it).
    """

    def __init__(
        self,
        notes_root: Path,
        home: Path,
        lock_timeout: float = 60.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.notes_root = Path(os.path.realpath(notes_root))
        self.home = Path(home)
        self.lock_timeout = lock_timeout
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------ identity

    def _check_stat(self, st: os.stat_result, shown: str, want: str) -> None:
        """`want` is "dir" for a folder segment and "file" for a final note."""
        if stat.S_ISLNK(st.st_mode):
            raise Refused(f"{shown} is a symbolic link, which Midstory never follows; use a real file or folder.")
        if getattr(st, "st_flags", 0) & DATALESS:
            raise Refused(f"{shown} is not downloaded from the cloud yet; open it once so it is on this computer.")
        if want == "dir":
            if not stat.S_ISDIR(st.st_mode):
                raise Refused(f"{shown} is a file where a folder is expected.")
            return
        if stat.S_ISDIR(st.st_mode):
            raise Refused(f"{shown} is a folder, not a note.")
        if not stat.S_ISREG(st.st_mode):
            raise Refused(f"{shown} is not an ordinary file.")
        if st.st_nlink > 1:
            raise Refused(f"{shown} has more than one hard link, so changing it would change another file too.")

    def _resolve(
        self, segs: list[str], want: str, virtual: dict[tuple[str, ...], str] | None = None
    ) -> tuple[list[str], os.stat_result | None]:
        """Match each segment against the disk. Returns the names to use and the last segment's stat (None if new)."""
        virtual = {} if virtual is None else virtual
        cur = self.notes_root
        parts: list[str] = []
        existing = True
        st = None
        for i, seg in enumerate(segs):
            shown = "/".join(parts + [seg])
            if existing:
                try:
                    names = os.listdir(cur)
                except (FileNotFoundError, NotADirectoryError):
                    names = []
                if match_name(f".{seg}.icloud", names):
                    raise Refused(f"{shown} is an iCloud placeholder that is not downloaded; open it once so it is on this computer.")
                name = match_name_unique(seg, names, f"the folder of {shown}")
                if name is not None:
                    st = os.lstat(cur / name)
                    last = i == len(segs) - 1
                    self._check_stat(st, "/".join(parts + [name]), want if last else "dir")
                    parts.append(name)
                    cur = cur / name
                    continue
                existing = False
                st = None
            parts.append(virtual.setdefault(tuple(fold(s) for s in segs[: i + 1]), seg))
        return parts, st

    def _read_bytes(self, parts: list[str]) -> tuple[bytes, float]:
        p = self.notes_root.joinpath(*parts)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(p, flags)
        except OSError:
            raise Refused(f"{'/'.join(parts)} could not be read; check that it is a normal readable file.") from None
        with os.fdopen(fd, "rb") as f:
            data = f.read()
            return data, os.fstat(f.fileno()).st_mtime

    @staticmethod
    def _decode(data: bytes, shown: str) -> tuple[str, bool]:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused(f"{shown} is not valid UTF-8 text, so it is left alone.") from None
        if text.startswith(BOM):
            return text[1:], True
        return text, False

    # ------------------------------------------------------------ the interface

    def read(self, path: str) -> Note | None:
        problem = path_problem(path)
        if problem:
            raise Refused(problem)
        parts, st = self._resolve(path.split("/"), "file")
        if st is None:
            return None
        data, mtime = self._read_bytes(parts)
        text, _bom = self._decode(data, "/".join(parts))
        return Note("/".join(parts), data, text, hashlib.sha256(data).hexdigest(), mtime)

    def list(self, folder: str, glob: str = "*.md") -> list[str]:
        segs = [] if folder in ("", ".") else folder.split("/")
        if any(s in ("", ".", "..") or s.startswith(".") for s in segs):
            raise Refused(f"The folder {folder!r} is not a valid notes folder name.")
        if segs:
            parts, st = self._resolve(segs, "dir")
            if st is None:
                return []
        else:
            parts = []
        pattern = _glob_regex(glob)
        recursive = "**" in glob or "/" in glob
        found: list[str] = []
        stack = [(self.notes_root.joinpath(*parts), "")]
        while stack:
            folder_path, rel = stack.pop()
            try:
                entries = list(os.scandir(folder_path))
            except OSError:
                continue
            names = {e.name for e in entries}
            for e in entries:
                if e.name.startswith(".") or f".{e.name}.icloud" in names:
                    continue
                try:
                    if e.is_symlink():
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if getattr(st, "st_flags", 0) & DATALESS:
                    continue
                relname = f"{rel}{e.name}"
                if stat.S_ISDIR(st.st_mode):
                    if recursive:
                        stack.append((Path(e.path), relname + "/"))
                elif stat.S_ISREG(st.st_mode) and e.name.endswith(".md") and pattern.match(relname):
                    found.append("/".join(parts + [relname]))
        return sorted(found)

    def check(self, proposal: Proposal, policy: WritePolicy) -> Plan:
        try:
            # Always as untrusted text (the default): the strictest check runs for every job and every person-made change, so
            # nothing needs to ask `manifest.job_untrusted` first (a job that reads spoken `requests` is held to it too).
            validate(proposal)
        except ProposalError as err:
            return self._plan(proposal, policy, [], [Refusal(-1, "", str(err))], {})

        virtual: dict[tuple[str, ...], str] = {}
        states: dict[tuple[str, ...], _File] = {}
        planned: list[PlannedOp] = []
        refusals: list[Refusal] = []
        for i, op in enumerate(proposal.ops):
            try:
                if not policy.covers(op.path):
                    raise Refused(f"{op.path} is outside the folders this module may write to.")
                if not policy.allows(op.path, op.op):
                    raise Refused(f"This module may not {op.op} notes in the folder of {op.path}.")
                if op.create_if_missing and not (policy.allows(op.path, "create") and policy.allows(op.path, "append")):
                    raise Refused(f"Adding a missing note to {op.path} needs both create and append in its folder.")
                segs = op.path.split("/")
                parts, st = self._resolve(segs, "file", virtual)
                key = tuple(fold(s) for s in segs)
                state = states.get(key)
                if state is None:
                    state = self._load(parts, st)
                before = state.text
                after = self._apply_op(op, state)
                problem = executable_problem(after)
                # On a clean note, anything the whole-note check finds is new. On a note that already holds something (a
                # ```dataview block, say), refuse only what this change adds, per pattern: a remote image split across two ops
                # counts as one more image, while a plain link no longer refuses the whole append.
                if problem and (not executable_problem(before) or executable_grew(before, after)):
                    raise Refused(f"With this change {op.path} would hold code or a risky link; {problem}")
            except Refused as err:
                refusals.append(Refusal(i, op.path, str(err)))
                continue
            except OSError:
                refusals.append(
                    Refusal(i, op.path, f"{op.path} could not be read because of a file system error; check its permissions.")
                )
                continue
            states[key] = state
            state.text, state.present, state.touched = after, True, True
            planned.append(PlannedOp(i, op.op, state.disk, state.base, _diff(state.disk, before, after)))

        files = {
            s.disk: (s.base, (BOM if s.bom else "").encode("utf-8") + s.text.encode("utf-8"))
            for s in states.values()
            if s.touched
        }
        return self._plan(proposal, policy, planned, refusals, files)

    def _load(self, parts: list[str], st: os.stat_result | None) -> _File:
        disk = "/".join(parts)
        if st is None:
            return _File(disk, False, "absent", False, "", "\n")
        data, _mtime = self._read_bytes(parts)
        text, bom = self._decode(data, disk)
        return _File(disk, True, hashlib.sha256(data).hexdigest(), bom, text, _eol_of(text))

    def _apply_op(self, op, state: _File) -> str:
        """The file's text after one op, or Refused. Does not touch the disk."""
        eol = state.eol
        if op.op == "create":
            if state.present:
                raise Refused(f"{op.path} already exists; a create never replaces a note.")
            return op.content
        if op.op == "append":
            if not state.present:
                if not op.create_if_missing:
                    raise Refused(f"{op.path} does not exist, so there is nothing to append to.")
                head = f"{op.under.rstrip()}\n\n" if op.under is not None else ""
                return head + _block(op.content, "\n")
            if op.under is not None:
                return _insert_under(state.text, op.under, op.content, eol)
            if ends_in_unsafe_fence(state.text):
                raise Refused(f"{op.path} ends inside an open code block that a plugin may run, so nothing can be appended to it.")
            return _with_final_newline(state.text, eol) + _block(op.content, eol)
        # replace
        if op.base is None:
            raise Refused(f"{op.path} was not staged for this run, so it cannot be replaced.")
        if not state.present or state.base == "absent":
            raise Refused(f"{op.path} does not exist, so there is nothing to replace.")
        if state.base != op.base:
            raise Refused(f"{op.path} changed since the job read it; run the job again.")
        return _block_keep(op.content, eol)

    def _plan(self, proposal, policy, planned, refusals, files) -> Plan:
        ops, refs = tuple(planned), tuple(refusals)
        return Plan(
            proposal.run_id, proposal.module, proposal, policy, ops, refs, compute_plan_sha256(proposal, ops, refs), files
        )


def _block_keep(content: str, eol: str) -> str:
    """Whole-file replacement text in the file's line ending, without forcing a final newline."""
    return content.replace("\r\n", "\n").replace("\r", "\n").replace("\n", eol)
