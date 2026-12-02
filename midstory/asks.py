"""Asks: one decision each, kept as files in the home, answered from the Lookout or the CLI.

CONTRACTS.md section 5. One file per ask: `asks/open/<id>.json`; answered, dismissed and expired ones move to
`asks/done/<id>.json`. Every write is atomic and every state change happens under the writer lock.
Actions come only from the kernel's fixed list, never from a module. They are run through handlers the caller registers
(`handlers[action.do](ask, action)`), so this module never imports the writer or the runner.

Information cards are the same file with no options and no action; they are dismissed, not answered.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

from midstory import config as _config
from midstory.errors import MidstoryError
from midstory.ids import is_id, is_run_id, new_id
from midstory.lock import writer_lock

SCHEMA = "midstory.ask/1"
ACTIONS = ("apply_proposal", "discard_proposal", "set_job_state", "set_setting", "approve_module_change")
CARD_LIFETIME = timedelta(days=30)

TITLE_MAX = 79
BODY_MAX = 599
LABEL_MAX = 40
ANSWER_TEXT_MAX = 2000

Handlers = Mapping[str, Callable[["Ask", "Action"], Any]]

log = logging.getLogger("midstory.asks")


class AskError(MidstoryError):
    """An ask, a card or an answer broke a rule. The message is one plain sentence."""


class AskNotOpen(AskError):
    """The ask is closed, unknown, expired, or the nonce was wrong: nothing was changed."""


# --------------------------------------------------------------------------------------------- types


@dataclass(frozen=True)
class Option:
    id: str
    label: str
    recommended: bool = False


@dataclass(frozen=True)
class Action:
    on: str
    do: str
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Answer:
    option: str | None
    text: str | None
    at: str
    via: str | None
    dismissed: bool = False
    expired: bool = False

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"option": self.option, "text": self.text, "at": self.at, "via": self.via}
        if self.dismissed:
            d["dismissed"] = True
        if self.expired:
            d["expired"] = True
        return d


@dataclass(frozen=True)
class Ask:
    id: str
    nonce: str
    dedupe_key: str | None
    created: str
    module: str
    title: str
    body: str
    options: tuple = ()
    blocks: bool = False
    action: Action | None = None
    expires: str = ""
    answer: Answer | None = None
    last_error: str | None = None
    schema: str = SCHEMA

    @property
    def is_card(self) -> bool:
        return not self.options

    def to_dict(self) -> dict:
        action = None
        if self.action is not None:
            action = {"on": self.action.on, "do": self.action.do, **self.action.params}
        return {
            "schema": self.schema,
            "id": self.id,
            "nonce": self.nonce,
            "dedupe_key": self.dedupe_key,
            "created": self.created,
            "module": self.module,
            "title": self.title,
            "body": self.body,
            "options": [
                {"id": o.id, "label": o.label, **({"recommended": True} if o.recommended else {})} for o in self.options
            ],
            "blocks": self.blocks,
            "action": action,
            "expires": self.expires,
            "answer": None if self.answer is None else self.answer.to_dict(),
            "last_error": self.last_error,
        }

    @staticmethod
    def load(data: Any) -> "Ask":
        """Build an Ask from its JSON shape. Refuses an unknown schema or a malformed file."""
        if not isinstance(data, dict):
            raise AskError("An ask file is not a JSON object.")
        if data.get("schema") != SCHEMA:
            raise AskError(f"This ask file has the schema {data.get('schema')!r}, which this version doesn't know.")
        try:
            action = None
            raw_action = data["action"]
            if raw_action is not None:
                params = {k: v for k, v in raw_action.items() if k not in ("on", "do")}
                action = Action(on=raw_action["on"], do=raw_action["do"], params=params)
            raw_answer = data["answer"]
            answer = None
            if raw_answer is not None:
                answer = Answer(
                    option=raw_answer.get("option"),
                    text=raw_answer.get("text"),
                    at=raw_answer["at"],
                    via=raw_answer.get("via"),
                    dismissed=bool(raw_answer.get("dismissed", False)),
                    expired=bool(raw_answer.get("expired", False)),
                )
            options = tuple(
                Option(id=o["id"], label=o["label"], recommended=bool(o.get("recommended", False)))
                for o in data["options"]
            )
            ask = Ask(
                id=data["id"],
                nonce=data["nonce"],
                dedupe_key=data["dedupe_key"],
                created=data["created"],
                module=data["module"],
                title=data["title"],
                body=data["body"],
                options=options,
                blocks=bool(data["blocks"]),
                action=action,
                expires=data["expires"],
                answer=answer,
                last_error=data.get("last_error"),
            )
        except (KeyError, TypeError, AttributeError):
            raise AskError("An ask file is missing a field or has one of the wrong kind.") from None
        if not is_id(ask.id):
            raise AskError("An ask file has an id that isn't valid.")
        try:
            _parse_time(ask.created)
            _parse_time(ask.expires)
        except ValueError:
            raise AskError("An ask file has a time that can't be read.") from None
        return ask


# --------------------------------------------------------------------------------------------- text rules

_PATH = re.compile(r"\w[/\\]\w")
_FILENAME = re.compile(r"\w\.(?:md|json|toml|py)\b", re.IGNORECASE)
_RUN_ID_IN_TEXT = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
_LONG_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{20,}(?![A-Za-z0-9])")
_CODE_CHARS = set("`{}<>")


def text_problem(s: str) -> str | None:
    """Why `s` can't be shown to a person as an ask or card text, or None if it can."""
    if not isinstance(s, str):
        return "it must be text"
    if any(unicodedata.category(c) == "Cc" for c in s):
        return "it has a control character"
    if _CODE_CHARS & set(s):
        return "it looks like code (backticks, braces or angle brackets)"
    if _PATH.search(s) or _FILENAME.search(s):
        return "it has a file path or file name"
    if _RUN_ID_IN_TEXT.search(s) or _LONG_TOKEN.search(s):
        return "it has an id"
    return None


