"""First run: a setup-only server for a computer that has no Midstory home yet (`midstory setup`).

It listens on 127.0.0.1 only (a free port) and answers one person: whoever opens the one-time setup link it printed, from this
computer. The link follows the pairing rules (random, 10 minutes, one use, opening it spends nothing, pressing the button does).
The form makes the home through the same `setup_actions.init_home` that `midstory init` uses, then pairs this browser to the new
home and hands the same port to the normal Lookout (see `server.make_server(..., sock=...)`), landing on the Setup page.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from midstory import devlog, setup_actions
from midstory.errors import MidstoryError, Refused
from midstory.lookout import pairing
from midstory.lookout.render import esc
from midstory.lookout.server import CSP, MAX_BODY

log = logging.getLogger("midstory.lookout")

CODE_TTL = pairing.CODE_TTL
SESSION_COOKIE = "midstory_setup"
_STATIC = Path(__file__).resolve().parent / "static"
_UNKNOWN = "Midstory could not do that because of an unexpected problem; check the Midstory log and try again."


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest()


def _page(title: str, body: str) -> bytes:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f'<title>{esc(title)} - Midstory</title><link rel="stylesheet" href="/static/lookout.css"></head>'
        f"<body><main><h1>{esc(title)}</h1>{body}</main></body></html>"
    ).encode("utf-8")


class SetupServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self, *, default_home: Path, port: int = 0, now: Callable[[], datetime] | None = None,
        discover: Callable[[], list[Path]] | None = None,
    ) -> None:
        super().__init__(("127.0.0.1", port), _SetupHandler)  # the literal loopback address: nothing else is ever listened on
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.default_home = Path(default_home)
        self._discover = discover or setup_actions.discover_notes_folders
        self._found: list[Path] | None = None
        self.token = secrets.token_urlsafe(32)
        port_now = self.server_address[1]
        self.hosts = frozenset({f"127.0.0.1:{port_now}", f"localhost:{port_now}"})
        self._lock = threading.Lock()
        self._code_hash: str | None = None
        self._code_expires: datetime | None = None
        self._sessions: set[str] = set()
        self.handover: Path | None = None  # set when the home is made; the caller then serves the normal Lookout

    # ------------------------------------------------------------ the one-time link

    def new_code(self) -> str:
        code = secrets.token_urlsafe(24)
        with self._lock:
            self._code_hash = _hash(code)
            self._code_expires = self.now() + CODE_TTL
        return code

    def code_is_open(self, code: str) -> bool:
        with self._lock:
            return self._open(code)

    def _open(self, code: str) -> bool:
        return (
            self._code_hash is not None
            and self._code_expires is not None
            and self.now() < self._code_expires
            and hmac.compare_digest(self._code_hash, _hash(code))
        )

    def spend_code(self, code: str) -> str | None:
        """Spend the code and open a session for this browser, or None when the code is wrong, spent or expired."""
        with self._lock:
            ok = self._open(code)
            if self._code_hash is not None and hmac.compare_digest(self._code_hash, _hash(code)):
                self._code_hash = None  # spent, whatever happens next
            if not ok:
                return None
            session = secrets.token_urlsafe(32)
            self._sessions.add(session)
            return session

    def session_ok(self, session: str) -> bool:
        with self._lock:
            return any(hmac.compare_digest(session, s) for s in self._sessions) if session else False

    def found_folders(self) -> list[Path]:
        if self._found is None:
            try:
                self._found = list(self._discover())
            except Exception:
                self._found = []
        return self._found


class _SetupHandler(BaseHTTPRequestHandler):
    server: SetupServer
    server_version = "Midstory"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30  # a client that stops sending is dropped instead of holding a thread

    def log_message(self, format, *args):  # noqa: A002 - paths hold the one-time code, so no request line is ever logged
        return

    # ------------------------------------------------------------ output

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra: list[tuple[str, str]] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for k, v in extra or []:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _fail(self, code: int, sentence: str) -> None:
        self._send(code, _page(str(code), f'<div class="notice error">{esc(sentence)}</div>'))

    def send_error(self, code, message=None, explain=None):
        self._fail(code, "That request is not something setup can do.")

    def _locked_out(self, sentence: str = "Open the setup link that `midstory setup` printed, on this computer.") -> None:
        self._send(401, _page("Setup", f"<p>{esc(sentence)}</p>"))

    # ------------------------------------------------------------ checks

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").strip().lower() in self.server.hosts

    def _client_ok(self) -> bool:
        import ipaddress

        try:
            return ipaddress.ip_address(str(self.client_address[0]).split("%", 1)[0]).is_loopback
        except ValueError:
            return False

    def _origin_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        source = self.headers.get("Origin") or self.headers.get("Referer")
        if not source:
            return False
        try:
            parts = urlsplit(source)
        except ValueError:
            return False
        return parts.scheme == "http" and parts.netloc.lower() == host

    def _session(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                return value.strip()
        return ""

    def _read_form(self) -> dict | None:
        length = self.headers.get("Content-Length") or ""
        if not re.fullmatch(r"[0-9]{1,7}", length):
            self._fail(400, "That request says how long it is in a way that cannot be read.")
            return None
        if int(length) > MAX_BODY:
            self._fail(413, "That request is too large.")
            return None
        raw = self.rfile.read(int(length))
        if not self._origin_ok():
            self._fail(403, "That request did not come from the setup page, so nothing was changed.")
            return None
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/x-www-form-urlencoded":
            self._fail(415, "Setup only takes forms.")
            return None
        try:
            return parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=20)
        except (UnicodeDecodeError, ValueError):
            self._fail(400, "That form could not be read.")
            return None

    # ------------------------------------------------------------ routing

    def _handle(self) -> None:
        try:
            if not self._client_ok() or not self._host_ok():
                return self._fail(421, "This address is not one setup answers to.")
            path = urlsplit(self.path).path
            if self.command == "GET":
                return self._get(path)
            if self.command == "POST":
                return self._post(path)
            return self._fail(405, "Setup only answers GET and POST.")
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            log.exception("Setup hit an unexpected problem")
            try:
                self._fail(500, "Something went wrong inside setup; check the Midstory log.")
            except Exception:
                pass

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _handle

    def _get(self, path: str) -> None:
        if path == "/static/lookout.css":
            return self._send(200, (_STATIC / "lookout.css").read_bytes(), "text/css; charset=utf-8")
        if path.startswith("/setup/"):
            code = path[len("/setup/"):]
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", code) or not self.server.code_is_open(code):
                return self._locked_out("That setup link was already used or has expired. Run `midstory setup` again for a new one.")
            body = (
                "<p>Midstory will make its own folder and connect your notes. Nothing is sent anywhere. "
                "Only continue if you are the one at this computer.</p>"
                f'<form method="post" action="/setup/{esc(code)}"><button type="submit" class="recommended">Start setting up</button></form>'
            )
            return self._send(200, _page("Set up Midstory?", body))
        if path == "/setup":
            if not self.server.session_ok(self._session()):
                return self._locked_out()
            return self._send(200, _form_page(self.server, None, {}))
        if path == "/":
            return self._send(303, b"", "text/plain", [("Location", "/setup")])
        return self._fail(404, "There is nothing at that address.")

    def _post(self, path: str) -> None:
        if path.startswith("/setup/") and path != "/setup/run":
            if self._read_form() is None:
                return
            code = path[len("/setup/"):]
            session = self.server.spend_code(code) if re.fullmatch(r"[A-Za-z0-9_-]{16,128}", code) else None
            if session is None:
                return self._locked_out("That setup link was already used or has expired. Run `midstory setup` again for a new one.")
            cookie = f"{SESSION_COOKIE}={session}; Path=/; HttpOnly; SameSite=Strict"
            return self._send(303, b"", "text/plain", [("Location", "/setup"), ("Set-Cookie", cookie)])
        if path == "/setup/run":
            if not self.server.session_ok(self._session()):
                return self._locked_out()
            form = self._read_form()
            if form is None:
                return
            given = (form.get("token") or [""])[0]
            if not hmac.compare_digest(given.encode("utf-8", "replace"), self.server.token.encode()):
                return self._fail(403, "That page is out of date, so nothing was changed. Go back, reload and try again.")
            return self._run(form)
        return self._fail(404, "There is nothing at that address.")

    def _run(self, form: dict) -> None:
        def field(name: str) -> str:
            return (form.get(name) or [""])[0].strip()

        values = {k: field(k) for k in ("how", "found", "typed", "zone", "home")}
        devlog.write(self.server.default_home, "ui", "action POST /setup/run start")
        try:
            home = _checked_home(values["home"])
            how = values["how"]
            if how == "found":
                vault, managed = values["found"], False
            elif how == "typed":
                vault, managed = values["typed"], False
            elif how == "new":
                vault, managed = None, True
            else:
                raise Refused("Choose where your notes are.")
            if not vault and not managed:
                raise Refused("Say which notes folder to use, or choose a new notes folder.")
            setup_actions.init_home(home, vault=vault, managed=managed, zone=values["zone"] or None)
            now = self.server.now()
            agent = self.headers.get("User-Agent")
            token = pairing.use_code(
                home, pairing.new_code(home, now), setup_device_name(agent), now,
                platform=pairing.platform_from_agent(agent),
            )
            if token is None:  # a brand-new code, spent at once: cannot happen unless the state folder was broken
                raise MidstoryError("The home was made, but this browser could not be paired; run `midstory lookout open`.")
        except Exception as exc:
            if not isinstance(exc, MidstoryError):
                log.exception("First-run setup failed unexpectedly")
            sentence = str(exc) if isinstance(exc, MidstoryError) else _UNKNOWN
            devlog.write(self.server.default_home, "ui", f"banner error {sentence}")
            devlog.write(self.server.default_home, "ui", "result /setup/run error")
            return self._send(200, _form_page(self.server, sentence, values))
        cookie = f"{pairing.COOKIE}={token}; Max-Age={pairing.COOKIE_MAX_AGE}; Path=/; HttpOnly; SameSite=Strict"
        self.server.handover = home
        devlog.write(home, "ui", "result /setup/run ok: the home was made and this browser paired")
        # Stop answering here; the caller serves the normal Lookout on this same socket. The redirect below waits in the
        # socket's queue until it does.
        threading.Thread(target=self.server.shutdown, daemon=True).start()
        return self._send(303, b"", "text/plain", [("Location", "/setup"), ("Set-Cookie", cookie)])


def setup_device_name(agent: str | None) -> str:
    """The name the first-run page's browser gets in the device list: "Midstory setup page - Mac". The Mac app pairs its own two
    devices after this and cannot tell which browser pairing is its web view's, so the page says what it is instead of
    looking like a second computer."""
    label = pairing.label_from_agent(agent)
    return pairing.clean_name("Midstory setup page" + ("" if label == "Unknown device" else f" - {label}"))


def _checked_home(text: str) -> Path:
    """Where the home goes: not empty, not `/`, not the person's own home folder, and not an existing file."""
    if not text or "\x00" in text:
        raise Refused("Say where the Midstory home should go.")
    try:
        home = Path(text).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise Refused("That is not a place the Midstory home can go.") from None
    if home == Path(home.anchor) or home == Path.home().resolve():
        raise Refused("The Midstory home needs its own folder; pick a new one such as midstory-home.")
    if home.exists() and not home.is_dir():
        raise Refused("There is a file where the Midstory home should go; pick another place.")
    return home


