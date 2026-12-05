"""The Lookout's JSON API for native apps (`/api/v1/...`), served by the same server as the pages.

Every response is JSON with a `schema` (`midstory.api.<kind>/1`); every error is one plain sentence in `{"error": ...}`.
The checks run in this order, and each is a refusal before anything is read or changed:

1. `Host` is checked by the server before this module is reached (421).
2. Any request with an `Origin` header is refused (403): browsers send one, native apps don't.
3. The route must exist (404) and take that method (405).
4. Everything but `pair` and `proof` needs `Authorization: Bearer <token>` of a paired `app` device (401). Only the `Bearer`
   scheme is parsed, cookies are never read here, and `WWW-Authenticate: Basic` is never sent.
5. A POST must say how long it is (not chunked, 411), within 64 KB (413, before a byte is read), and be `application/json` (415).

Answers and undo go through the functions the pages use (`asks.answer` with its compare-and-set nonce, the apply-ask plan
check, `Writer.undo`). No route here reaches a setup action. Nothing here logs a token or the `Authorization` header.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime
from typing import Any, Callable

from midstory import asks as asks_mod
from midstory import itemnotes
from midstory import status as status_mod
from midstory import voice
from midstory.errors import MidstoryError, Refused
from midstory.ids import is_id, is_run_id
from midstory.lookout import pairing, theme

log = logging.getLogger("midstory.lookout")

PREFIX = "/api/v1/"
API_VERSION = 1
MAX_BODY = 64 * 1024
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{16,128}")
_CODE = re.compile(r"[A-Za-z0-9_-]{16,128}")
_UNKNOWN = "Midstory could not do that because of an unexpected problem; check the Midstory log and try again."
_PERSON_MODULES = ("you", "person")  # the reserved module ids for a change the person made themselves


class ApiError(Exception):
    """Ends a request with a status and one plain sentence."""

    def __init__(self, status: int, sentence: str) -> None:
        super().__init__(sentence)
        self.status = status
        self.sentence = sentence


def _schema(kind: str) -> str:
    return f"midstory.api.{kind}/1"


# ------------------------------------------------------------------------------------------------ entry point


def refuse(h, status: int, sentence: str) -> None:
    """A refusal the server makes before routing (a `Host` that is not allowed), still in the API's JSON shape."""
    h._send(status, json.dumps({"error": sentence}).encode("utf-8"), "application/json; charset=utf-8")


def handle(h) -> None:
    """Answer one request under `/api/`. `h` is the server's request handler (Host is already checked)."""
    try:
        status, body = _run(h)
    except ApiError as exc:
        status, body = exc.status, {"error": exc.sentence}
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception:
        log.exception("The Lookout API hit an unexpected problem")
        status, body = 500, {"error": "Something went wrong inside the Lookout; check the Midstory log."}
    h._send(status, json.dumps(body).encode("utf-8"), "application/json; charset=utf-8")


def _run(h) -> tuple[int, dict]:
    if h.headers.get("Origin") is not None:
        raise ApiError(403, "That request came from a web page, which the API never answers.")
    path = h.path.split("?", 1)[0]
    if not path.startswith(PREFIX):
        raise ApiError(404, "There is nothing at that address.")
    if path[len(PREFIX):].startswith("voice-notes/"):
        return _voice_route(h, path[len(PREFIX):])
    route, args = _match(path[len(PREFIX):])
    handler, method, needs_token = ROUTES[route]
    if h.command != method:
        raise ApiError(405, f"That address only answers {method}.")
    device = None
    if needs_token:
        device = _bearer_device(h)
    body: dict = {}
    if method == "POST":
        body = _read_json(h)
    return handler(h, device, body, *args)