def _check_text(name: str, s: Any, low: int, high: int) -> None:
    if not isinstance(s, str):
        raise AskError(f"The {name} must be text.")
    if not low <= len(s) <= high:
        raise AskError(f"The {name} must be {low} to {high} characters long; this one has {len(s)}.")
    problem = text_problem(s)
    if problem:
        raise AskError(f"The {name} is written to a person, but {problem}.")


_OPTION_ID = re.compile(r"\A[a-z0-9-]{1,20}\Z")
_MODULE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,59}\Z")
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")


def _check_options(options: Any) -> tuple:
    if not isinstance(options, (list, tuple)) or not 2 <= len(options) <= 4:
        raise AskError("An ask needs 2 to 4 options.")
    out = []
    for o in options:
        if not isinstance(o, Option):
            raise AskError("Each option must be an Option.")
        if not isinstance(o.id, str) or not _OPTION_ID.match(o.id):
            raise AskError("An option id must be 1 to 20 characters of lowercase letters, digits and dashes.")
        _check_text("option label", o.label, 1, LABEL_MAX)
        out.append(o)
    if len({o.id for o in out}) != len(out):
        raise AskError("Option ids must be different from each other.")
    if sum(1 for o in out if o.recommended) != 1:
        raise AskError("Exactly one option must be marked as recommended.")
    return tuple(out)


def _check_action(action: Any, options: tuple) -> Action:
    if not isinstance(action, Action):
        raise AskError("The action must be an Action.")
    if action.do not in ACTIONS:
        raise AskError("That action is not on the kernel's list of actions.")
    if action.on not in {o.id for o in options}:
        raise AskError("The action must run on one of the ask's option ids.")
    if not isinstance(action.params, dict) or not all(isinstance(k, str) for k in action.params):
        raise AskError("The action's parameters must be a dictionary with text keys.")
    if any(k in ("on", "do") for k in action.params):
        raise AskError("An action parameter can't be called on or do.")
    also = action.params.get("also_on", [])
    if not isinstance(also, list) or not {o.id for o in options} >= set(also):
        raise AskError("also_on must list option ids of this ask.")
    try:
        json.dumps(action.params)
    except (TypeError, ValueError):
        raise AskError("The action's parameters must be plain JSON values.") from None
    if action.do == "apply_proposal":
        if not is_run_id(action.params.get("run_id")):
            raise AskError("An apply_proposal action needs a valid run_id.")
        sha = action.params.get("plan_sha256")
        if not isinstance(sha, str) or not _SHA256.match(sha):
            raise AskError("An apply_proposal action needs plan_sha256 as 64 lowercase hex characters.")
    return action


