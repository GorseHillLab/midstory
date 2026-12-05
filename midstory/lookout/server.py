"""The Lookout's web server: standard library only, never on the open internet.

It binds 127.0.0.1 by default; any other address must be a Tailscale address. Every request has its Host header checked
(DNS rebinding); every POST has its Origin and a per-server form token checked. Answers go through `asks.answer`.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import re
import secrets
import signal
import socket
import socketserver
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from midstory import asks as asks_mod
from midstory import config as config_mod
from midstory import devlog
from midstory import scheduler as scheduler_mod
from midstory import status as status_mod
from midstory.errors import MidstoryError
from midstory.lookout import api, live, pages_notes, pages_setup, pairing, render, theme
from midstory.lookout import pages_voice
from midstory.ids import is_id, is_run_id

log = logging.getLogger("midstory.lookout")

MAX_BODY = 64 * 1024
GUIDE = "docs/lookout-on-your-phone.md"
# Tailscale's published address ranges (allowed for this file in .leakscan-allow).
_TAILSCALE = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),
)
_LOOPBACK_NAMES = ("127.0.0.1", "localhost")
_FORWARD_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded")
READ_ONLY_SENTENCE = "Changes to setup are only made from this computer. Change this on your computer."
_UNKNOWN = "Midstory could not do that because of an unexpected problem; check the Midstory log and try again."

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)


class LookoutError(MidstoryError):
    """The Lookout could not start. The message is one plain sentence."""


@dataclass(frozen=True)
class LookoutContext:
    """What the Lookout needs from the rest of Midstory, passed in as callables."""

    handlers: Callable[[], dict]  # the ask action table for `asks.answer`
    jobs: Callable[[], dict]  # full job id -> state, for `status.summary`
    writer: Callable[[], object]  # a `Writer`
    now: Callable[[], datetime]  # the current time, with a UTC offset
    open_home: Callable[[], object] | None = None  # a fresh `Home` (config and modules); default: open the home folder


def check_bind_address(host: str) -> None:
    """Refuse any address that is not this computer or a Tailscale address."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_loopback or any(ip in net for net in _TAILSCALE if ip.version == net.version)):
        return
    raise LookoutError(
        "The Lookout only listens on this computer or on your Tailscale network, never on the open internet; "
        f"use 127.0.0.1 or your Tailscale address (see {GUIDE})."
    )


