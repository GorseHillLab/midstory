"""Voice notes tied to one item (docs/design/native-apps.md, section 5).

A transcriber and a spool in front of two paths that already exist: `itemnotes.add_detail` (a detail now, as module `you`) and
`itemnotes.request_reword` (a kept request for the Commitments job). This module adds no writer, no model call and no policy.

The flow: the Lookout spools a note (`intake`: audio and a small record, nothing transcribed or written to a note in the
request); `process` (its own process, with the tick as backstop) transcribes each note on this computer with the audio feed's
engine and then acts on it by target and intent. Spoken text never chooses anything: the target and the intent are what the
person tapped, carried in the metadata and checked here; the transcript is one cleaned line of untrusted text.

Never here: a write to `feeds/audio-transcripts/`, a model call, a log line holding a transcript.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import asks, itemnotes, scheduler
from midstory import config as config_mod
from midstory.errors import ConfigError, MidstoryError, Refused
from midstory.feeds import audio
from midstory.feeds.files import FeedError
from midstory.ids import is_id, new_run_id
from midstory.policy import WritePolicy
from midstory.proposal import Op, Proposal, executable_problem
from midstory.storage import files as _files
from midstory.storage.fsio import write_atomic

SCHEMA = "midstory.voice-note/1"
MODULE = itemnotes.MODULE  # "you": the person's own change, as for `today add`
AUDIO_TYPE = "audio/mp4"
AUDIO_FILE = "audio.m4a"
NOTE_FILE = "note.json"
MAX_UPLOAD = 4 * 1024 * 1024
MAX_HEADER = 6000  # characters of base64url (4 KB of JSON)
MAX_META = 4096
MAX_SECONDS = 120.0
RECORD_KEEP = timedelta(days=30)  # how long the words of what was said are kept (privacy.md): fixed, whatever [writer] keep_days says
MAX_TRANSCRIPT = itemnotes.MAX_TEXT  # for a detail, a reply and a reword: held, never cut
KEEP_TRANSCRIPT = 20000  # what the record keeps of a longer one (it is held, so nothing of it is ever added)
PER_DEVICE_PER_DAY = 100
SPOOL_CAP = 200 * 1024 * 1024
AUDIO_KEEP = timedelta(days=7)  # after a note is done
RECORD_KEEP = timedelta(days=30)
MAX_TRIES = 3
VOICE_HEADING = "## Voice notes"
HELD_CARD = ("A voice note is waiting", "A voice note is waiting: the line it was for has changed. Open Midstory to add it to today's note or discard it.")

TERMINAL = ("added", "declined", "discarded", "failed", "answered", "proposed")
WORKING = ("received", "transcribing")
_META_KEYS = {"schema", "id", "made", "target", "intent", "body"}
_BODY_KEYS = {"type", "bytes", "sha256", "seconds"}
_HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
_MODULE_ID = re.compile(r"\A[a-z0-9][a-z0-9-]{0,40}\Z")
_WAIT_WORDS = ("STOP file", "writer is switched off", "quiet hours", "is switched off in config.toml", "writer is busy")
PUBLIC = (
    "schema", "id", "made", "target", "intent", "device", "received", "state", "transcript", "engine", "change", "request", "reason",
)


VOICE_OFF_STATUS = 423  # "Locked": voice notes are off on this Mac. Not 401/403, which a phone reads as "pair again".
VOICE_OFF_SENTENCE = "Voice notes are off on your Mac. Turn them on in your Midstory settings; the note is kept on your phone."


class VoiceError(MidstoryError):
    """A voice request or note that can't go on. `status` is the HTTP status the Lookout answers with; the message is one sentence."""

    def __init__(self, status: int, sentence: str) -> None:
        super().__init__(sentence)
        self.status = status


# ------------------------------------------------------------------ places and small helpers


def spool_dir(home: Path) -> Path:
    return Path(home) / "inbox" / "voice"


def note_dir(home: Path, note_id: str) -> Path:
    if not is_id(note_id):
        raise VoiceError(404, "There is no voice note with that id.")
    return spool_dir(home) / note_id


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _parse_time(text) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        when = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _zone(cfg: config_mod.Config) -> ZoneInfo:
    try:
        return ZoneInfo(cfg.zone)
    except Exception:  # noqa: BLE001 - config.load already checked it; this is only a fallback
        return ZoneInfo("UTC")


def local_day(cfg: config_mod.Config, when: datetime) -> str:
    return when.astimezone(_zone(cfg)).date().isoformat()


def allowed_paths(day: str) -> tuple[str, ...]:
    """The two notes a line can be in: the Commitments list and the daily note of `day` (the same as typed notes)."""
    return (itemnotes.REWORD_PATH, f"Daily/{day}.md")


def ensure_tag(home: Path) -> bool:
    """Remember that voice notes were used, so the `voice_notes` tag on the two folders stays after voice is turned off (the
    text is still in the notes). Never raises; False when the mark could not be written (the upload is then refused)."""
    path = Path(home) / config_mod.VOICE_TAG_FILE
    try:
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, b"voice notes were used\n", 0o600)
    except OSError:
        return False
    return True