def _check_common(module: Any, dedupe_key: Any, *, required_key: bool) -> None:
    if not isinstance(module, str) or not _MODULE.match(module):
        raise AskError("The module name must be 1 to 60 letters, digits, dots, dashes or underscores.")
    if dedupe_key is None and not required_key:
        return
    if (
        not isinstance(dedupe_key, str)
        or not 1 <= len(dedupe_key) <= 200
        or any(unicodedata.category(c) == "Cc" for c in dedupe_key)
    ):
        raise AskError("The dedupe key must be 1 to 200 characters of text with no control characters.")


# --------------------------------------------------------------------------------------------- time


def _parse_time(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("no UTC offset")
    return dt


def _zone(home: Path) -> timezone | ZoneInfo:
    """The configured `[time] zone`; UTC when the home has no config.toml."""
    if not (Path(home) / "config.toml").is_file():
        return timezone.utc
    return ZoneInfo(_config.load(home).zone)


def _now(home: Path, now: datetime | None) -> datetime:
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now needs a time with a UTC offset")
    return now.astimezone(_zone(home))


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# --------------------------------------------------------------------------------------------- files


def _open_dir(home: Path) -> Path:
    return Path(home) / "asks" / "open"


def _done_dir(home: Path) -> Path:
    return Path(home) / "asks" / "done"


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    try:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def _read(path: Path) -> Ask:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AskError("An ask file could not be read as JSON.") from None
    return Ask.load(data)


def _save_open(home: Path, ask: Ask) -> None:
    _write_atomic(_open_dir(home) / f"{ask.id}.json", ask.to_dict())


def _close(home: Path, ask: Ask) -> None:
    """Write the finished ask into done/ and remove it from open/."""
    _write_atomic(_done_dir(home) / f"{ask.id}.json", ask.to_dict())
    try:
        (_open_dir(home) / f"{ask.id}.json").unlink()
    except FileNotFoundError:
        pass


def _load_open(home: Path) -> list[Ask]:
    """Every readable open ask. A file that fails to load is skipped and logged, never raised."""
    found: list[Ask] = []
    d = _open_dir(home)
    if not d.is_dir():
        return found
    for p in sorted(d.glob("*.json")):
        try:
            ask = _read(p)
            if ask.id != p.stem:
                raise AskError("An ask file's id doesn't match its file name.")
        except AskError as e:
            log.warning("Skipped an ask file in asks/open that can't be loaded (%s): %s", p.name, e)
            continue
        if (_done_dir(home) / p.name).exists():
            continue  # closed already; a crash left the old copy behind
        found.append(ask)
    return found


def _expired(ask: Ask, now: datetime) -> bool:
    return now >= _parse_time(ask.expires)


# --------------------------------------------------------------------------------------------- raising


def _new_ask(home: Path, *, module, title, body, options, action, blocks, dedupe_key, expires_in, now) -> Ask:
    when = _now(home, now)
    with writer_lock(home):
        if dedupe_key is not None:
            for existing in _load_open(home):
                if existing.dedupe_key == dedupe_key and not _expired(existing, when):
                    return existing
        ask = Ask(
            id=new_id(),
            nonce=secrets.token_hex(6),
            dedupe_key=dedupe_key,
            created=_iso(when),
            module=module,
            title=title,
            body=body,
            options=options,
            blocks=blocks,
            action=action,
            expires=_iso(when + expires_in),
        )
        _save_open(home, ask)
        return ask


def raise_ask(
    home: Path,
    *,
    module: str,
    title: str,
    body: str,
    options: list,
    action: Action | None = None,
    blocks: bool = False,
    dedupe_key: str,
    expires_in: timedelta = timedelta(days=7),
    now: datetime | None = None,
) -> Ask:
    """Raise one decision. An open ask with the same `dedupe_key` is returned unchanged instead."""
    _check_common(module, dedupe_key, required_key=True)
    _check_text("title", title, 1, TITLE_MAX)
    _check_text("body", body, 0, BODY_MAX)
    opts = _check_options(options)
    act = None if action is None else _check_action(action, opts)
    if not isinstance(blocks, bool):
        raise AskError("blocks must be true or false.")
    if not isinstance(expires_in, timedelta) or expires_in <= timedelta(0):
        raise AskError("An ask must expire some time after it is raised.")
    return _new_ask(
        home, module=module, title=title, body=body, options=opts, action=act, blocks=blocks,
        dedupe_key=dedupe_key, expires_in=expires_in, now=now,
    )


def add_card(
    home: Path,
    *,
    module: str,
    title: str,
    body: str,
    dedupe_key: str | None = None,
    now: datetime | None = None,
) -> Ask:
    """Add an information card: no options, no action, dismissed rather than answered, kept 30 days."""
    _check_common(module, dedupe_key, required_key=False)
    _check_text("title", title, 1, TITLE_MAX)
    _check_text("body", body, 0, BODY_MAX)
    return _new_ask(
        home, module=module, title=title, body=body, options=(), action=None, blocks=False,
        dedupe_key=dedupe_key, expires_in=CARD_LIFETIME, now=now,
    )


# --------------------------------------------------------------------------------------------- reading


def list_open(home: Path, now: datetime | None = None) -> list[Ask]:
    """Open asks, not expired: blockers first, then asks with options, then cards; oldest first within each.

    A file that can't be loaded is skipped and logged (logger `midstory.asks`); the list never raises for it.
    """
    when = _now(home, now)
    live = [a for a in _load_open(home) if not _expired(a, when)]

    def rank(a: Ask) -> tuple:
        group = 0 if a.blocks else (2 if a.is_card else 1)
        return (group, _parse_time(a.created).astimezone(timezone.utc), a.id)

    return sorted(live, key=rank)


def get(home: Path, ask_id: str) -> Ask | None:
    """One ask or card, open or done. None if there is none."""
    if not is_id(ask_id):
        raise AskError("That is not a valid ask id.")
    for d in (_open_dir(home), _done_dir(home)):
        p = d / f"{ask_id}.json"
        if p.is_file():
            return _read(p)
    return None


# --------------------------------------------------------------------------------------------- closing


def _fresh_open(home: Path, ask_id: str) -> Ask:
    """The open ask, read again under the lock. Raises if it isn't open."""
    if not is_id(ask_id):
        raise AskError("That is not a valid ask id.")
    p = _open_dir(home) / f"{ask_id}.json"
    if not p.is_file() or (_done_dir(home) / p.name).exists():
        raise AskNotOpen("This ask is already closed or doesn't exist, so nothing was changed.")
    ask = _read(p)
    if ask.answer is not None:
        raise AskNotOpen("This ask has already been answered, so nothing was changed.")
    return ask


def _failure_reason(e: BaseException) -> str:
    if isinstance(e, MidstoryError):
        return str(e)
    return "The change could not be made because of an unexpected problem; check the Midstory log and try again."


def answer(
    home: Path,
    ask_id: str,
    *,
    option: str | None = None,
    text: str | None = None,
    nonce: str,
    via: str,
    handlers: Handlers,
    now: datetime | None = None,
) -> Ask:
    """Answer an ask: a compare-and-set under the writer lock. Free text alone only records and closes; it runs no action."""
    if not is_id(ask_id):
        raise AskError("That is not a valid ask id.")
    if not isinstance(via, str) or not 1 <= len(via) <= 40:
        raise AskError("An answer must say where it came from, in 1 to 40 characters.")
    if option is None and not (isinstance(text, str) and text.strip()):
        raise AskError("Choose an option or write a reply.")
    if text is not None and (not isinstance(text, str) or len(text) > ANSWER_TEXT_MAX):
        raise AskError(f"A written reply can be at most {ANSWER_TEXT_MAX} characters.")
    when = _now(home, now)
    with writer_lock(home):
        ask = _fresh_open(home, ask_id)
        if ask.is_card:
            raise AskError("This is an information card; it can be dismissed but not answered.")
        if not isinstance(nonce, str) or not secrets.compare_digest(nonce.encode(), ask.nonce.encode()):
            raise AskNotOpen("That answer doesn't match this ask, so nothing was changed.")
        if _expired(ask, when):
            raise AskNotOpen("This ask has expired, so nothing was changed.")
        if option is not None and option not in {o.id for o in ask.options}:
            raise AskError("That is not one of this ask's options.")
        text = text if text and text.strip() else None
        if text is not None and via.endswith("+voice"):
            _mark_voice_reply(home)  # before anything is applied or stored: the status and privacy checks look for this file

        if option is not None and ask.action is not None and (option == ask.action.on or option in ask.action.params.get("also_on", [])):
            handler = handlers.get(ask.action.do) if handlers else None
            if handler is None:
                _record_error(home, ask, "Midstory can't carry out this choice yet because nothing is set up to do it.")
                raise AskError("Midstory can't carry out this choice yet because nothing is set up to do it.")
            try:
                handler(ask, Action(on=option, do=ask.action.do, params=ask.action.params))  # `on` is the option chosen
            except Exception as e:
                _record_error(home, ask, _failure_reason(e))
                raise
        elif option is not None and ask.action is not None and ask.action.do == "apply_proposal":
            decline = handlers.get("decline_proposal") if handlers else None  # a no: tell whoever asked, apply nothing
            if decline is not None:
                try:
                    decline(ask, Action(on=option, do="decline_proposal", params={"run_id": ask.action.params.get("run_id")}))
                except Exception as e:  # noqa: BLE001 - an answer of no is never held up by housekeeping
                    log.warning("Noting a declined proposal failed: %s", _failure_reason(e))

        done = Ask(**{**_fields(ask), "answer": Answer(option=option, text=text, at=_iso(when), via=via), "last_error": None})
        _close(home, done)
        return done


def _mark_voice_reply(home: Path) -> None:
    """Note that a spoken reply's text is about to be stored (one small file; the retention step removes it when none is left)."""
    from midstory.storage.fsio import write_atomic

    path = Path(home) / _config.VOICE_REPLY_FILE
    try:
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, b"a spoken reply's text is kept\n", 0o600)
    except OSError:
        raise AskError("Midstory could not record that a spoken reply is kept, so nothing was changed.") from None