def _match(rest: str) -> tuple[str, tuple]:
    parts = rest.split("/")
    if len(parts) == 1 and parts[0] in ("pair", "proof", "hello", "summary", "asks", "changes", "note", "targets", "page-code"):
        return parts[0], ()
    if len(parts) == 3 and parts[0] == "asks" and parts[2] in ("answer", "dismiss"):
        return f"asks/{parts[2]}", (parts[1],)
    if len(parts) == 3 and parts[0] == "changes" and parts[2] == "undo":
        return "changes/undo", (parts[1],)
    raise ApiError(404, "There is nothing at that address.")


def _bearer_device(h) -> dict:
    """The paired `app` device behind the Bearer token, or a 401. Any other scheme, and every cookie, is ignored."""
    token = ""
    parts = (h.headers.get("Authorization") or "").split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        token = parts[1].strip()
    device = None
    if token:
        try:
            device = pairing.check_bearer(h.server.home, token, h.server.ctx.now())
        except OSError:
            device = None
    if device is None:
        raise ApiError(401, "This app isn't paired with this Midstory. Pair it again with a new code.")
    return device


def _read_json(h) -> dict:
    if h.headers.get("Transfer-Encoding") is not None:
        raise ApiError(411, "The request must say how long it is; chunked requests are not accepted.")
    length_text = h.headers.get("Content-Length")
    if length_text is None:
        raise ApiError(411, "The request must say how long it is.")
    if not re.fullmatch(r"[0-9]{1,7}", length_text):
        raise ApiError(400, "That request says how long it is in a way that cannot be read.")
    length = int(length_text)
    if length > MAX_BODY:
        raise ApiError(413, "That request is too large.")
    ctype = (h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise ApiError(415, "The API only takes application/json.")
    raw = h.rfile.read(length)
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError(400, "That body could not be read as JSON.") from None
    if not isinstance(data, dict):
        raise ApiError(400, "The body must be a JSON object.")
    return data


def _text(body: dict, key: str, limit: int, *, required: bool = False) -> str | None:
    value = body.get(key)
    if value is None:
        if required:
            raise ApiError(400, f"The body needs a \"{key}\".")
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise ApiError(400, f"\"{key}\" must be text of at most {limit} characters.")
    return value


def _sentence_status(exc: BaseException) -> tuple[int, str]:
    if isinstance(exc, (asks_mod.AskNotOpen, Refused)):
        return 409, str(exc)
    if isinstance(exc, MidstoryError):
        return 400, str(exc)
    log.exception("An API request failed unexpectedly")
    return 500, _UNKNOWN


# ------------------------------------------------------------------------------------------------ routes


def _pair(h, _device, body: dict):
    code = _text(body, "code", 128, required=True)
    kind = _text(body, "kind", 10) or "app"
    if kind not in pairing.KINDS:
        raise ApiError(400, "A device is either a browser or an app.")
    if kind == "browser" and not h._is_local():  # a browser token (the Mac app's web view) only goes to this computer
        raise ApiError(403, "A browser can only be paired from this computer.")
    name = pairing.clean_name(_text(body, "name", 200) or "") or "App"
    platform = _text(body, "platform", 20) or "other"
    if platform not in pairing.PLATFORMS:
        platform = "other"
    _text(body, "app_version", 40)
    if not _CODE.fullmatch(code):
        raise ApiError(401, "That pairing code was already used or has expired.")
    try:
        token = pairing.use_code(h.server.home, code, name, h.server.ctx.now(), kind=kind, platform=platform)
    except pairing.PairingError as exc:
        raise ApiError(409, str(exc)) from None
    except OSError:
        log.exception("Pairing failed unexpectedly")
        raise ApiError(500, "Pairing could not be saved; check the Midstory log.") from None
    if token is None:
        raise ApiError(401, "That pairing code was already used or has expired.")
    device_id = hashlib.sha256(token.encode("utf-8")).hexdigest()[:8]
    import midstory

    return 200, {
        "schema": _schema("paired"), "token": token, "device_id": device_id,
        "kernel": getattr(midstory, "__version__", ""), "api": API_VERSION,
    }


def _proof(h, _device, _body):
    query = h.path.partition("?")[2]
    values: dict[str, str] = {}
    for part in query.split("&"):
        key, _, value = part.partition("=")
        values.setdefault(key, value)
    challenge, device_id = values.get("c", ""), values.get("d", "")
    if not _CHALLENGE.fullmatch(challenge):
        raise ApiError(400, "Give a challenge of 16 to 128 letters, digits, - or _ as c.")
    key = pairing.proof_key(h.server.home, device_id)
    if key is None:
        raise ApiError(404, "No paired app has that id.")
    mac = hmac.new(key.encode("ascii"), challenge.encode("ascii"), hashlib.sha256).hexdigest()
    return 200, {"schema": _schema("proof"), "proof": mac}


def proof_for(token: str, challenge: str) -> str:
    """What an app computes to check the server: HMAC-SHA256 of the challenge, keyed by the hex SHA-256 of its own token."""
    key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return hmac.new(key.encode("ascii"), challenge.encode("ascii"), hashlib.sha256).hexdigest()


def _hello(h, device, _body):
    import midstory

    return 200, {
        "schema": _schema("hello"), "kernel": getattr(midstory, "__version__", ""), "api": API_VERSION,
        "device_id": device["id"], "name": device["name"], "local": h._is_local(),
    }


def _page_code(h, device, _body):
    """A one-time code (60 seconds, once) the paired app takes to `/pair/<code>` in its own web view, which then gets a session
    cookie as a child of this app device. The bearer check already says `device` is an `app` device (a cookie never gets here)."""
    try:
        made = pairing.new_page_code(h.server.home, device["id"], h.server.ctx.now())
    except OSError:
        log.exception("A page code could not be saved")
        raise ApiError(500, "The page code could not be saved; check the Midstory log.") from None
    if made is None:
        raise ApiError(401, "This app isn't paired with this Midstory. Pair it again with a new code.")
    code, ends = made
    return 200, {"schema": _schema("page-code"), "code": code, "expires": ends.strftime("%Y-%m-%dT%H:%M:%SZ")}


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _summary(h, _device, _body):
    home, ctx = h.server.home, h.server.ctx
    summary = status_mod.summary(home, ctx.jobs(), ctx.now())
    try:
        newest = ctx.writer().history(1)
    except MidstoryError:
        newest = []
    try:
        chosen = theme.load(home)
    except Exception:  # noqa: BLE001 - the apps never lose their summary over a colour
        chosen = theme.DEFAULT
    return 200, {
        "schema": _schema("summary"), "waiting": summary.open_asks, "blocking": summary.blockers,
        "status": status_mod.render_text(summary), "all_well": summary.all_well,
        "newest_change": _iso(newest[0].at) if newest else None,
        "theme": chosen,  # the one Lookout-wide colour theme, so the apps colour their own screens to match
    }


def _plan_json(plan) -> dict | None:
    if plan is None:
        return None
    return {"ok": plan[0] == "ok", "diffs": [{"path": path, "diff": diff} for path, diff in plan[1]]}


def _applying_options(ask) -> list:
    """The option ids that make the server run an apply action (and so need a plan it can show). The one rule: `_answer` and a
    voice reply refuse exactly these when the plan can't be shown, and the apps block exactly these (the `applies` field)."""
    action = ask.action
    if action is None or action.do != "apply_proposal":
        return []
    return [action.on, *action.params.get("also_on", [])]


def _asks(h, _device, _body):
    from midstory.lookout.server import _apply_plan

    home = h.server.home
    out = []
    drafts = voice.drafts_by_question(home)
    for a in asks_mod.list_open(home, h.server.ctx.now()):
        item = {
            "id": a.id, "nonce": a.nonce, "kind": "card" if a.is_card else "question", "title": a.title, "body": a.body,
            "options": [{"id": o.id, "label": o.label, "recommended": bool(o.recommended)} for o in a.options],
            "applies": [o for o in _applying_options(a) if isinstance(o, str)],
            "blocks": a.blocks, "created": a.created, "expires": a.expires, "plan": _plan_json(_apply_plan(home, a)),
        }
        if a.id in drafts:  # a spoken draft reply waiting for Send; absent when there is none
            item["draft"] = drafts[a.id]
        out.append(item)
    return 200, {"schema": _schema("asks"), "asks": out}


def _answer(h, device, body: dict, ask_id: str):
    from midstory.lookout.server import _apply_plan

    home, ctx = h.server.home, h.server.ctx
    if not is_id(ask_id):
        raise ApiError(404, "There is nothing at that address.")
    option = _text(body, "option", 200)
    text = _text(body, "text", asks_mod.ANSWER_TEXT_MAX)
    nonce = _text(body, "nonce", 200, required=True)
    try:
        ask = asks_mod.get(home, ask_id)
        if ask is None:
            raise ApiError(404, "That question is no longer open.")
        action = ask.action
        if option and action is not None and action.do == "apply_proposal":
            runs_it = option in _applying_options(ask)
            plan = _apply_plan(home, ask)
            if runs_it and (plan is None or plan[0] != "ok"):
                raise ApiError(409, "The planned changes for this question could not be shown, so it cannot be approved here.")
        asks_mod.answer(
            home, ask_id, option=option or None, text=text if text and text.strip() else None, nonce=nonce,
            via=f"app-{device['platform']}", handlers=ctx.handlers(), now=ctx.now(),
        )
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(*_sentence_status(exc)) from None
    return 200, {"schema": _schema("answered"), "id": ask_id}


def _dismiss(h, _device, _body, ask_id: str):
    if not is_id(ask_id):
        raise ApiError(404, "There is nothing at that address.")
    try:
        asks_mod.dismiss(h.server.home, ask_id, h.server.ctx.now())
    except Exception as exc:
        raise ApiError(*_sentence_status(exc)) from None
    return 200, {"schema": _schema("dismissed"), "id": ask_id}


def _changes(h, _device, _body):
    try:
        history = h.server.ctx.writer().history(20)
    except MidstoryError as exc:
        raise ApiError(500, str(exc)) from None
    undone = {c.undoes for c in history if c.kind == "undo" and c.undoes}
    out = [{
        "run_id": c.run_id, "kind": c.kind, "summary": c.summary, "module": c.module, "at": _iso(c.at), "files": len(c.files),
        "person": c.module in _PERSON_MODULES, "via": c.via, "can_undo": c.kind == "apply" and not c.pruned and c.run_id not in undone,
    } for c in history]
    return 200, {"schema": _schema("changes"), "changes": out}


def _undo(h, _device, _body, run_id: str):
    if not is_run_id(run_id):
        raise ApiError(400, "That is not a valid run id.")
    try:
        h.server.ctx.writer().undo(run_id)
    except Exception as exc:
        raise ApiError(*_sentence_status(exc)) from None
    return 200, {"schema": _schema("undone"), "run_id": run_id}


MAX_TARGET_LINES = 50
_INTENTS = ("detail", "reword")


def _targets(h, _device, _body):
    from midstory.lookout import pages_notes

    home, ctx = h.server.home, h.server.ctx
    open_asks = [
        {"id": a.id, "kind": "card" if a.is_card else "question", "title": a.title} for a in asks_mod.list_open(home, ctx.now())
    ]
    allowed = pages_notes.allowed_paths(pages_notes.today_day(home, ctx.now()))
    try:
        found = itemnotes.items_today(ctx.writer(), allowed)
    except MidstoryError as exc:
        raise ApiError(500, str(exc)) from None
    lines = [
        {"item": it.id, "path": it.path, "text": it.text, "can_reword": it.path == itemnotes.REWORD_PATH}
        for it in found[:MAX_TARGET_LINES]
    ]
    return 200, {"schema": _schema("targets"), "asks": open_asks, "lines": lines}


def _note(h, device, body: dict):
    """Typed text from a paired app, tied to one line: the page form's rule (a detail now, or a kept reword request), as module
    `you`, with `via` set here from the paired device and never taken from the body."""
    from midstory.lookout.pages_notes import allowed_paths, today_day

    home, ctx = h.server.home, h.server.ctx
    ident = _text(body, "item", 600, required=True)
    intent = _text(body, "intent", 20, required=True)
    text = _text(body, "text", itemnotes.MAX_TEXT, required=True)
    if intent not in _INTENTS:
        raise ApiError(400, "The intent must be \"detail\" or \"reword\".")
    try:
        path, _digest = itemnotes.parse_id(ident)
    except Refused:
        raise ApiError(400, "That is not an item id; take one from the targets list.") from None
    allowed = allowed_paths(today_day(home, ctx.now()))
    if path not in allowed:
        raise ApiError(422, "That line is not one Midstory can add a note to today.")
    via = f"app-{device['platform']}"
    try:
        writer = ctx.writer()
        if intent == "detail":
            run_id = itemnotes.add_detail(writer, ident, text, allowed, via=via)
            return 200, {"schema": _schema("note"), "intent": "detail", "run_id": run_id, "kept": False}
        itemnotes.request_reword(writer, ident, text, allowed, ctx.now(), via=via)
    except Exception as exc:
        raise ApiError(*_sentence_status(exc)) from None
    return 200, {"schema": _schema("note"), "intent": "reword", "run_id": None, "kept": True}


# route -> (function, method, needs a bearer token). The setup actions are not here and never will be.
ROUTES: dict[str, tuple[Callable[..., Any], str, bool]] = {
    "pair": (_pair, "POST", False),
    "proof": (_proof, "GET", False),
    "hello": (_hello, "GET", True),
    "summary": (_summary, "GET", True),
    "asks": (_asks, "GET", True),
    "asks/answer": (_answer, "POST", True),
    "asks/dismiss": (_dismiss, "POST", True),
    "changes": (_changes, "GET", True),
    "changes/undo": (_undo, "POST", True),
    "note": (_note, "POST", True),
    "targets": (_targets, "GET", True),
    "page-code": (_page_code, "POST", True),
}


# ------------------------------------------------------------------------------------------------ voice notes
#
# `PUT/GET /api/v1/voice-notes/<id>` and `POST .../to-today`, `.../discard`, `.../send`. They take the same checks as every route
# (Origin and Host before this point, a bearer token of a paired app device here). The upload has its own body rules (audio only,
# 4 MB from Content-Length before a byte is read, the details in the X-Midstory-Note header), so it does not use `_read_json`.
# The work is in `midstory.voice`; nothing here transcribes, writes a note or answers an ask on its own.

_VOICE_METHODS = {"": ("PUT", "GET"), "to-today": ("POST",), "discard": ("POST",), "send": ("POST",)}
VOICE_HEADER = "X-Midstory-Note"
ORIGIN_HEADER = "X-Midstory-Origin"  # an app may say the recording came from the watch; the watch itself holds no token


def _voice_route(h, rest: str) -> tuple[int, dict]:
    parts = rest.split("/")
    if len(parts) not in (2, 3) or not is_id(parts[1]) or (len(parts) == 3 and parts[2] not in ("to-today", "discard", "send")):
        raise ApiError(404, "There is nothing at that address.")
    note_id, action = parts[1], (parts[2] if len(parts) == 3 else "")
    allowed = _VOICE_METHODS[action]
    if h.command not in allowed:
        raise ApiError(405, f"That address only answers {' and '.join(allowed)}.")
    device = _bearer_device(h)
    try:
        if action == "":
            return _voice_put(h, device, note_id) if h.command == "PUT" else _voice_get(h, device, note_id)
        body = _read_json(h)
        if action == "send":
            return _voice_send(h, device, body, note_id)
        return _voice_resolve(h, note_id, action)
    except ApiError:
        raise
    except voice.VoiceError as exc:
        raise ApiError(exc.status, str(exc)) from None
    except Exception as exc:
        raise ApiError(*_sentence_status(exc)) from None


def _voice_put(h, device: dict, note_id: str) -> tuple[int, dict]:
    ctx = h.server.ctx
    status, body = voice.intake(
        h.server.home, device, note_id, header=h.headers.get(VOICE_HEADER), content_type=h.headers.get("Content-Type") or "",
        length_text=h.headers.get("Content-Length"), chunked=h.headers.get("Transfer-Encoding") is not None, rfile=h.rfile, now=ctx.now(),
        origin=(h.headers.get(ORIGIN_HEADER) or "").strip().lower() or None,
    )
    if status == 201 or body.get("state") == "received":  # the usual path: start the step now; the tick is the backstop
        voice.start_process(h.server.home)
    return status, _with_receipt(h.server.home, device, body)


def _voice_get(h, device: dict, note_id: str) -> tuple[int, dict]:
    note = voice.load_note(h.server.home, note_id)
    if note is None:
        raise ApiError(404, "There is no voice note with that id.")
    return 200, _with_receipt(h.server.home, device, voice.public(note))


def _with_receipt(home, device: dict, body: dict) -> dict:
    """The note as the API shows it, plus `receipt` for the device that asked: the proof that the Mac holds these exact bytes. The
    digest itself is never shown (`voice.public`); only a device that holds its token and its own digest can check the receipt."""
    note = voice.load_note(home, body.get("id", ""))
    key = pairing.proof_key(home, device["id"])
    sha = (note or {}).get("body", {}).get("sha256")
    if key is not None and isinstance(sha, str):
        body = dict(body, receipt=voice.receipt(key, body["id"], sha))
    return body


def _voice_resolve(h, note_id: str, action: str) -> tuple[int, dict]:
    home, ctx = h.server.home, h.server.ctx
    if action == "to-today":
        run_id = voice.to_today(home, ctx.writer(), note_id, ctx.now())
        return 200, {"schema": _schema("result"), "ok": True, "message": "Added to today's note.", "state": "added", "change": run_id}
    voice.discard(home, note_id, ctx.now())
    return 200, {"schema": _schema("result"), "ok": True, "message": "Discarded.", "state": "discarded", "change": None}


def _voice_send(h, device: dict, body: dict, note_id: str) -> tuple[int, dict]:
    """Send a draft reply: an ordinary answer with the stored text, chosen and seen by the person (optionally with an option),
    never from the watch. The nonce is the ask's own, as for any answer."""
    from midstory.lookout.server import _apply_plan

    home, ctx = h.server.home, h.server.ctx
    if (h.headers.get(ORIGIN_HEADER) or "").strip().lower() == "watch" or device.get("platform") == "watch":
        raise ApiError(403, "The watch can't send a reply. Open Midstory on your phone or your Mac and press Send there.")
    option = _text(body, "option", 200)
    nonce = _text(body, "nonce", 200, required=True)
    def plan_ok(ask, chosen):
        action = ask.action
        if action is not None and action.do == "apply_proposal":
            runs_it = chosen in _applying_options(ask)
            plan = _apply_plan(home, ask)
            if runs_it and (plan is None or plan[0] != "ok"):
                raise ApiError(409, "The planned changes for this question could not be shown, so it cannot be approved here.")

    voice.send_reply(
        home, note_id, nonce=nonce, option=option, via=f"app-{device['platform']}+voice", handlers=ctx.handlers(), now=ctx.now(),
        plan_ok=plan_ok,
    )
    return 200, {"schema": _schema("result"), "ok": True, "message": "Sent.", "state": "answered", "change": None}