def _form_page(server: SetupServer, problem: str | None, values: dict) -> bytes:
    found = server.found_folders()
    how = values.get("how") or ("found" if found else "new")
    options = '<option value="">(choose)</option>' + "".join(
        f'<option value="{esc(p)}"{" selected" if values.get("found") == str(p) else ""}>{esc(p)}</option>' for p in found
    )

    def checked(name: str) -> str:
        return " checked" if how == name else ""

    zone = values.get("zone") or setup_actions.system_zone()
    home = values.get("home") or str(server.default_home)
    body = (
        (f'<div class="notice error" role="alert">{esc(problem)}</div>' if problem else "")
        + "<p>Where are your notes? Midstory reads them and, only when you say yes, files changes into them. Every change can be undone.</p>"
        + f'<form method="post" action="/setup/run"><input type="hidden" name="token" value="{esc(server.token)}">'
        + '<section class="card">'
        + f'<label class="check"><input type="radio" name="how" value="found"{checked("found")}> A notes folder found on this computer</label>'
        + (f'<select name="found" aria-label="Notes folders found">{options}</select>' if found else '<p class="muted">No notes folder was found.</p>')
        + f'<label class="check"><input type="radio" name="how" value="typed"{checked("typed")}> A folder I type</label>'
        + f'<input type="text" name="typed" value="{esc(values.get("typed", ""))}" autocomplete="off" aria-label="Notes folder path">'
        + f'<label class="check"><input type="radio" name="how" value="new"{checked("new")}> Make a new notes folder for me</label>'
        + "</section>"
        + '<section class="card"><label for="zone">Your time zone</label>'
        + f'<input id="zone" type="text" name="zone" value="{esc(zone)}" autocomplete="off">'
        + '<label for="home">Where Midstory keeps its own files</label>'
        + f'<input id="home" type="text" name="home" value="{esc(home)}" autocomplete="off"></section>'
        + '<button type="submit" class="recommended">Set up Midstory</button></form>'
    )
    return _page("Set up Midstory", body)


def make_setup_server(default_home: Path, port: int = 0, **kw) -> SetupServer:
    try:
        return SetupServer(default_home=default_home, port=port, **kw)
    except OSError:
        raise MidstoryError("Setup could not listen on this computer; another program may be using that port.") from None

