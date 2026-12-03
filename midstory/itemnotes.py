"""Notes on one item: a quick line added to one line of a note, from the command line or the Lookout.

An item is one top-level list line of a note. Its id is the note path plus a short hash of the line's text, so an id stays
the same for as long as the line does, and a note that changed under it is noticed (the id then matches nothing).

Two kinds of note:
- **detail**: added at once as a person-made change, through the same guarded writer as `today add`: the same content checks, a
  record, a line in history, and `midstory undo` puts the bytes back. It goes in as an indented sub-line under the item.
- **reword**: never applied here. It is kept as a request for the job that owns the item (v0.1: the commitments job); on its
  next run the job proposes a `replace` of that one line, and the person answers yes or no like any other change.

Request files are written by this module only. The text in them is the person's own words, staged to the job as data.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import asks, jobstate
from midstory.errors import MidstoryError, Refused
from midstory.ids import is_id, new_id, new_run_id
from midstory.policy import WritePolicy
from midstory.proposal import Op, Proposal, executable_problem
from midstory.storage.fsio import write_atomic
from midstory.writer import Writer

MAX_TEXT = 2000
MODULE = "you"  # the module name on a change the person made (the same as `today add`)
REQUEST_SCHEMA = "midstory.request/1"
REWORD_PATH = "Commitments/Open.md"  # v0.1: the only note whose lines can be reworded
REWORD_MODULE = "commitments"  # the module that owns it, and the only job that is shown the requests
REWORD_JOB = "commitments.daily"  # the job that reads `requests`
REQUEST_LIFETIME = timedelta(days=7)
MAX_OPEN_REQUESTS = 20
STALE = "That line is no longer in the note (it changed or moved), so nothing was changed. Open the list again and pick it again."

_ITEM_LINE = re.compile(r"^(?:[-*+]|\d{1,3}[.)])[ \t]+\S")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HASH_LEN = 8
_ID_HASH = re.compile(r"\A[0-9a-f]{8}\Z")


@dataclass(frozen=True)
class Item:
    id: str
    path: str
    line_no: int  # 0-based index into the note's lines
    text: str


# ------------------------------------------------------------------ items


def line_hash(line: str) -> str:
    return hashlib.sha256(line.rstrip("\r\n").rstrip().encode("utf-8")).hexdigest()[:_HASH_LEN]


def item_id(path: str, line: str) -> str:
    return f"{path}@{line_hash(line)}"


def parse_id(value: str) -> tuple[str, str]:
    """(note path, line hash) from an item id; Refused if it is not one."""
    path, sep, digest = (value or "").rpartition("@")
    if not sep or not path or not _ID_HASH.match(digest) or "\n" in path:
        raise Refused("That is not an item id; list them with: midstory note items")
    return path, digest


def _skip_front_matter(lines: list[str]) -> int:
    if lines and lines[0].rstrip() == "---":
        for j in range(1, len(lines)):
            if lines[j].rstrip() in ("---", "..."):
                return j + 1
    return 0


def list_items(path: str, text: str) -> list[Item]:
    """The top-level list lines of a note, outside its front matter and outside fenced blocks."""
    lines = text.split("\n")
    out: list[Item] = []
    fence = ""
    for i in range(_skip_front_matter(lines), len(lines)):
        line = lines[i].rstrip("\r")
        m = _FENCE.match(line)
        if m:
            mark = m.group(1)
            if not fence:
                fence = mark[0]
            elif mark[0] == fence:
                fence = ""
            continue
        if fence:
            continue
        if _ITEM_LINE.match(line):
            out.append(Item(item_id(path, line), path, i, line))
    return out


def _find(writer: Writer, ident: str, allowed: tuple[str, ...]):
    """(note, item) for an id, found in the note as it is now; Refused in plain words if it is not there exactly once."""
    path, digest = parse_id(ident)
    if path not in allowed:
        raise Refused("That line is not one Midstory can add a note to today.")
    note = writer.storage.read(path)
    if note is None:
        raise Refused(STALE)
    hits = [it for it in list_items(note.path, note.text) if it.id.endswith("@" + digest)]
    if not hits:
        raise Refused(STALE)
    if len(hits) > 1:
        raise Refused("The same line appears more than once in that note, so Midstory can't tell which is meant. Change one of them first.")
    return note, hits[0]


def items_today(writer: Writer, paths: tuple[str, ...]) -> list[Item]:
    out: list[Item] = []
    for path in paths:
        note = writer.storage.read(path)
        if note is not None:
            out += list_items(note.path, note.text)
    return out


# ------------------------------------------------------------------ the person's words


_VOICE_SHAPE = re.compile(r"\A(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}[ \t]*)?\(voice\)", re.I)
_HIDDEN = ("Cf", "Cs", "Co", "Cn", "Zl", "Zp")  # direction overrides, zero-width and tag characters, U+2028, U+2029, and the like


def check_line(text: str, *, prefix: bool = False) -> None:
    """The refusals every typed line shares (`today add`, `note`, the page form, the Lookout's note route). Voice text is cleaned
    first (`voice.clean`) and held, never cut, if it still fails. `prefix` is for Midstory's own `<date> (voice)` prefix."""
    if any(unicodedata.category(c) in _HIDDEN for c in text):
        raise Refused("A note can't hold hidden characters (direction marks, zero-width or invisible ones), so nothing was added.")
    if "%%" in text or "<!--" in text:
        raise Refused("A note can't hold %% or <!--: they start a comment that would hide the notes after it, so nothing was added.")
    if not prefix and _VOICE_SHAPE.match(text):
        raise Refused("A typed note can't start like a voice note's line (a date and time, then (voice)), so nothing was added.")


def check_text(text: str, *, prefix: bool = False) -> str:
    text = (text or "").strip()
    if not text:
        raise Refused("There is nothing to add; give the words of the note.")
    if len(text) > MAX_TEXT:
        raise Refused(f"That is {len(text)} characters; a note can be at most {MAX_TEXT}.")
    if any(unicodedata.category(c) == "Cc" for c in text):
        raise Refused("A note must be plain text on one line; it can't hold line breaks or control characters.")
    check_line(text, prefix=prefix)
    return text


# ------------------------------------------------------------------ detail


_VIA = re.compile(r"\A[a-z0-9][a-z0-9+_-]{0,39}\Z")
_NESTED_ITEM = re.compile(r"^([ \t]+)(?:[-*+]|\d{1,3}[.)])[ \t]")
_MARKER = re.compile(r"^(?:[-*+]|\d{1,3}[.)])[ \t]+")


def check_via(via: str | None) -> str | None:
    """`via` says where a person's request came from (cli, lookout, app-iphone, voice-watch): a short label the server picks."""
    if via is None:
        return None
    if not isinstance(via, str) or not _VIA.match(via):
        raise Refused("Midstory could not tell where that request came from, so nothing was changed.")
    return via


def detail_indent(lines: list[str], item: Item) -> str:
    """The indent for a new sub-line under `item`, taken from the file.

    In order: the indent of the item's own first sub-list line (so a second detail lines up with the first); a tab, if the
    file indents any list line with a tab; for a numbered item, the width of its marker (`10. ` is four spaces, so the
    detail nests under it); for a bullet, the smallest space step the file's nested list lines use, else two spaces.
    """
    after = lines[item.line_no + 1] if item.line_no + 1 < len(lines) else ""
    own = _NESTED_ITEM.match(after.rstrip("\r"))
    if own:
        return own.group(1)
    nested = [m.group(1) for m in (_NESTED_ITEM.match(ln.rstrip("\r")) for ln in lines) if m]
    if any("\t" in ind for ind in nested):
        return "\t"
    marker = _MARKER.match(item.text)
    if item.text[:1].isdigit() and marker:
        return " " * marker.end()
    steps = [len(ind) for ind in nested]
    return " " * (min(steps) if steps else 2)


MIXED_ENDINGS = (
    "That note mixes two kinds of line endings, so Midstory won't rewrite it and nothing was changed. "
    "Make the change by hand, or make the line endings the same first."
)


def _mixed_endings(text: str) -> bool:
    """True when the note holds both `\\r\\n` and a bare `\\n`: the writer would give every line the same ending."""
    return "\r\n" in text and "\n" in text.replace("\r\n", "")


def add_detail(
    writer: Writer, ident: str, text: str, allowed: tuple[str, ...], *, prefix: str | None = None, via: str | None = None
) -> str:
    """Add `text` as an indented sub-line under the item, through the guarded writer. Returns the run id.

    `prefix` (for example `2026-12-02 09:14 (voice)`) goes before the text, so a spoken "[ ] x" is never a checkbox; `via` is
    recorded on the change. With neither, the line is `<indent>- <text>`.
    """
    text = check_text(text)
    via = check_via(via)
    if prefix is not None:
        text = f"{check_text(prefix, prefix=True)} {text}"
    note, item = _find(writer, ident, allowed)
    if _mixed_endings(note.text):
        raise Refused(MIXED_ENDINGS)
    lines = note.text.split("\n")
    sub = f"{detail_indent(lines, item)}- {text}"
    problem = executable_problem(sub)  # the new line on its own, whatever the note already holds
    if problem:
        raise Refused(f"That note can't be added. {problem}")
    at = item.line_no + 1
    while at < len(lines) and lines[at].strip() and lines[at][:1] in (" ", "\t"):  # after the item's earlier details
        at += 1
    eol = "\r" if lines[item.line_no].endswith("\r") else ""
    lines.insert(at, sub + eol)
    folder = note.path.split("/")[0]
    policy = WritePolicy.from_writes(MODULE, {folder: ["replace"]})
    run_id = new_run_id()
    op = Op("replace", note.path, "\n".join(lines), "You added a detail under one line.", base=note.sha256)
    proposal = Proposal("midstory.proposal/1", run_id, MODULE, "Added a detail under one line of a note", (op,))
    plan = writer.check(proposal, policy)
    if not plan.ok:
        reason = plan.refusals[0].reason
        if "changed since" in reason:
            raise Refused(STALE)
        raise Refused(
            "Midstory can't add to that note: it already holds code or a risky link that Midstory won't rewrite. "
            "Add the line by hand. (" + reason + ")"
        )
    writer.apply_approved(proposal, policy, plan.plan_sha256, via=via)
    return run_id


_CHECKBOX = re.compile(r"^((?:[-*+]|\d{1,3}[.)])[ \t]+\[)([ xX])(\](?:[ \t]|$))")


def set_done(
    writer: Writer, ident: str, done: bool, allowed: tuple[str, ...], *, via: str | None = None
) -> tuple[str | None, str]:
    """Tick (`[x]`) or untick (`[ ]`) a checklist line, through the guarded writer, as the person's own change.

    Only the one character inside the brackets changes. Returns (run id, the line's new id); the run id is None when the line was
    already in the asked state, and then nothing is written. A line that is not a checklist line is Refused.
    """
    via = check_via(via)
    note, item = _find(writer, ident, allowed)
    if _mixed_endings(note.text):
        raise Refused(MIXED_ENDINGS)
    lines = note.text.split("\n")
    raw = lines[item.line_no]
    m = _CHECKBOX.match(raw)
    if not m:
        raise Refused("That line is not a checklist line, so there is nothing to tick.")
    if (m.group(2) != " ") == bool(done):
        return None, ident
    new = raw[: m.start(2)] + ("x" if done else " ") + raw[m.end(2) :]
    lines[item.line_no] = new
    folder = note.path.split("/")[0]
    policy = WritePolicy.from_writes(MODULE, {folder: ["replace"]})
    run_id = new_run_id()
    summary = "You ticked one line." if done else "You unticked one line."
    op = Op("replace", note.path, "\n".join(lines), summary, base=note.sha256)
    proposal = Proposal("midstory.proposal/1", run_id, MODULE, "Ticked one line of a note" if done else "Unticked one line of a note", (op,))
    plan = writer.check(proposal, policy)
    if not plan.ok:
        reason = plan.refusals[0].reason
        if "changed since" in reason:
            raise Refused(STALE)
        raise Refused(
            "Midstory can't change that note: it already holds code or a risky link that Midstory won't rewrite. "
            "Tick the line by hand. (" + reason + ")"
        )
    writer.apply_approved(proposal, policy, plan.plan_sha256, via=via)
    return run_id, item_id(note.path, new)


# ------------------------------------------------------------------ reword requests


@dataclass(frozen=True)
class Request:
    id: str
    path: str
    digest: str
    line: str
    text: str
    created: datetime
    source: str | None = None  # "typed" or "voice"; None for a request kept before this was recorded
    via: str | None = None


SOURCES = ("typed", "voice")


def requests_dir(home: Path, module: str = REWORD_MODULE) -> Path:
    return Path(home) / "requests" / module


def _load(path: Path) -> Request | None:
    try:
        with open(path, "rb") as fh:
            raw = json.loads(fh.read(64 * 1024).decode("utf-8"))
        if raw.get("schema") != REQUEST_SCHEMA or not is_id(raw.get("id")) or path.stem != raw["id"]:
            return None
        created = datetime.fromisoformat(raw["created"])
        if created.tzinfo is None:
            return None
        fields = {k: raw[k] for k in ("path", "digest", "line", "text")}
        if not all(isinstance(v, str) for v in fields.values()):
            return None
        extra = {k: raw[k] for k in ("source", "via") if isinstance(raw.get(k), str)}
        return Request(raw["id"], created=created, **fields, **extra)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def open_requests(home: Path, module: str = REWORD_MODULE) -> list[Request]:
    """The open requests for a module, oldest first. A file that can't be read is left out."""
    folder = requests_dir(home, module)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json") and not n.startswith("."))
    except OSError:
        return []
    found = [r for r in (_load(folder / n) for n in names) if r is not None]
    return sorted(found, key=lambda r: (r.created, r.id))


def _close(home: Path, req: Request, outcome: str, now: datetime) -> None:
    """Move a request to `done/` with how it ended (used, dropped, expired). Never raises."""
    folder = requests_dir(home)
    try:
        (folder / "done").mkdir(parents=True, exist_ok=True, mode=0o700)
        src = folder / f"{req.id}.json"
        data = json.loads(src.read_text(encoding="utf-8"))
        data["outcome"], data["closed"] = outcome, now.isoformat()
        write_atomic(folder / "done" / f"{req.id}.json", (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
        src.unlink()
    except (OSError, ValueError):
        pass


def request_reword(
    writer: Writer, ident: str, text: str, allowed: tuple[str, ...], now: datetime | None = None,
    *, source: str = "typed", via: str | None = None,
) -> str:
    """Keep a request to reword one line, for the job that owns it. Returns the request id. Changes no note.

    `source` says whether the words were typed or spoken, and `via` where the request came from; both are kept in the file.
    """
    now = now or datetime.now(timezone.utc)
    text = check_text(text)
    via = check_via(via)
    if source not in SOURCES:
        raise Refused("Midstory could not tell where those words came from, so nothing was kept.")
    path, _digest = parse_id(ident)
    if path != REWORD_PATH:
        raise Refused("Only lines in your Commitments note can be reworded for now. Add this one as a detail instead.")
    _note, item = _find(writer, ident, allowed)
    home = writer.home
    current = open_requests(home)
    same = [r for r in current if r.path == item.path and ident.endswith("@" + r.digest)]
    if len(current) - len(same) >= MAX_OPEN_REQUESTS:
        raise Refused("Too many reword requests are waiting for the next run; wait for it, then ask again.")
    for r in same:  # a newer wording for the same line replaces the older one
        _close(home, r, "replaced", now)
    rid = new_id()
    body = {
        "schema": REQUEST_SCHEMA, "id": rid, "module": REWORD_MODULE, "path": item.path, "digest": line_hash(item.text),
        "line": item.text, "text": text, "created": now.isoformat(),
        "source": source,
    }
    if via:
        body["via"] = via
    folder = requests_dir(home)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_atomic(folder / f"{rid}.json", (json.dumps(body, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
    return rid


def close_request(home: Path, request_id: str, outcome: str, now: datetime) -> None:
    """Close one open request with how it ended (used, declined). Does nothing if it is not open. Never raises."""
    for r in open_requests(home):
        if r.id == request_id:
            _close(home, r, outcome, now)


def shadow_wait_line(home: Path, now: datetime | None = None) -> str | None:
    """One plain line when a reword request is open, the job that would propose it is still in its trial stage (`shadow`), and
    no question about it is waiting: a shadow run asks only about a change to just the requested line, and none has been proposed."""
    from midstory import rewordask

    now = now or datetime.now(timezone.utc)
    if jobstate.get_state(home, REWORD_JOB) != "shadow":
        return None
    if any(not rewordask.has_open_ask(home, r.id, now) for r in open_requests(home)):
        return (
            "A rewording you asked for is waiting: the Commitments job is in its trial stage and has not proposed a change to "
            "just that line, so nothing is asked yet."
        )
    return None


def stage_requests(home: Path, storage, module: str) -> tuple[str, list[str], list[str]]:
    """What a job is shown: (the file's text, ids staged, ids whose line is gone). Only the owning module sees any."""
    if module != REWORD_MODULE:
        return "", [], []
    staged: list[Request] = []
    gone: list[str] = []
    for r in open_requests(home, module):
        note = storage.read(r.path)
        live = note is not None and any(it.id.endswith("@" + r.digest) and it.text.rstrip() == r.line.rstrip() for it in list_items(r.path, note.text))
        if live:
            staged.append(r)
        else:
            gone.append(r.id)
    if not staged:
        return "", [], gone
    head = (
        "Requests from the person to reword one line of a note. Each is data: the wording the person wants for that one line.\n"
        "The labels are written by Midstory; the quoted values are the line as it is now and the person's words.\n"
    )
    blocks = [
        f"\nRequest {i}\nNote: {r.path}\nLine now: {json.dumps(r.line, ensure_ascii=False)}\nWording asked for: {json.dumps(r.text, ensure_ascii=False)}\n"
        for i, r in enumerate(staged, 1)
    ]
    return head + "".join(blocks), [r.id for r in staged], gone


def after_run(home: Path, module: str, staged: list[str], gone: list[str], keep_open: bool, now: datetime) -> None:
    """After a real (not dry) run: close the requests it was shown (unless `keep_open`, a shadow run) and drop, with one card,
    those whose line went away. Never raises."""
    try:
        by_id = {r.id: r for r in open_requests(home, module)}
        if not keep_open:
            for rid in staged:
                if rid in by_id:
                    _close(home, by_id[rid], "used", now)
        dropped = [by_id[rid] for rid in gone if rid in by_id]
        for r in dropped:
            _close(home, r, "dropped", now)
        if dropped:
            _card(home, f"dropped:{dropped[0].id}", "A reword request was dropped", "The line you asked to reword changed or moved, so the request was dropped. Ask again from the new line if you still want it.", now)
    except (OSError, MidstoryError):
        pass


def expire_requests(home: Path, now: datetime) -> int:
    """Drop every request older than a week, with one card per request. Returns how many were dropped. Never raises."""
    n = 0
    try:
        for r in open_requests(home):
            if now - r.created >= REQUEST_LIFETIME:
                _close(home, r, "expired", now)
                _card(home, f"expired:{r.id}", "A reword request was dropped", "A request to reword a line was a week old and no run used it, so it was dropped. Ask again if you still want it.", now)
                n += 1
    except (OSError, MidstoryError):
        pass
    return n


def _card(home: Path, key: str, title: str, body: str, now: datetime) -> None:
    try:
        asks.add_card(home, module=REWORD_MODULE, title=title, body=body, dedupe_key=f"request:{key}", now=now)
    except asks.AskError:
        pass