def _log(home: Path, now: datetime, line: str) -> None:
    """One line of ids, states and sizes: never a transcript."""
    try:
        folder = Path(home) / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "voice.log", "a", encoding="utf-8") as fh:
            fh.write(f"{_iso(now)} {line}\n")
    except OSError:
        pass


# ------------------------------------------------------------------ the record


def load_note(home: Path, note_id: str) -> dict | None:
    path = note_dir(home, note_id) / NOTE_FILE
    try:
        with open(path, "rb") as fh:
            raw = json.loads(fh.read(1024 * 1024).decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA or raw.get("id") != note_id:
        return None
    return raw


def save_note(home: Path, note: dict) -> None:
    folder = note_dir(home, note["id"])
    write_atomic(folder / NOTE_FILE, (json.dumps(note, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)


def list_notes(home: Path) -> list[dict]:
    """Every readable voice note, oldest first."""
    try:
        names = sorted(n for n in os.listdir(spool_dir(home)) if is_id(n))
    except OSError:
        return []
    found = [n for n in (load_note(home, name) for name in names) if n is not None]
    return sorted(found, key=lambda n: (str(n.get("received", "")), n["id"]))


def receipt(token_hash: str, note_id: str, sha256: str) -> str:
    """The Mac's proof that it stored these bytes: HMAC-SHA256 over `<id>:<sha256>`, keyed exactly as `/api/v1/proof` is (the
    stored hash of the requesting device's token, as text), lowercase hex. Only the Lookout and the device that holds the token can
    make it, so a phone that checks it knows the Mac, and not some other answer, has the recording."""
    return hmac.new(token_hash.encode("ascii"), f"{note_id}:{sha256}".encode("ascii"), hashlib.sha256).hexdigest()


def receipt_for(token: str, note_id: str, sha256: str) -> str:
    """What the app works out from its own token and its own digest (the shared test vector uses it)."""
    return receipt(hashlib.sha256(token.encode("utf-8")).hexdigest(), note_id, sha256)


def public(note: dict) -> dict:
    """What the API shows of a note: no body hash, no engine output other than the transcript."""
    out = {k: note[k] for k in PUBLIC if k in note}
    out["schema"] = SCHEMA
    return out


def _set(home: Path, note: dict, state: str, now: datetime, **fields) -> None:
    note["state"] = state
    for key, value in fields.items():
        if value is None:
            note.pop(key, None)
        else:
            note[key] = value
    if state in TERMINAL:
        note["done"] = _iso(now)
    note["updated"] = _iso(now)
    save_note(home, note)
    _log(home, now, f"{note['id']} {state}")


# ------------------------------------------------------------------ the upload (intake)


def _decode_header(header: str | None) -> dict:
    if not header or len(header) > MAX_HEADER:
        raise VoiceError(400, "The note needs its details in the X-Midstory-Note header (at most 4 KB).")
    try:
        raw = base64.urlsafe_b64decode(header + "=" * (-len(header) % 4))
        if len(raw) > MAX_META:
            raise ValueError
        meta = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise VoiceError(400, "The note's details could not be read.") from None
    if not isinstance(meta, dict):
        raise VoiceError(400, "The note's details could not be read.")
    return meta


def _number(value, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def parse_meta(header: str | None, note_id: str) -> dict:
    """The device's part of the record, checked with a strict allowlist. Server fields are never taken from the device."""
    meta = _decode_header(header)
    unknown = set(meta) - _META_KEYS
    if unknown or meta.get("schema") != SCHEMA:
        raise VoiceError(400, "The note's details hold something Midstory does not accept.")
    if meta.get("id") != note_id:
        raise VoiceError(400, "The note's id does not match its address.")
    if _parse_time(meta.get("made")) is None:
        raise VoiceError(400, "The note's time must be a date and time with a UTC offset.")
    intent = meta.get("intent")
    if intent not in ("detail", "reword"):
        raise VoiceError(400, 'The intent must be "detail" or "reword".')
    target = meta.get("target")
    if not isinstance(target, dict) or target.get("kind") not in ("line", "card", "question"):
        raise VoiceError(400, "The target must be a line, a card or a question.")
    kind = target["kind"]
    key = "item" if kind == "line" else "id"
    if set(target) != {"kind", key} or not isinstance(target[key], str) or not 1 <= len(target[key]) <= 600:
        raise VoiceError(400, "The target is not written the way Midstory expects.")
    if intent == "reword" and kind != "line":
        raise VoiceError(422, "Only a line can be reworded.")
    body = meta.get("body")
    if not isinstance(body, dict) or set(body) - _BODY_KEYS or not {"type", "bytes", "sha256"} <= set(body):
        raise VoiceError(400, "The note's body details are not written the way Midstory expects.")
    if body["type"] != AUDIO_TYPE:
        raise VoiceError(415, "A voice note carries audio only (audio/mp4); typed text goes through the note route.")
    if not isinstance(body["bytes"], int) or isinstance(body["bytes"], bool) or not 1 <= body["bytes"] <= MAX_UPLOAD:
        raise VoiceError(400, "The note's size is not one Midstory accepts.")
    if not isinstance(body["sha256"], str) or not _HEX64.match(body["sha256"]):
        raise VoiceError(400, "The note's checksum is not written the way Midstory expects.")
    if "seconds" in body and not _number(body["seconds"], 0, MAX_SECONDS):
        raise VoiceError(400, "A voice note can be at most 2 minutes long.")
    clean = {k: meta[k] for k in ("schema", "id", "made", "intent")}
    clean["target"] = {k: target[k] for k in ("kind", key)}
    clean["body"] = {k: body[k] for k in _BODY_KEYS if k in body}
    return clean


def _check_target(home: Path, cfg: config_mod.Config, meta: dict, now: datetime) -> None:
    """The target must be one the person could have tapped: a line of one of the two notes, or an open ask or card."""
    target, intent = meta["target"], meta["intent"]
    if target["kind"] == "line":
        try:
            path, _digest = itemnotes.parse_id(target["item"])
        except Refused:
            raise VoiceError(422, "That is not an item id; take one from the targets list.") from None
        if path not in allowed_paths(local_day(cfg, now)):
            raise VoiceError(422, "That line is not one Midstory can add a note to today.")
        if intent == "reword" and path != itemnotes.REWORD_PATH:
            raise VoiceError(422, "Only lines in your Commitments note can be reworded for now.")
        return
    ident = target["id"]
    ask = asks.get(home, ident) if is_id(ident) else None
    open_ids = {a.id: a for a in asks.list_open(home, now)}
    found = open_ids.get(ident)
    if found is None or ask is None or found.is_card != (target["kind"] == "card"):
        raise VoiceError(422, "That card or question is not open, so a note can't be added to it.")


def _spool_bytes(home: Path) -> int:
    total = 0
    try:
        for name in os.listdir(spool_dir(home)):
            with contextlib.suppress(OSError):
                total += os.path.getsize(spool_dir(home) / name / AUDIO_FILE)
    except OSError:
        pass
    return total


def _read_body(rfile, length: int) -> bytes:
    chunks, left = [], length
    while left > 0:
        block = rfile.read(min(left, 1 << 16))
        if not block:
            break
        chunks.append(block)
        left -= len(block)
    data = b"".join(chunks)
    if len(data) != length:
        raise VoiceError(400, "The upload ended before the whole note arrived.")
    return data


def intake(
    home: Path, device: dict, note_id: str, *, header: str | None, content_type: str, length_text: str | None,
    chunked: bool, rfile, now: datetime, origin: str | None = None,
) -> tuple[int, dict]:
    """Spool one upload. Returns (201 new or 200 again, the note as the API shows it), or raises VoiceError.

    The order is the cheap checks first: voice on, content type, how long it is (from Content-Length, before a byte is read),
    the details, the target, the caps. No transcription and no note write happens here.
    """
    home = Path(home)
    nd = note_dir(home, note_id)
    try:
        cfg = config_mod.load(home)
    except ConfigError as exc:
        raise VoiceError(500, str(exc)) from None
    if not cfg.voice_enabled:
        # Its own status (not 403, which an app reads as "pair again"): the phone keeps the note and says why.
        raise VoiceError(VOICE_OFF_STATUS, VOICE_OFF_SENTENCE)
    if content_type.split(";")[0].strip().lower() != AUDIO_TYPE:
        raise VoiceError(415, "A voice note carries audio only (audio/mp4); typed text goes through the note route.")
    if chunked or length_text is None or not re.fullmatch(r"[0-9]{1,9}", length_text):
        raise VoiceError(411, "The upload must say how long it is; chunked requests are not accepted.")
    length = int(length_text)
    if length > MAX_UPLOAD:
        raise VoiceError(413, "That recording is too large; a voice note can be at most 4 MB.")
    if length == 0:
        raise VoiceError(400, "That upload has no audio in it.")
    meta = parse_meta(header, note_id)
    if meta["body"]["bytes"] != length:
        raise VoiceError(400, "The upload's length does not match the note's details.")
    existing = load_note(home, note_id)
    if existing is not None:  # a retry of the same upload: the same id and bytes are fine (200), anything else is not (409)
        data = _read_body(rfile, length)
        same = existing.get("device") == device["id"] and hashlib.sha256(data).hexdigest() == existing.get("body", {}).get("sha256")
        if not same:
            raise VoiceError(409, "A different voice note already has that id.")
        return 200, public(existing)
    _check_target(home, cfg, meta, now)
    today = local_day(cfg, now)
    mine = sum(1 for n in list_notes(home) if n.get("device") == device["id"] and str(n.get("received", ""))[:10] == today)
    if mine >= PER_DEVICE_PER_DAY:
        raise VoiceError(429, "This device has sent 100 voice notes today, which is the most Midstory takes in a day.")
    if _spool_bytes(home) + length > SPOOL_CAP:
        raise VoiceError(507, "The voice notes waiting on this Mac take up 200 MB; wait for them to be handled, then try again.")
    data = _read_body(rfile, length)
    if hashlib.sha256(data).hexdigest() != meta["body"]["sha256"]:
        raise VoiceError(400, "The recording does not match its checksum, so it was not kept.")
    note = dict(meta)
    note.update({
        "device": device["id"], "via": "voice-watch" if origin == "watch" else f"voice-{device.get('platform', 'other')}", "received": _iso(now.astimezone(_zone(cfg))),
        "state": "received",
    })
    if not ensure_tag(home):  # without the mark, turning voice off later would drop the tag from notes that hold spoken text
        raise VoiceError(500, "Midstory could not make a note of using voice notes in its home folder, so this note was not kept. Check that the folder can be written to, then try again.")
    nd.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_atomic(nd / AUDIO_FILE, data, 0o600)
    save_note(home, note)
    _log(home, now, f"{note_id} received bytes={length}")
    return 201, public(note)


# ------------------------------------------------------------------ starting the step


def process_argv(home: Path) -> list[str]:
    """`-I` (isolated mode) keeps a stray `json.py` in the folder the Lookout was started from out of the child, as for the
    background services; `-B` is carried over only when this process was started with it."""
    command = [sys.executable, "-I"]
    if sys.flags.dont_write_bytecode:
        command.append("-B")
    return command + ["-m", "midstory", "voice", "process", "--home", str(home)]


def _spawn(argv: list[str], log_path: Path, cwd: Path | None = None) -> None:
    """Start a separate process: an argument list, no shell, its own session, output to the log, not waited for. `cwd` is the
    working folder (the Midstory home), never the Lookout's own."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as out:
        subprocess.Popen(  # noqa: S603 - a fixed argument list; nothing from a request is in it except the home folder
            argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, close_fds=True, cwd=cwd,
        )


def start_process(home: Path) -> bool:
    """Start `midstory voice process` for this home. True if it was started; the tick is the backstop when it was not."""
    try:
        _spawn(process_argv(home), Path(home) / "logs" / "voice.log", Path(home))
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ cleaning


_SPACES = "\n\r\t\v\f\x1c\x1d\x1e\x85  "


def clean(text: str) -> str:
    """One plain line. Control, bidirectional, zero-width and tag characters are removed (speech-to-text and dictation produce
    stray ones); line breaks become spaces; runs of spaces become one."""
    out = []
    for ch in text:
        if ch in _SPACES:
            out.append(" ")
            continue
        category = unicodedata.category(ch)
        if category in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue
        out.append(" " if category in ("Zs", "Zl", "Zp") else ch)
    return " ".join("".join(out).split())


# ------------------------------------------------------------------ the person-change on a daily note


def _count_voice_headings(text: str) -> int:
    heads = _files._headings(_files._lines(text))
    return sum(1 for _i, level, title in heads if (level, title) == (2, VOICE_HEADING[3:]))


def add_daily_line(writer, cfg: config_mod.Config, day: str, line: str, via: str | None) -> str:
    """Add one line to the daily note of `day` as module `you`, under `## Voice notes`. Returns the run id.

    The kernel reads the note first and picks the op: no note yet (create with the heading and the line), one such heading (the
    line under it), none (the heading and the line at the end), more than one (the line alone at the end). Each line it adds,
    heading included, is checked on its own, whatever the note already holds.
    """
    itemnotes.check_line(line, prefix=True)  # no comment markers or hidden characters, whatever a transcript held
    for piece in (line, VOICE_HEADING):
        problem = executable_problem(piece)
        if problem:
            raise Refused(f"That note can't be added. {problem}")
    path = f"Daily/{day}.md"
    why = "You added a voice note."
    note = writer.storage.read(path)
    if note is None:
        op = Op("create", path, f"# {day}\n\n{VOICE_HEADING}\n\n{line}\n", why)
    else:
        count = _count_voice_headings(note.text)
        if count == 1:
            op = Op("append", path, line, why, under=VOICE_HEADING)
        elif count == 0:
            op = Op("append", path, f"\n{VOICE_HEADING}\n\n{line}", why)
        else:
            op = Op("append", path, line, why)
    policy = WritePolicy.from_writes(MODULE, {"Daily": ["create", "append"]})
    proposal = Proposal("midstory.proposal/1", new_run_id(), MODULE, "Added a voice note to today's daily note", (op,))
    plan = writer.check(proposal, policy)
    if not plan.ok:
        raise Refused(plan.refusals[0].reason)
    writer.apply_approved(proposal, policy, plan.plan_sha256, via=itemnotes.check_via(via))
    return proposal.run_id


# ------------------------------------------------------------------ processing


@contextlib.contextmanager
def _lock(home: Path, wait: float = 0.0):
    """A lock on `state/voice.lock` (its own, apart from the audio feed's), without waiting unless `wait` seconds are given;
    yields False when another step still holds it."""
    path = Path(home) / "state" / "voice.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.05)
        yield True
    finally:
        os.close(fd)


def _is_wait(message: str) -> bool:
    return any(w in message for w in _WAIT_WORDS)


def _waits(home: Path, cfg: config_mod.Config, now: datetime) -> str | None:
    """Why nothing can be applied right now, if so: a STOP file, the writer off, or quiet hours. The note waits."""
    if (Path(home) / "STOP").exists():
        return "The STOP file is in the Midstory home folder, so voice notes wait."
    if not cfg.writer_enabled:
        return "The writer is switched off, so voice notes wait."
    if cfg.in_quiet_hours(now):
        return "It is inside the quiet hours, so voice notes wait."
    return None


def _hold(home: Path, note: dict, reason: str, now: datetime, cfg: config_mod.Config) -> None:
    _set(home, note, "held", now, reason=reason[:300], applying=None)
    _raise_held_card(home, cfg, now)


def _raise_held_card(home: Path, cfg: config_mod.Config, now: datetime) -> None:
    """One information card per day at most: the held notes are listed in the apps and on the Lookout's pages."""
    day = local_day(cfg, now)
    path = Path(home) / "state" / "voice.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except (OSError, ValueError):
        state = {}
    if state.get("held_card_day") == day:
        return
    try:
        asks.add_card(home, module="midstory", title=HELD_CARD[0], body=HELD_CARD[1], dedupe_key=f"voice-held:{day}", now=now)
        state["held_card_day"] = day
        write_atomic(path, (json.dumps(state) + "\n").encode("utf-8"), 0o600)
    except (asks.AskError, OSError):
        pass


def _transcribe(home: Path, note: dict, now: datetime) -> str | None:
    """Fill in the note's transcript with the audio feed's engine. Returns a reason when it can't (the note waits or fails)."""
    nd = note_dir(home, note["id"])
    try:
        settings = audio.read_settings(home)
    except FeedError as exc:
        return str(exc)
    engine, problem = audio.find_engine(settings)
    if engine is None:
        return problem or audio.no_engine_sentence()
    out = nd / "stt"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(mode=0o700)
    _set(home, note, "transcribing", now)
    try:
        size = os.path.getsize(nd / AUDIO_FILE)
        ok, reason = audio.run_engine(engine, nd / AUDIO_FILE, out, audio.timeout_for(size))
        output = audio.read_output(out) if ok else reason
    except OSError:
        output = "the recording could not be read"
    finally:
        shutil.rmtree(out, ignore_errors=True)
    if isinstance(output, str):
        tries = int(note.get("tries", 0)) + 1
        if tries >= MAX_TRIES:
            _set(home, note, "failed", now, tries=tries, reason=f"Midstory could not transcribe it after {MAX_TRIES} tries: {output}.")
        else:
            _set(home, note, "received", now, tries=tries, reason=f"{output} (try {tries} of {MAX_TRIES})")
        return None
    _ext, text = output
    cleaned = clean(text)
    if not cleaned:
        _set(home, note, "failed", now, reason="Nothing could be heard in the recording.")
        return None
    note["transcript"], note["engine"] = cleaned[:KEEP_TRANSCRIPT], engine.name
    if len(cleaned) > KEEP_TRANSCRIPT:
        note["transcript_cut"] = True
    _set(home, note, "received", now, reason=None)
    return None


def _prefix(cfg: config_mod.Config, note: dict, now: datetime) -> str:
    received = _parse_time(note.get("received")) or now
    when = _parse_time(note.get("made")) or received
    if abs(when - received) > timedelta(days=1):  # a device clock that is far off is not trusted
        when = received
    return when.astimezone(_zone(cfg)).strftime("%Y-%m-%d %H:%M") + " (voice)"


def _hm(cfg: config_mod.Config, note: dict, now: datetime) -> str:
    return _prefix(cfg, note, now)[11:16]


def _ask_label(home: Path, cfg: config_mod.Config, ident: str, word: str) -> str:
    """`a card from <module>, <date>`: the module and the date, never the title."""
    ask = asks.get(home, ident) if is_id(ident) else None
    if ask is None:
        return f"a {word}"
    created = _parse_time(ask.created)
    module = ask.module if _MODULE_ID.match(ask.module or "") else "a module"
    return f"a {word} from {module}, {local_day(cfg, created) if created else 'an earlier day'}"


def _attempt(fn):
    """('ok', value), ('wait', why) or ('held', why): a refusal the writer makes for a stop or a busy lock means wait; any
    other refusal (the line changed, a risky text) means the note is held for the person."""
    try:
        return "ok", fn()
    except Refused as exc:
        return ("wait" if _is_wait(str(exc)) else "held"), str(exc)
    except MidstoryError as exc:  # a plan gone stale between check and apply, for example: try again later
        return "wait", str(exc)


def _line_in_note(writer, path: str, line: str) -> bool:
    note = writer.storage.read(path)
    return note is not None and any(ln.strip() == line.strip() for ln in note.text.split("\n"))


def _written_before(home: Path, writer, cfg: config_mod.Config, note: dict, now: datetime, allowed: tuple[str, ...]) -> bool:
    """After a crash between the write and saving the note as `added`, the detail is already in the note: don't write it twice."""
    if not note.get("applying"):
        return False
    try:
        path, _digest = itemnotes.parse_id(note["target"]["item"])
    except Refused:
        return False
    return path in allowed and _line_in_note(writer, path, f"- {_prefix(cfg, note, now)} {note.get('transcript', '')}")


def _apply(home: Path, writer, cfg: config_mod.Config, note: dict, now: datetime) -> None:
    """Act on a transcribed note by its target and intent. Never answers an ask, picks an option or changes a setting."""
    transcript = note.get("transcript", "")
    target, intent = note["target"], note["intent"]
    if len(transcript) > MAX_TRANSCRIPT or note.get("transcript_cut"):
        return _hold(home, note, "That note is too long to add as one line, so it was not added.", now, cfg)
    via = note.get("via")
    received = _parse_time(note.get("received")) or now
    earlier = allowed_paths(local_day(cfg, received))  # only to tell that a crashed write already happened
    allowed = allowed_paths(local_day(cfg, now))  # a note only ever writes to today's daily note; an older day's is held
    if target["kind"] == "line":
        if intent == "detail":
            if _written_before(home, writer, cfg, note, now, earlier):
                return _set(home, note, "added", now, reason=None, applying=None)
            note["applying"] = True
            save_note(home, note)
            outcome, value = _attempt(lambda: itemnotes.add_detail(
                writer, target["item"], transcript, allowed, prefix=_prefix(cfg, note, now), via=via))
            done = {"state": "added", "change": value}
        else:
            outcome, value = _attempt(lambda: itemnotes.request_reword(
                writer, target["item"], transcript, allowed, now, source="voice", via=via))
            done = {"state": "kept", "request": value}
    elif target["kind"] == "card":
        label = _ask_label(home, cfg, target["id"], "card")
        line = f"- {_hm(cfg, note, now)} (voice) about {label}: {transcript}"
        if _line_in_note(writer, f"Daily/{local_day(cfg, now)}.md", line) and note.get("applying"):
            return _set(home, note, "added", now, reason=None, applying=None)
        note["applying"] = True
        save_note(home, note)
        outcome, value = _attempt(lambda: add_daily_line(writer, cfg, local_day(cfg, now), line, via))
        done = {"state": "added", "change": value}
    else:  # a question: the transcript is a draft reply the person can send; nothing is answered here
        ask = asks.get(home, target["id"])
        if ask is None or ask.answer is not None or not any(a.id == ask.id for a in asks.list_open(home, now)):
            return _hold(home, note, "That question was closed before the reply was sent, so nothing was answered.", now, cfg)
        return _set(home, note, "draft_reply", now)
    if outcome == "ok":
        return _set(home, note, done.pop("state"), now, reason=None, applying=None, **done)
    if outcome == "held":
        return _hold(home, note, value, now, cfg)
    tries = int(note.get("tries", 0)) + (0 if _is_wait(value) and "busy" not in value else 1)
    if tries >= MAX_TRIES:
        return _set(home, note, "failed", now, tries=tries, reason="Midstory could not add the note after 3 tries.", applying=None)
    _set(home, note, "received", now, tries=tries, reason=value[:300], applying=None)


def _recover(home: Path, now: datetime) -> None:
    """A process that died mid-transcription leaves its note `transcribing`; with the lock held, nothing else is working on it."""
    for note in list_notes(home):
        if note.get("state") == "transcribing":
            _set(home, note, "received", now)
        stt = note_dir(home, note["id"]) / "stt"
        shutil.rmtree(stt, ignore_errors=True)


def process(home: Path, writer, now: datetime | None = None, *, stop_early=None) -> list[str]:
    """The one step `voice process` and the tick both run. Returns plain lines (ids and states only, never a transcript).

    It takes `state/voice.lock` without waiting; with `STOP` on nothing is transcribed or applied; between notes it stops if
    `stop_early()` says an update changed the code on disk. Housekeeping (kept requests, expired questions, retention) always runs.
    """
    home = Path(home)
    now = now or datetime.now(timezone.utc)
    lines: list[str] = []
    with _lock(home) as got:
        if not got:
            return ["Another voice step is already running, so this one did nothing."]
        try:
            cfg = config_mod.load(home)
        except ConfigError as exc:
            return [str(exc)]
        _recover(home, now)
        if cfg.voice_enabled:
            lines += _work(home, writer, cfg, now, stop_early)
        sweep(home, cfg, now)
    return lines


def _work(home: Path, writer, cfg: config_mod.Config, now: datetime, stop_early) -> list[str]:
    lines: list[str] = []
    for note in list_notes(home):
        if note.get("state") != "received":
            continue
        if stop_early is not None and stop_early():
            lines.append("Midstory was updated; this step stops here and the next one uses the new version.")
            break
        if (home / "STOP").exists():  # checked here, not only by the tick: the Lookout starts this step by itself
            lines.append("The STOP file is in the Midstory home folder, so voice notes wait.")
            break
        if "transcript" not in note:
            problem = _transcribe(home, note, now)
            if problem is not None:
                lines.append(problem)
                break  # no engine: every note waits for it
            if note.get("state") != "received" or "transcript" not in note:
                continue
        wait = _waits(home, cfg, now)
        if wait is not None:
            lines.append(wait)
            break
        _apply(home, writer, cfg, note, now)
        lines.append(f"{note['id']}: {note['state']}")
    return lines


# ------------------------------------------------------------------ held notes, replies and housekeeping


def to_today(home: Path, writer, note_id: str, now: datetime | None = None) -> str:
    """A held note, added to today's daily note instead: a person change that refers to the target by name, never by the held
    line's text. Returns the run id; raises Refused with the reason."""
    now = now or datetime.now(timezone.utc)
    with _lock(home, wait=10.0) as got:  # the same lock as the step: two at once give one line, the second finds it added
        if not got:
            raise Refused("Midstory is busy with voice notes right now. Try again in a moment.")
        return _to_today_locked(home, writer, note_id, now)


def _to_today_locked(home: Path, writer, note_id: str, now: datetime) -> str:
    note = load_note(home, note_id)
    if note is None:
        raise VoiceError(404, "There is no voice note with that id.")
    if note.get("state") != "held":
        raise Refused("That voice note is not waiting, so there is nothing to add.")
    cfg = config_mod.load(home)
    transcript = note.get("transcript", "")
    if not transcript or len(transcript) > MAX_TRANSCRIPT or note.get("transcript_cut"):
        raise Refused("That note is too long to add as one line. Discard it, or say it again in a shorter note.")
    wait = _waits(home, cfg, now)
    if wait is not None:
        raise Refused(wait.replace("voice notes wait", "nothing was added"))
    target = note["target"]
    if target["kind"] == "line":
        path, _digest = itemnotes.parse_id(target["item"])
        if path not in (itemnotes.REWORD_PATH,) and not re.fullmatch(r"Daily/\d{4}-\d{2}-\d{2}\.md", path):
            raise Refused("That note's target is not one Midstory can name.")
        about = f"[[{path[:-3]}]]"
    else:
        about = _ask_label(home, cfg, target["id"], "card" if target["kind"] == "card" else "question")
    line = f"- {_hm(cfg, note, now)} (voice) about {about}: {transcript}"
    run_id = add_daily_line(writer, cfg, local_day(cfg, now), line, note.get("via"))
    _set(home, note, "added", now, change=run_id, reason=None, to_today=True)
    return run_id


def drafts_by_question(home: Path) -> dict[str, dict]:
    """{question id: {"note_id", "text"}} for the draft replies waiting to be sent (the newest one when a question has several)."""
    out: dict[str, dict] = {}
    for note in list_notes(home):  # oldest first, so a later note replaces an earlier one
        target = note.get("target") or {}
        if note.get("state") == "draft_reply" and target.get("kind") == "question" and note.get("transcript"):
            out[target["id"]] = {"note_id": note["id"], "text": note["transcript"]}
    return out


def mark_answered(home: Path, note: dict, now: datetime) -> None:
    """After the person pressed Send and the answer was recorded."""
    _set(home, note, "answered", now)


def send_reply(home: Path, note_id: str, *, nonce: str, option: str | None, via: str, handlers, now: datetime, plan_ok=None) -> None:
    """Send a draft reply as an ordinary answer: the stored text, the ask's own nonce, and an option only if the person chose one.
    Never from the watch (the caller refuses that) and never without the person pressing Send. `plan_ok(ask, option)` may raise
    to refuse an option whose changes can't be shown."""
    note = load_note(home, note_id)
    if note is None:
        raise VoiceError(404, "There is no voice note with that id.")
    if note.get("state") != "draft_reply" or note["target"]["kind"] != "question" or not note.get("transcript"):
        raise VoiceError(409, "That voice note is not a draft reply waiting to be sent.")
    ask = asks.get(home, note["target"]["id"])
    if ask is None:
        raise VoiceError(404, "That question is no longer open.")
    if option and plan_ok is not None:
        plan_ok(ask, option)
    asks.answer(home, ask.id, option=option or None, text=note["transcript"], nonce=nonce, via=via, handlers=handlers, now=now)
    mark_answered(home, note, now)


def discard(home: Path, note_id: str, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    note = load_note(home, note_id)
    if note is None:
        raise VoiceError(404, "There is no voice note with that id.")
    if note.get("state") not in ("held", "draft_reply", "failed"):
        raise Refused("That voice note is not waiting, so there is nothing to discard.")
    _set(home, note, "discarded", now)


def retry(home: Path, note_id: str, now: datetime | None = None) -> None:
    """Put a failed note back to be transcribed again."""
    now = now or datetime.now(timezone.utc)
    note = load_note(home, note_id)
    if note is None:
        raise VoiceError(404, "There is no voice note with that id.")
    if note.get("state") != "failed" or not (note_dir(home, note_id) / AUDIO_FILE).is_file():
        raise Refused("Only a note that failed, and whose recording is still kept, can be tried again.")
    note.pop("done", None)
    _set(home, note, "received", now, tries=0, reason=None)


def _request_outcome(home: Path, request_id: str) -> str | None:
    """None while the request is still open; else how it ended (used, dropped, expired, replaced)."""
    folder = itemnotes.requests_dir(home)
    if (folder / f"{request_id}.json").is_file():
        return None
    try:
        return json.loads((folder / "done" / f"{request_id}.json").read_text(encoding="utf-8")).get("outcome") or "gone"
    except (OSError, ValueError, AttributeError):
        return "gone"


def sweep(home: Path, cfg: config_mod.Config, now: datetime) -> None:
    """Housekeeping that applies nothing: a kept reword whose request ended, a draft whose question closed (held), and the
    retention rules. Never raises."""
    try:
        for note in list_notes(home):
            state = note.get("state")
            if state == "kept" and note.get("request"):
                outcome = _request_outcome(home, note["request"])
                if outcome == "used":
                    _set(home, note, "proposed", now)  # the job saw it; the person answers its card
                elif outcome is not None:
                    _set(home, note, "declined", now)
            elif state == "draft_reply":
                ask = asks.get(home, note["target"]["id"])
                if ask is None or ask.answer is not None or not any(a.id == ask.id for a in asks.list_open(home, now)):
                    _hold(home, note, "That question was closed before the reply was sent, so nothing was answered.", now, cfg)
        retain(home, now)
    except (OSError, MidstoryError):
        pass


def retain(home: Path, now: datetime) -> None:
    """Audio goes 7 days after its note is done (a held note keeps it until resolved); the record 30 days after. A folder with no
    `note.json`, left by an upload that stopped half-way, goes after a day. A folder whose record can't be read (a newer schema,
    for example, from an app on a newer version) is never deleted; `waiting_lines` names it."""
    try:
        names = [n for n in os.listdir(spool_dir(home)) if is_id(n)]
    except OSError:
        return
    for name in names:
        folder = spool_dir(home) / name
        note = load_note(home, name)
        try:
            if note is None:
                if (folder / NOTE_FILE).exists() or (folder / NOTE_FILE).is_symlink():
                    continue
                if now.timestamp() - folder.stat().st_mtime > 86400:
                    shutil.rmtree(folder, ignore_errors=True)
                continue
            if note.get("state") not in TERMINAL:
                continue
            done = _parse_time(note.get("done"))
            if done is None:
                continue
            if now - done >= RECORD_KEEP:
                shutil.rmtree(folder, ignore_errors=True)
            elif now - done >= AUDIO_KEEP:
                with contextlib.suppress(FileNotFoundError):
                    (folder / AUDIO_FILE).unlink()
        except OSError:
            continue


def unreadable_count(home: Path) -> int:
    """Folders that hold a `note.json` this version can't read: kept, never deleted."""
    try:
        names = [n for n in os.listdir(spool_dir(home)) if is_id(n)]
    except OSError:
        return 0
    return sum(1 for n in names if (spool_dir(home) / n / NOTE_FILE).exists() and load_note(home, n) is None)


def waiting_lines(home: Path) -> list[str]:
    """For the status view: plain lines only when something matters (notes waiting for an engine, failed or held notes)."""
    notes = list_notes(home)
    waiting = [n for n in notes if n.get("state") in WORKING]
    out = []
    if waiting and not (Path(home) / "STOP").exists():
        try:
            engine, problem = audio.find_engine(audio.read_settings(home))
        except FeedError as exc:
            engine, problem = None, str(exc)
        if engine is None:
            out.append(f"{len(waiting)} voice note(s) are waiting to be transcribed. {problem}")
    unread = unreadable_count(home)
    if unread:
        out.append(f"{unread} voice note(s) can't be read by this version of Midstory (a newer one wrote them), so they are left as they are.")
    held = sum(1 for n in notes if n.get("state") == "held")
    failed = sum(1 for n in notes if n.get("state") == "failed")
    if held:
        out.append(f"{held} voice note(s) are held: the line they were for changed. Add them to today's note or discard them.")
    if failed:
        out.append(f"{failed} voice note(s) could not be transcribed.")
    return out


def stamp_guard(home: Path):
    """A function for `process(stop_early=...)`: True once an update changed the code on disk since this call."""
    started = scheduler.read_stamp(home)
    return lambda: scheduler.runtime_is_stale(home, started)