def _fields(ask: Ask) -> dict:
    return {f: getattr(ask, f) for f in Ask.__dataclass_fields__}


def _record_error(home: Path, ask: Ask, reason: str) -> None:
    _save_open(home, Ask(**{**_fields(ask), "last_error": reason}))


def dismiss(home: Path, card_id: str, now: datetime | None = None) -> Ask:
    """Dismiss an information card. Asks with options are answered, not dismissed."""
    if not is_id(card_id):
        raise AskError("That is not a valid card id.")
    when = _now(home, now)
    with writer_lock(home):
        card = _fresh_open(home, card_id)
        if not card.is_card:
            raise AskError("This is a decision with options; it has to be answered, not dismissed.")
        done = Ask(**{**_fields(card), "answer": Answer(None, None, _iso(when), "user", dismissed=True)})
        _close(home, done)
        return done


def withdraw(home: Path, *, module: str, key_prefix: str, keep: str, now: datetime | None = None) -> list[str]:
    """Close, unanswered, the open asks from `module` whose dedupe key starts with `key_prefix`, except the one keyed `keep`:
    a newer question has replaced them (for example the module changed again before its first question was answered).
    Nothing is applied. Returns the closed ids."""
    when = _now(home, now)
    closed: list[str] = []
    with writer_lock(home):
        for ask in _load_open(home):
            key = ask.dedupe_key or ""
            if ask.module == module and key.startswith(key_prefix) and key != keep:
                _close(home, Ask(**{**_fields(ask), "answer": Answer(None, None, _iso(when), "kernel", dismissed=True)}))
                closed.append(ask.id)
    return closed