class LoopbackHTTPServer(ThreadingHTTPServer):
    """A ThreadingHTTPServer that binds without looking up the host's full name.

    http.server's own server_bind calls socket.getfqdn(host), a reverse DNS lookup that only CGI uses. On some Macs it
    does not return for half a minute or more (GitHub's Mac runners with Python 3.13), and nothing here should wait on it."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = port


class _Server(LoopbackHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self, addr, handler, *, home: Path, ctx: LookoutContext, allowed_hosts: tuple[str, ...], ipv6: bool, sock: socket.socket | None = None
    ) -> None:
        if ipv6:
            self.address_family = socket.AF_INET6
        if sock is None:
            super().__init__(addr, handler)
        else:  # first run: take over the socket the setup server was listening on, so the browser's next request is not lost
            super().__init__(addr, handler, bind_and_activate=False)
            self.socket.close()
            self.socket = sock
            self.server_address = sock.getsockname()[:2]
        self.home = Path(home)
        self.ctx = ctx
        self.token = secrets.token_urlsafe(32)
        self.extra_hosts = frozenset(h.strip().lower() for h in allowed_hosts if h and h.strip())
        port = self.server_address[1]
        self.hosts = frozenset({f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}) | self.extra_hosts
        self._flash: dict[str, tuple[str, str]] = {}
        self._flash_lock = threading.Lock()
        self.action_lock = threading.Lock()
        self._inflight = 0
        self._idle = threading.Condition()
        self._stopping = threading.Event()
        self._last_stamp_check = time.monotonic()
        self._started_stamp = scheduler_mod.read_stamp(self.home)  # read once; a different one later means an update

    # ---- leaving cleanly: after an update (the version stamp changed) or on SIGTERM, finish the requests in hand, then stop

    def request_stop(self) -> None:
        """Stop serving once the requests in flight are done. Safe from a signal handler and from a request thread."""
        if not self._stopping.is_set():
            self._stopping.set()
            threading.Thread(target=self.shutdown, daemon=True).start()

    watch_stamp = False  # set by `midstory lookout --service`; a hand-run or first-run server never leaves because a stamp appeared

    def _check_stamp(self) -> None:
        if self.watch_stamp and not self._stopping.is_set() and scheduler_mod.runtime_is_stale(self.home, self._started_stamp):
            log.info("Midstory was updated; the Lookout finishes what it is doing and exits so the new version starts.")
            self.request_stop()

    def service_actions(self) -> None:  # called on every poll of serve_forever (twice a second when idle)
        if time.monotonic() - self._last_stamp_check >= 2.0:
            self._last_stamp_check = time.monotonic()
            self._check_stamp()

    def request_started(self) -> None:
        with self._idle:
            self._inflight += 1
        self._check_stamp()

    def request_finished(self) -> None:
        with self._idle:
            self._inflight -= 1
            self._idle.notify_all()

    def wait_idle(self, seconds: float) -> bool:
        """Wait until no request is in flight (or `seconds` pass); True when idle."""
        with self._idle:
            return self._idle.wait_for(lambda: self._inflight <= 0, timeout=seconds)

    def put_flash(self, kind: str, text: str) -> str:
        key = secrets.token_urlsafe(12)
        with self._flash_lock:
            if len(self._flash) > 50:
                self._flash.pop(next(iter(self._flash)))
            self._flash[key] = (kind, text)
        return key

    def take_flash(self, key: str) -> tuple[str, str] | None:
        with self._flash_lock:
            return self._flash.pop(key, None)


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    server_version = "Midstory"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30  # seconds of silence before a client that stopped sending is dropped (it would hold a thread forever)

    # ---------------------------------------------------------------- output

    def log_message(self, format, *args):  # noqa: A002 - never log request lines (paths can hold ids)
        return

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if not extra or "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":  # not set yet when Python answers a request line it could not read
            self.wfile.write(body)
        self.close_connection = True

    def _page(self, code: int, text: str) -> None:
        self._send(code, text.encode("utf-8"), "text/html; charset=utf-8")

    def _fail(self, code: int, sentence: str, extra: dict | None = None) -> None:
        # Python calls send_error before `command` and `path` exist when it cannot read the request line.
        # Anyone who can reach the port can choose the path, and `ui.log` is read by the build session: before a device is paired
        # only the status code is logged (the handler's own rule: never log request lines).
        if getattr(self, "_paired_device", False):
            method, path = getattr(self, "command", None) or "", getattr(self, "path", None) or ""
            devlog.ui("error-page", f"{code} {method} {urlsplit(path).path}: {sentence}")
        else:
            devlog.ui("error-page", f"{code} (path not logged)")
        self._send(code, render.error_page(code, sentence).encode("utf-8"), "text/html; charset=utf-8", extra)

    def send_error(self, code, message=None, explain=None):  # plain page, no traceback, same headers
        self._fail(code, "That request is not something the Lookout can do.")

    def _redirect(self, where: str, extra: dict | None = None) -> None:
        self._send(303, b"", "text/plain; charset=utf-8", {"Location": where, **(extra or {})})

    def _unpaired(self, sentence: str = "Nothing is shown to a device that hasn't been paired.") -> None:
        self._send(401, render.unpaired_page(sentence).encode("utf-8"), "text/html; charset=utf-8")

    # ---------------------------------------------------------------- checks

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        return bool(host) and host in self.server.hosts

    def _origin_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        source = self.headers.get("Origin")
        if source is None:
            source = self.headers.get("Referer")
        if not source:
            return False
        try:
            parts = urlsplit(source)
            netloc = parts.netloc.lower()
        except ValueError:
            return False
        # The scheme may be https when a Tailscale proxy fronts the Lookout; the host must match the checked Host header.
        return parts.scheme in ("http", "https") and bool(netloc) and netloc == host

    def _token_ok(self, form: dict) -> bool:
        given = (form.get("token") or [""])[0]
        return hmac.compare_digest(given.encode("utf-8", "replace"), self.server.token.encode())

    def _device(self) -> dict | None:
        """The paired browser device this request's cookie belongs to, or None. A web view an app opens is the app's page child,
        and its record carries `parent`."""
        token = ""
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == pairing.COOKIE:
                token = value.strip()
                break
        try:
            return pairing.authenticate(self.server.home, token, "browser", self.server.ctx.now())  # a browser device's cookie only
        except OSError:
            return None

    def _via_for(self, device: dict) -> str:
        """Where an answer made on a page came from: `app-<platform>` when the page is an app's web view (the page child of a paired
        phone), so the record says the phone, not the plain `lookout` of a browser. Taken from the device record, never the request."""
        parent = device.get("parent")
        if not parent:
            return "lookout"
        try:
            owner = next((d for d in pairing.list_devices(self.server.home) if d["id"] == parent), None)
        except OSError:
            owner = None
        return f"app-{owner['platform']}" if owner else "lookout"

    def _pair_page(self, code: str) -> None:
        """GET of a pairing link: show the "Pair this device" button if the code is open. Spends nothing."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", code):
            return self._unpaired("That pairing link isn't valid.")
        try:
            is_open = pairing.code_is_open(self.server.home, code, self.server.ctx.now())
        except OSError:
            is_open = False
        if not is_open:
            return self._unpaired("That pairing link was already used or has expired.")
        self._send(200, render.pair_page(code).encode("utf-8"), "text/html; charset=utf-8")

    def _pair(self, code: str) -> None:
        """POST from the pairing page's button: spend the code, give this device its cookie."""
        length_text = self.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,7}", length_text):
            return self._fail(400, "That request says how long it is in a way that cannot be read.")
        if int(length_text) > MAX_BODY:
            return self._fail(413, "That request is too large.")
        self.rfile.read(int(length_text))
        from_page = self._origin_ok()
        # The app's own web view posts a page code itself. WebKit sends that navigation with `Origin: null` and
        # `Sec-Fetch-Site: none` (a request the app started, not a page); an engine without those headers sends no Origin. A
        # request from another site carries that site's Origin, or `null` (a sandboxed frame) with `Sec-Fetch-Site: cross-site`,
        # so this is not open to one; and it can only redeem a page code (below), which is an app token's secret.
        origin = self.headers.get("Origin")
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        started_by_app = origin is None or (origin == "null" and fetch_site == "none")
        from_app = started_by_app and self.headers.get("Referer") is None
        if not (from_page or from_app):
            return self._fail(403, "That request did not come from the pairing page, so nothing was changed.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", code):
            return self._unpaired("That pairing link isn't valid.")
        session = False
        try:
            agent = self.headers.get("User-Agent")
            token = None
            if from_page:  # an ordinary code: the button and the origin check, as before
                token = pairing.use_code(
                    self.server.home, code, pairing.label_from_agent(agent), self.server.ctx.now(),
                    platform=pairing.platform_from_agent(agent),
                )
            if token is None:
                token = pairing.use_page_code(
                    self.server.home, code, self.server.ctx.now(), platform=pairing.platform_from_agent(agent)
                )
                session = token is not None
        except pairing.PairingError as exc:
            return self._unpaired(str(exc))
        except OSError:
            log.exception("Pairing failed unexpectedly")
            return self._unpaired("Pairing could not be saved; check the Midstory log.")
        if token is None:
            return self._unpaired("That pairing link was already used or has expired.")
        # A page child's cookie is a session cookie (no Max-Age, no Expires): it ends with the web view's own memory.
        age = "" if session else f"; Max-Age={pairing.COOKIE_MAX_AGE}"
        cookie = f"{pairing.COOKIE}={token}{age}; Path=/; HttpOnly; SameSite=Strict"
        if self._came_over_https():
            cookie += "; Secure"  # never on plain http://127.0.0.1, where browsers would drop it
        self._redirect("/", {"Set-Cookie": cookie})

    def _came_over_https(self) -> bool:
        """True when the Tailscale proxy says the browser used https (its forwarded-proto header, or the page's own Origin)."""
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https" or urlsplit(self.headers.get("Origin") or "").scheme == "https"

    def _client_ip(self) -> str:
        """The address the connection came from, as the socket saw it (never a header). Tests replace this method."""
        return str(self.client_address[0])

    def _is_local(self) -> bool:
        """True only for a request that comes from this computer: the client address is loopback AND the Host header is one of
        the three loopback names with the Lookout's own port. A Tailscale name (even through a proxy on this computer, which
        arrives from loopback) or a forwarded request is not local."""
        raw = self._client_ip().split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw)
            if ip.version == 6 and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
        except ValueError:
            return False
        if not ip.is_loopback:
            return False
        if any(self.headers.get(h) for h in _FORWARD_HEADERS):
            return False
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip().lower()
        return host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _env(self) -> pages_setup.Env:
        ctx = self.server.ctx
        home = self.server.home

        def open_home():
            if ctx.open_home is not None:
                return ctx.open_home()
            from midstory.cli import common

            return common.open_home(home)

        return pages_setup.Env(home=home, now=ctx.now(), open_home=open_home, token=self.server.token, local=self._is_local(), port=self.server.server_address[1])

    # ---------------------------------------------------------------- routing

    def _handle(self) -> None:
        self.server.request_started()  # also where a changed version stamp is noticed; this request is still answered
        devlog.bind(self.server.home)  # dev mode: this thread's page work logs to the home's ui.log
        self._action = ""
        self._paired_device = False
        self._via = "lookout"
        try:
            self._dispatch()
        finally:
            devlog.bind(None)
            self.server.request_finished()

    def _dispatch(self) -> None:
        render.set_live(None)  # nothing live until this device is known to be paired (a thread may be reused)
        render.set_screen(None)
        try:
            path = urlsplit(self.path).path
            is_api = path == "/api" or path.startswith("/api/")
            if not self._host_ok():
                if is_api:
                    return api.refuse(self, 421, "This address is not one the Lookout answers to.")
                return self._fail(421, "This address is not one the Lookout answers to.")
            if self.command == "GET" and path in render.PRE_PAIRING_STATIC:  # GET only, as on the paired path
                # The look (colours and fonts) is the same fixed files for everyone and holds no data: an unpaired device may load
                # it, as the first-run setup server allows. An exact-path list; the script, manifest and icons stay behind pairing.
                body, ctype = render.static_asset(path)
                return self._send(200, body, ctype, {"Cache-Control": "private, max-age=3600"} if path.endswith(".woff2") else None)
            if is_api:  # before any cookie check: the API reads bearer tokens only
                return api.handle(self)
            if self.command == "GET" and path.startswith("/pair/"):
                return self._pair_page(path[len("/pair/"):])
            if self.command == "POST" and path.startswith("/pair/"):
                return self._pair(path[len("/pair/"):])
            device = self._device()
            if device is None:
                return self._unpaired()
            self._paired_device = True  # from here on the path came from a paired device
            self._via = self._via_for(device)
            render.set_live(lambda: live.build(self.server.home, self.server.ctx))
            try:
                chosen = theme.load(self.server.home)
            except Exception:  # noqa: BLE001 - a page is never lost over its colours
                chosen = theme.DEFAULT
            render.set_screen(render.Screen(app=bool(device.get("parent")), theme=chosen))
            if self.command == "GET":
                return self._get()
            if self.command == "POST":
                return self._post()
            return self._fail(405, "The Lookout only answers GET and POST.", {"Allow": "GET, POST"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            log.exception("The Lookout hit an unexpected problem")
            try:
                self._fail(500, "Something went wrong inside the Lookout; check the Midstory log.")
            except Exception:
                pass

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _handle

    def _get(self) -> None:
        parts = urlsplit(self.path)
        path = parts.path
        try:
            query = parse_qs(parts.query, max_num_fields=5)
        except ValueError:
            return self._fail(400, "That address has too many parts.")
        flash = self.server.take_flash((query.get("m") or [""])[0]) if "m" in query else None
        if path == "/":
            open_asks = list(asks_mod.list_open(self.server.home, self.server.ctx.now()))
            plans = {a.id: _apply_plan(self.server.home, a) for a in open_asks}
            try:
                n = int((query.get("n") or ["1"])[0])
            except ValueError:
                n = 1
            if "ask" in query:  # a link to one work order; anything but an id still waiting shows the first
                wanted = (query.get("ask") or [""])[0]
                n = next((i for i, a in enumerate(open_asks, 1) if a.id == wanted), 1) if is_id(wanted) else 1
            return self._page(200, render.asks_page(open_asks, self.server.token, flash, plans, n, self._module_names()))
        if path == "/more":
            return self._page(200, render.more_page())
        if path == "/voice":
            return self._page(200, pages_voice.page(self.server.home, self.server.ctx.now(), self.server.token, flash))
        if path == "/today":
            return self._today(flash)
        if path == "/note":
            return self._note_page((query.get("item") or [""])[0], flash)
        if path == "/status":
            return self._status()
        if path == "/changes":
            return self._changes(flash)
        if path in pages_setup.PAGES:
            return self._page(200, pages_setup.PAGES[path](self._env(), flash))
        asset = render.static_asset(path)
        if asset is not None:
            return self._send(200, asset[0], asset[1], {"Cache-Control": "private, max-age=3600"} if path.endswith(".woff2") else None)
        if path == "/manifest.webmanifest":
            manifest = {
                "id": "/",
                "name": "Midstory",
                "short_name": "Midstory",
                "description": "Your Midstory Lookout: what is waiting for your answer.",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "background_color": render.THEME_LIGHT,
                "theme_color": render.THEME_LIGHT,
                "icons": [
                    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                    # The artwork keeps its mark inside the middle 40-60%, so the same tiles are safe to mask.
                    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
                    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
                ],
            }
            return self._send(200, json.dumps(manifest).encode(), "application/manifest+json")
        if path in ("/icon-180.png", "/icon-192.png", "/icon-512.png"):
            return self._send(200, render.png_icon(int(path[6:9])), "image/png")
        return self._fail(404, "There is nothing at that address.")

    def _post(self) -> None:
        length_text = self.headers.get("Content-Length")
        if length_text is None:
            return self._fail(411, "The request must say how long it is.")
        if not re.fullmatch(r"[0-9]{1,7}", length_text):
            return self._fail(400, "That request says how long it is in a way that cannot be read.")
        length = int(length_text)
        if length > MAX_BODY:
            return self._fail(413, "That request is too large.")
        raw = self.rfile.read(length)
        if not self._origin_ok():
            return self._fail(403, "That request did not come from this page, so nothing was changed.")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/x-www-form-urlencoded":
            return self._fail(415, "The Lookout only takes forms.")
        try:
            form = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=20, strict_parsing=False)
        except (UnicodeDecodeError, ValueError):
            return self._fail(400, "That form could not be read.")
        if not self._token_ok(form):
            return self._fail(403, "That page is out of date, so nothing was changed. Go back, reload and try again.")
        whole = urlsplit(self.path).path
        self._action = whole
        devlog.ui("action", f"POST {whole} start")
        if whole in pages_setup.ACTIONS:  # every setup action is local-only; asks and undo below are the only exceptions
            return self._setup_action(whole, form)
        if whole == "/theme":  # a display preference too (CONTRACTS.md section 5): no note, no setup, so a paired phone may do it
            return self._theme_action(form)
        if whole == "/note":  # a note on one item is the person's own, undoable change: allowed from a paired phone
            return self._note_action(form)
        if whole == "/check":  # ticking one checklist line is the person's own, undoable change: allowed from a paired phone
            return self._check_action(form)
        path = whole.split("/")
        if len(path) == 4 and path[1] == "asks" and path[3] in ("answer", "dismiss"):
            return self._ask_action(path[2], path[3], form)
        if len(path) == 4 and path[1] == "changes" and path[3] == "undo":
            return self._undo(path[2])
        if len(path) == 4 and path[1] == "voice" and is_id(path[2]):  # a voice note's own buttons: the person's yes, undoable
            ctx = self.server.ctx
            kind, text = pages_voice.post(
                self.server.home, ctx.writer(), ctx.handlers(), ctx.now(), path[2], path[3], form, via=self._via
            )
            return self._done("/voice", kind, text)
        return self._fail(404, "There is nothing at that address.")

    # ---------------------------------------------------------------- actions

    def _done(self, where: str, kind: str, text: str) -> None:
        # A note's or a voice note's message can quote the person's own words, so its text is not logged.
        shown = "(text not logged)" if self._action == "/note" or self._action.startswith("/voice/") else text
        devlog.ui("result", f"{self._action or '-'} {kind} -> {where}: {shown}")
        if kind == "error":
            devlog.ui("banner", f"error {shown}")
        self._redirect(f"{where}?m={self.server.put_flash(kind, text)}")

    @staticmethod
    def _sentence(exc: BaseException) -> str:
        return str(exc) if isinstance(exc, MidstoryError) else _UNKNOWN

    def _ask_action(self, ask_id: str, action: str, form: dict) -> None:
        home, ctx = self.server.home, self.server.ctx
        if not is_id(ask_id):
            return self._fail(404, "There is nothing at that address.")
        try:
            if action == "dismiss":
                asks_mod.dismiss(home, ask_id, ctx.now())
                return self._done("/", "ok", "Dismissed.")
            option = (form.get("option") or [""])[0] or None
            ask = asks_mod.get(home, ask_id)
            action = getattr(ask, "action", None)
            if option is not None and action is not None and action.do == "apply_proposal":
                runs_it = option == action.on or option in action.params.get("also_on", [])
                plan = _apply_plan(home, ask)
                if runs_it and (plan is None or plan[0] != "ok"):
                    return self._done(
                        "/", "error", "The planned changes for this question could not be shown, so it cannot be approved here."
                    )
            text = (form.get("text") or [""])[0]
            nonce = (form.get("nonce") or [""])[0]
            asks_mod.answer(
                home, ask_id, option=option, text=text if text.strip() else None, nonce=nonce, via=self._via,
                handlers=ctx.handlers(), now=ctx.now(),
            )
            return self._done("/", "ok", "Done. Your answer was recorded.")
        except Exception as exc:
            if not isinstance(exc, MidstoryError):
                log.exception("Answering an ask failed unexpectedly")
            return self._done("/", "error", self._sentence(exc))

    def _theme_action(self, form: dict) -> None:
        """Set the one theme for the whole Lookout. The name must be one of `theme.THEMES`; the way back is always /setup."""
        name = (form.get("theme") or [""])[0]
        if name not in theme.THEMES:
            return self._fail(400, "That is not a theme the Lookout has, so nothing was changed.")
        try:
            theme.save(self.server.home, name)
        except OSError:
            log.exception("Saving the theme failed")
            return self._redirect(f"/setup?m={self.server.put_flash('error', 'The theme could not be saved; check the Midstory log.')}")
        self._redirect(f"/setup?m={self.server.put_flash('ok', f'Theme: {theme.LABELS[name]}.')}")

    def _setup_action(self, route: str, form: dict) -> None:
        """Run one setup action: only from this computer, always through the same function the command line uses."""
        if not self._is_local():
            return self._fail(403, READ_ONLY_SENTENCE)
        env = self._env()
        secrets_list = pages_setup.secrets_in_play(self.server.home)
        for name in ("link", "topic"):  # whatever was typed into a secret field is scrubbed from any message too
            secrets_list += [v.strip() for v in form.get(name, []) if v.strip()]
        where = "/" + route.split("/")[1]
        try:
            with self.server.action_lock:  # one setup action at a time (the demo and the timers must not overlap)
                where, kind, text = pages_setup.ACTIONS[route](env, form)
        except Exception as exc:
            if not isinstance(exc, MidstoryError):
                log.exception("A setup action failed unexpectedly")
            kind, text = "error", self._sentence(exc)
        secrets_list += pages_setup.secrets_in_play(self.server.home)
        return self._done(where, kind, pages_setup.scrub(text, secrets_list))

    def _undo(self, run_id: str) -> None:
        if not is_run_id(run_id):
            return self._done("/changes", "error", "That is not a valid run id.")
        try:
            self.server.ctx.writer().undo(run_id)
            return self._done("/changes", "ok", "Undone.")
        except Exception as exc:
            if not isinstance(exc, MidstoryError):
                log.exception("Undo failed unexpectedly")
            return self._done("/changes", "error", self._sentence(exc))

    # ---------------------------------------------------------------- pages

    def _note_page(self, ident: str, flash) -> None:
        ctx = self.server.ctx
        try:
            item = pages_notes.find(ctx.writer(), self.server.home, ctx.now(), ident)
        except MidstoryError as exc:
            return self._fail(404, str(exc))
        self._page(200, pages_notes.note_page(item, self.server.token, flash))

    def _note_action(self, form: dict) -> None:
        ctx = self.server.ctx
        try:
            ident, kind, text = pages_notes.post(ctx.writer(), self.server.home, ctx.now(), form, via=self._via)
        except Exception:
            log.exception("Adding a note failed unexpectedly")
            return self._done("/today", "error", _UNKNOWN)
        if kind == "ok":
            return self._done("/today", kind, text)
        self._redirect(f"{pages_notes.href(ident)}&m={self.server.put_flash(kind, text)}")

    def _check_action(self, form: dict) -> None:
        ctx = self.server.ctx
        try:
            ident, kind, text = pages_notes.check(ctx.writer(), self.server.home, ctx.now(), form, via=self._via)
        except Exception:
            log.exception("Ticking a line failed unexpectedly")
            return self._done("/today", "error", _UNKNOWN)
        if kind == "ok":  # no flash: the box itself shows it; back at the same line
            devlog.ui("result", "/check ok -> /today: (text not logged)")
            return self._redirect("/today#" + render.line_anchor(ident))
        self._done("/today", kind, text)

    def _today(self, flash=None) -> None:
        home, ctx = self.server.home, self.server.ctx
        problems: list[str] = []
        now = ctx.now()
        try:
            cfg = config_mod.load(home)
            try:
                now = now.astimezone(ZoneInfo(cfg.zone))
            except Exception:
                pass
        except MidstoryError as exc:
            cfg = None
            problems.append(str(exc))
        day = now.date().isoformat()
        calendar = self._read_calendar(home, day)
        daily = commitments = None
        commitment_links: dict[str, str] = {}
        daily_links: dict[str, str] = {}
        if cfg is not None:
            try:
                writer = ctx.writer()
                daily, daily_links = pages_notes.link_map(writer, f"Daily/{day}.md")
                commitments, commitment_links = pages_notes.link_map(writer, pages_notes.COMMITMENTS)
                commitments = pages_notes.strip_front_matter(commitments) if commitments else None
                daily = pages_notes.strip_front_matter(daily) if daily else None
            except MidstoryError as exc:
                problems.append(str(exc))
            except Exception:
                problems.append("The daily note could not be read.")
        for p in problems:
            devlog.ui("banner", f"error /today: {p}")
        self._page(200, render.today_page(day, calendar, daily, problems, commitments, commitment_links, daily_links, flash, self.server.token))

    @staticmethod
    def _read_calendar(home: Path, day: str) -> str | None:
        path = home / "feeds" / "calendar" / f"{day}.md"
        try:
            if path.is_symlink() or not path.is_file():
                return None
            with open(path, "rb") as handle:
                return handle.read(200_000).decode("utf-8", "replace")
        except OSError:
            return None

    def _status(self) -> None:
        ctx = self.server.ctx
        summary = status_mod.summary(self.server.home, ctx.jobs(), ctx.now())
        self._page(200, render.status_page(status_mod.render_text(summary), summary.jobs))

    def _module_names(self) -> dict[str, str]:
        """Module id -> the module's name, for "from Meeting notes"; empty when the home cannot be opened (the id shows then)."""
        try:
            return {mid: m.name for mid, m in self._env().open_home().modules.items()}
        except Exception:  # noqa: BLE001 - a page is never lost over a name
            return {}

    def _shadow_job_count(self) -> int:
        try:
            return sum(1 for state in self.server.ctx.jobs().values() if state == "shadow")
        except Exception:  # noqa: BLE001
            return 0

    def _changes(self, flash) -> None:
        home, ctx = self.server.home, self.server.ctx
        try:
            changes = ctx.writer().history(20)
        except MidstoryError as exc:
            changes = []
            flash = flash or ("error", str(exc))
        self._page(200, render.changes_page(changes, _shadow_runs(home), self.server.token, flash, self._shadow_job_count(), self._module_names()))


def _apply_plan(home: Path, ask) -> tuple[str, list[tuple[str, str]]] | None:
    """For an apply ask: ("ok", [(path, diff)]) when the run's plan.json matches the ask's plan hash, ("cut", diffs) when a diff is too long to show whole, else ("bad", []). None for other asks."""
    action = getattr(ask, "action", None)
    if action is None or action.do != "apply_proposal":
        return None
    run_id, sha = action.params.get("run_id"), action.params.get("plan_sha256")
    if not is_run_id(run_id):
        return ("bad", [])
    try:
        plan = json.loads((home / "runs" / run_id / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ("bad", [])
    if not isinstance(plan, dict) or plan.get("plan_sha256") != sha or not isinstance(plan.get("ops"), list):
        return ("bad", [])
    diffs = []
    for op in plan["ops"]:
        if not isinstance(op, dict) or not isinstance(op.get("diff"), str):
            return ("bad", [])
        name = op.get("path")
        diffs.append((name if isinstance(name, str) else "", op["diff"]))
    if any(render.diff_is_cut(d) for _, d in diffs):
        return ("cut", diffs)
    return ("ok", diffs)


def _shadow_runs(home: Path, limit: int = 20) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """The newest shadow runs: (run id, job, [(path, diff)]), from `runs/*/record.json` and `runs/<id>/plan.json`."""
    try:
        dirs = sorted((p for p in (home / "runs").iterdir() if p.is_dir() and is_run_id(p.name)), reverse=True)
    except OSError:
        return []
    out = []
    for d in dirs:
        if len(out) >= limit:
            break
        try:
            rec = json.loads((d / "record.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("schema") != "midstory.run/1" or "shadow" not in (rec.get("state"), rec.get("mode")):
            continue
        job = rec.get("job")
        diffs: list[tuple[str, str]] = []
        try:
            plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
            for op in plan.get("ops", []) if isinstance(plan, dict) else []:
                if isinstance(op, dict) and isinstance(op.get("diff"), str):
                    name = op.get("path_on_disk") or op.get("path")
                    diffs.append((name if isinstance(name, str) else "", op["diff"][:50_000]))
        except (OSError, ValueError):
            pass
        out.append((d.name, job if isinstance(job, str) else "unknown job", diffs))
    return out


def make_server(
    home: Path, ctx: LookoutContext, host: str = "127.0.0.1", port: int = 8765, allowed_hosts: tuple[str, ...] = (),
    sock: socket.socket | None = None,
) -> ThreadingHTTPServer:
    """Build the Lookout server (not yet serving). Refuses to bind anything but this computer or a Tailscale address."""
    check_bind_address(host)
    ipv6 = ipaddress.ip_address(host).version == 6
    try:
        return _Server((host, port), _Handler, home=Path(home), ctx=ctx, allowed_hosts=tuple(allowed_hosts), ipv6=ipv6, sock=sock)
    except OSError:
        raise LookoutError(f"The Lookout could not listen on {host} port {port}; another program may be using that port.") from None


def serve(
    home: Path, ctx: LookoutContext, host: str = "127.0.0.1", port: int = 8765, allowed_hosts: tuple[str, ...] = ()
) -> None:
    """Run the Lookout until interrupted."""
    run_until_stopped(make_server(home, ctx, host, port, allowed_hosts))


def run_until_stopped(server: ThreadingHTTPServer, drain_seconds: float = 10.0) -> None:
    """Serve until Ctrl-C, SIGTERM (the service manager stopping or restarting it) or a changed version stamp. The last two
    finish the requests in flight first, then return, so the process exits 0 and launchd or systemd starts the next one."""
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, lambda _signum, _frame: getattr(server, "request_stop", server.shutdown)())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
        getattr(server, "wait_idle", lambda _s: True)(drain_seconds)
        server.server_close()