def expire(home: Path, *, handlers: Handlers, now: datetime | None = None) -> list[str]:
    """Close every open ask past its expiry as unanswered. Nothing is ever applied by expiry.

    An `apply_proposal` ask also has its proposal discarded through `handlers["discard_proposal"]` if one is registered.
    If that handler fails the ask stays open with the reason and is tried again next time. Returns the closed ids.
    """
    when = _now(home, now)
    closed: list[str] = []
    with writer_lock(home):
        for ask in _load_open(home):
            if not _expired(ask, when):
                continue
            if ask.action is not None and ask.action.do == "apply_proposal":
                discard = handlers.get("discard_proposal") if handlers else None
                if discard is not None:
                    params = {"run_id": ask.action.params.get("run_id")}
                    try:
                        discard(ask, Action(on=ask.action.on, do="discard_proposal", params=params))
                    except Exception as e:
                        log.warning("Discarding the proposal for an expired ask failed: %s", _failure_reason(e))
                        _record_error(home, ask, _failure_reason(e))
                        continue
            done = Ask(**{**_fields(ask), "answer": Answer(None, None, _iso(when), "kernel", expired=True)})
            _close(home, done)
            closed.append(ask.id)
    return closed


__all__ = [
    "ACTIONS", "Action", "Answer", "Ask", "AskError", "AskNotOpen", "Option", "SCHEMA",
    "add_card", "answer", "dismiss", "expire", "get", "list_open", "raise_ask", "text_problem",
]
