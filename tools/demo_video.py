#!/usr/bin/env python3
"""demo_video: make the 3-minute demo video from this repo, on invented notes. Standard library only.

  uv run python tools/demo_video.py [--dark] [--frames-only] [--out DIR] [--chrome PATH] [--ffmpeg PATH]
  uv run python tools/demo_video.py --stills DIR [--dark] [--chrome PATH]

It builds the same demo home `midstory demo` builds (Pat Example and friends), starts a Lookout on 127.0.0.1 for it, pairs a
headless Chrome, and walks the storyboard below: a proposal, the change shown, your yes (the Yes button pressed in the page, so
the phone's own form post), the note updated, then undo (the Undo button pressed in the page). Each scene is a phone-sized
screenshot placed beside its caption on a 1920 by 1080 stage that is itself rendered by Chrome; ffmpeg joins the stills.

The video is silent, with captions, so a voice can be added later. Everything is written under build/demo-video/ (git ignores
build/). Chrome is always headless with a temporary profile: no window opens. Nothing is sent anywhere and no model is called.

Pixels cannot be leak-scanned, so before each screenshot the live page's HTML is checked for a path, this computer's names, the
user name or a tailnet name, and the run stops if one is there. Pages that show paths (the Setup pages) are not in the storyboard.

With --stills DIR it makes no video. It walks the same storyboard and writes the README's screenshots into DIR (the STILLS list
below: phone shots and desktop shots), with the same HTML check before each one. Never a Setup page.

Exit codes: 0 done, 1 a step failed or a page failed the leak check, 2 usage error.
"""
from __future__ import annotations

import argparse
import base64
import dataclasses
import getpass
import html as html_lib
import http.cookiejar
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

STAGE = (1920, 1080)
PHONE = (390, 844)  # CSS pixels; screenshots are taken at device scale 2
DESKTOP = (1280, 800)  # CSS pixels, for the README's desktop stills, at device scale 1
MAX_STILL_BYTES = 350_000  # a README image stays small; a larger one is shrunk (see shrink_png)
SCALE = 2
FPS = 30
FADE = 0.5  # seconds of cross-fade between scenes
WORDS_PER_SECOND = 3.0
MIN_SECONDS = 4.0
TOTAL_RANGE = (150.0, 180.0)  # the video's length in seconds, fades taken off
START = datetime(2026, 12, 2, 8, 30, tzinfo=timezone.utc)  # the demo's own day, so the pages do not depend on today's date
PHONE_AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"

# ------------------------------------------------------------------------------------------------------------------------------
# The storyboard. One place to edit: each scene is its id, what to do (steps), what to show (view), its caption and its time.
# A scene lasts max(MIN_SECONDS, caption words / WORDS_PER_SECOND) + hold seconds. {meeting} and {brief} in a URL are the ids of
# the asks the two demo jobs raised.
# ------------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """Run a demo job on the notes as they are now; it raises an ask and waits for the answer."""
    job: str
    key: str


@dataclass(frozen=True)
class Mark:
    """Remember the changes made so far ({change0} newest, {change1} next), so a later Press can pick one by its run id. The
    undo of a change is a change too, so "the first Undo button" would not stay the same one."""


@dataclass(frozen=True)
class Open:
    url: str


@dataclass(frozen=True)
class Press:
    """Press a button in the page the way a phone does: the form whose action matches `form` (the nth), and the button with this
    name and value (or the first button when `name` is empty)."""
    form: str
    name: str = ""
    value: str = ""
    nth: int = 0


@dataclass(frozen=True)
class View:
    scroll: str = ""        # a CSS selector to bring to the top of the phone screen; empty means the top of the page
    highlight: str = ""     # a CSS selector to ring in amber
    open_details: bool = False  # open the collapsed list of changes


@dataclass(frozen=True)
class Scene:
    id: str
    caption: str
    steps: tuple = ()
    view: View = field(default_factory=View)
    hold: float = 0.0
    card: tuple[str, str] | None = None  # (headline, line) for a full-stage card with no phone


DAILY_NOTE = "section.dlg:last-of-type"  # the Today page's last dialog is the daily note
YES = Press(r"/asks/[^/]+/answer$", "option", "yes")
YES_BUTTON = 'form[action$="/answer"] button[value="yes"]'
UNDO_NEWEST = Press(r"/changes/{change0}/undo$")
UNDO_NEXT = Press(r"/changes/{change1}/undo$")
UNDO_BUTTON = 'form[action$="/undo"] button'

STORYBOARD: tuple[Scene, ...] = (
    Scene("title", "An AI chief of staff for your Markdown notes: it proposes, you decide, one writer applies, and everything can "
          "be undone.", card=("MIDSTORY", "A demo on invented notes"), hold=4),
    Scene("today", "This is Midstory's Today page, on invented notes for a made-up team. The quiet line under the title names a "
          "problem only when there is one. Everything in this video is invented, and nothing is sent anywhere.",
          steps=(Open("/today"),), hold=2),
    Scene("waiting", "Midstory read yesterday's two meeting transcripts and proposes seven changes: two new meeting notes, a line "
          "in the daily note and four additions to people's pages. Nothing changes until you say yes.",
          steps=(Run("meeting-notes.daily", "meeting"), Open("/?ask={meeting}")), hold=2),
    Scene("diff", "Here is exactly what it would write, line by line. A job never writes to your notes itself; it can only "
          "propose, and you see the change first.",
          steps=(Open("/?ask={meeting}"),), view=View(scroll="details.plan", open_details=True), hold=2),
    Scene("yes", "You decide. On a phone this is one tap. The filled button applies the change; the other one leaves your notes exactly as they are.",
          view=View(scroll=YES_BUTTON, highlight=YES_BUTTON), hold=2),
    Scene("yes-pressed", "That tap is a real form post to Midstory's Lookout. One guarded writer applies what you approved, and "
          "saves what it needs to put things back.", steps=(YES,), hold=2),
    Scene("note", "And here is the daily note, updated: it now links the two new meeting notes that the job filed, and the people's "
          "pages were added to as well.", steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), hold=4),
    Scene("brief", "A second job, the morning brief, looks at the day ahead and proposes a short summary for the daily note. It "
          "waits for a yes in the same way.",
          steps=(Run("morning-brief.daily", "brief"), Open("/?ask={brief}")), view=View(scroll="details.plan", open_details=True),
          hold=2),
    Scene("brief-yes", "Same kind of card, same kind of button. Nothing is applied until it is pressed.",
          view=View(scroll=YES_BUTTON, highlight=YES_BUTTON), hold=2),
    Scene("brief-pressed", "Yes again. Two jobs, two changes, both made with your say-so.", steps=(YES,), hold=2),
    Scene("brief-note", "And the morning brief is now in the daily note: today's events, what is due and what is overdue, in a few "
          "lines.", steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), hold=4),
    Scene("changes", "The Changes page keeps every change Midstory has made, newest first, with a button to undo each one. Every "
          "write is reversible.", steps=(Mark(), Open("/changes")), hold=2),
    Scene("undo", "Changed your mind? Undo is one tap too. The writer puts the note back exactly as it was before.",
          view=View(scroll=UNDO_BUTTON, highlight=UNDO_BUTTON), hold=2),
    Scene("undo-pressed", "Both changes undone, newest first.",
          steps=(UNDO_NEWEST, UNDO_NEXT), hold=2),
    Scene("note-back", "The daily note is back as it was: the same words, byte for byte. Nothing is lost and nothing is left behind.",
          steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), hold=2),
    Scene("closing", "Your notes stay on your computer, and nothing in this demo was sent anywhere. You can run the same demo "
          "yourself, on your own machine, with one command.",
          card=("MIDSTORY", "Local-first. Open source. Try it: midstory demo"), hold=5),
)


@dataclass(frozen=True)
class Still:
    """One README screenshot. A phone still photographs the storyboard scene `scene` as the video does. A desktop still is taken
    right after that scene, with the window made desktop-sized, by opening `path` and applying `view`."""
    name: str            # the file name, without .png
    scene: str           # the storyboard scene it belongs to
    desktop: bool = False
    path: str = ""       # desktop only: the page to open ({meeting} and so on, as in a scene's URL)
    view: View = field(default_factory=View)


STILLS: tuple[Still, ...] = (
    Still("phone-decision", "waiting"),   # a decision card waiting for a yes
    Still("phone-change", "diff"),        # the change shown before you approve
    Still("phone-undo", "undo"),          # the Undo button
    Still("desktop-lookout", "waiting", desktop=True, path="/?ask={meeting}"),   # the list of changes stays closed
)


def stills_plan(stills=STILLS, storyboard=STORYBOARD) -> dict[str, list[Still]]:
    """Which stills to take after which scene. Raises ValueError for a still whose scene is missing or is a card (no page)."""
    by_id = {s.id: s for s in storyboard}
    plan: dict[str, list[Still]] = {}
    names = set()
    for still in stills:
        scene = by_id.get(still.scene)
        if scene is None or scene.card is not None:
            raise ValueError(f"still {still.name}: no page scene called {still.scene!r}")
        if still.name in names or not re.fullmatch(r"[a-z0-9-]+", still.name):
            raise ValueError(f"still {still.name!r}: a repeated or odd file name")
        if still.desktop and not still.path:
            raise ValueError(f"still {still.name}: a desktop still needs a page to open")
        names.add(still.name)
        plan.setdefault(still.scene, []).append(still)
    return plan


def scene_seconds(scene: Scene) -> float:
    return max(MIN_SECONDS, len(scene.caption.split()) / WORDS_PER_SECOND) + scene.hold


def video_seconds(scenes=STORYBOARD) -> float:
    """The length of the finished video: each scene's own time, plus the last scene's closing fade (each fade lies over the start
    of the next scene's still, so the scenes' times add up as they are)."""
    return sum(scene_seconds(s) for s in scenes) + FADE


# ------------------------------------------------------------------------------------------------------------------------------
# The leak check: pixels cannot be scanned, so the page is checked before it is photographed.
# ------------------------------------------------------------------------------------------------------------------------------

class LeakError(RuntimeError):
    pass


def forbidden_strings() -> list[tuple[str, bool]]:
    """(needle, whole_word). Paths and the tailnet suffix match anywhere; names match only as whole words."""
    out: list[tuple[str, bool]] = [(s, False) for s in ("/Users/", "/home/", "/var/folders", "/private/", "/tmp/", ".ts.net")]
    names = []
    try:
        host = socket.gethostname()
        names += [host, host.split(".")[0]]
    except OSError:
        pass
    try:
        names.append(getpass.getuser())
    except Exception:  # no user name to find; nothing to forbid
        pass
    seen = set()
    for n in names:
        n = (n or "").strip()
        if len(n) >= 3 and n.lower() not in seen:
            seen.add(n.lower())
            out.append((n, True))
    return out


def check_page(text: str, label: str = "page") -> None:
    """Raise LeakError, naming the kind of thing (never the thing's neighbourhood), if the page holds a forbidden string."""
    lowered = text.lower()
    for needle, whole in forbidden_strings():
        n = needle.lower()
        found = re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", lowered) if whole else (n in lowered)
        if found:
            kind = "a name from this computer" if whole else "a path or network name"
            raise LeakError(f"{label}: the page holds {kind} ({needle!r}); it is left out of the video")


# ------------------------------------------------------------------------------------------------------------------------------
# The demo home and its Lookout.
# ------------------------------------------------------------------------------------------------------------------------------

class Rig:
    """A demo home on the invented notes, with a Lookout serving it on 127.0.0.1. A context manager."""

    def __init__(self, work: Path | None = None) -> None:
        self._own = work is None
        self.tmp = Path(tempfile.mkdtemp(prefix="midstory-demo-video-")).resolve() if work is None else work
        self.clock = START
        self.asks: dict[str, str] = {}
        self.server = None
        self.env = None
        self._storage_init = None

    def __enter__(self) -> "Rig":
        from midstory import data
        from midstory.cli import background
        from midstory.cli.setup import DemoEnv
        from midstory.lookout.server import make_server

        # The Lookout's answer path makes its writer with the real clock, so the Changes page would say "Changed 22:19" under a
        # title bar that says 08:40. For the video only, every storage made while the rig is up stamps the demo's clock instead.
        # Only this process, and the original is put back on exit.
        from midstory.storage import files as storage_files
        self._storage_init = orig = storage_files.FileStorage.__init__
        rig = self

        def storage_init(fs, *args, clock=None, **kwargs):
            orig(fs, *args, clock=clock or (lambda: rig.clock), **kwargs)

        storage_files.FileStorage.__init__ = storage_init
        self.env = DemoEnv(self.tmp, data.demo_dir(), say=lambda *a, **k: None, now=self.clock)
        ctx = dataclasses.replace(background._lookout_context(self.env.home), now=lambda: self.clock)
        self.server = make_server(self.env.home_dir, ctx, port=0)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if getattr(self, "_storage_init", None) is not None:
            from midstory.storage import files as storage_files
            storage_files.FileStorage.__init__ = self._storage_init
            self._storage_init = None
        if self._own:
            shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def pair_url(self) -> str:
        from midstory.lookout import pairing
        return f"{self.base}/pair/{pairing.new_code(self.env.home_dir, self.clock)}"

    def advance(self, minutes: int = 5) -> None:
        self.clock += timedelta(minutes=minutes)
        self.env.now = self.clock

    def run_job(self, job: str, key: str) -> None:
        self.advance()
        rec = self.env.run(job)
        self.asks[key] = rec.ask_id

    def mark_changes(self) -> None:
        for n, change in enumerate(self.env.home.writer().history(20)):
            self.asks[f"change{n}"] = change.run_id

    def url(self, template: str) -> str:
        return template.format(**self.asks)

    def snapshot(self) -> dict:
        from midstory.cli.setup import _snapshot
        return _snapshot(self.env.notes)


# ------------------------------------------------------------------------------------------------------------------------------
# Drivers: what the storyboard talks to. ChromeDriver is the real thing; HttpDriver walks the same pages and the same form posts
# without a browser, so the storyboard can be tested anywhere.
# ------------------------------------------------------------------------------------------------------------------------------

class _Forms(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict] = []
        self._form: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._form = {"action": a.get("action", ""), "fields": [], "buttons": []}
            self.forms.append(self._form)
        elif self._form is not None and tag == "input" and a.get("name") and a.get("type", "text") in ("hidden", "text"):
            self._form["fields"].append((a["name"], a.get("value", "")))
        elif self._form is not None and tag == "button" and a.get("type", "submit") == "submit":
            self._form["buttons"].append((a.get("name", ""), a.get("value", "")))

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None


class Driver:
    def open(self, path: str) -> None: ...
    def html(self) -> str: ...
    def press(self, spec: Press) -> None: ...
    def prepare(self, view: View) -> None: ...
    def screenshot(self, dest: Path) -> None: ...
    def set_viewport(self, w: int, h: int, scale: float) -> None: ...


class HttpDriver(Driver):
    """The Lookout as a phone's browser would use it, minus the pixels: a cookie, an Origin header, forms read from the page."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.page = ""
        self.where = ""

    def _fetch(self, req: urllib.request.Request | str) -> None:
        with self.opener.open(req, timeout=15) as r:  # noqa: S310 - 127.0.0.1 only
            self.page = r.read().decode("utf-8", "replace")
            self.where = r.geturl()

    def pair(self, url: str) -> None:
        self._fetch(url)
        self.press_form(url.replace(self.base, ""), "")
        if not any(c.name for c in self.jar):
            raise RuntimeError("pairing did not give this device its cookie")

    def open(self, path: str) -> None:
        self._fetch(self.base + path)

    def html(self) -> str:
        return self.page

    def press_form(self, action: str, name: str, value: str = "", fields=()) -> None:
        data = urllib.parse.urlencode(list(fields) + ([(name, value)] if name else [])).encode()
        req = urllib.request.Request(self.base + action, data=data, headers={"Origin": self.base,
                                                                              "User-Agent": PHONE_AGENT})
        self._fetch(req)

    def press(self, spec: Press) -> None:
        parser = _Forms()
        parser.feed(self.page)
        forms = [f for f in parser.forms if re.search(spec.form, f["action"])]
        if len(forms) <= spec.nth:
            raise RuntimeError(f"no form like {spec.form!r} on the page")
        form = forms[spec.nth]
        buttons = [b for b in form["buttons"] if not spec.name or b == (spec.name, spec.value)]
        if not buttons:
            raise RuntimeError(f"no button {spec.name}={spec.value} in that form")
        self.press_form(form["action"], buttons[0][0], buttons[0][1], form["fields"])

    def prepare(self, view: View) -> None:
        pass

    def screenshot(self, dest: Path) -> None:
        pass


CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome",
)


def find_program(candidates, given: str | None = None) -> str | None:
    for c in ([given] if given else list(candidates)):
        found = c if os.path.isabs(c) and os.access(c, os.X_OK) else shutil.which(c)
        if found:
            return found
    return None


def find_chrome(given: str | None = None) -> str | None:
    return find_program(CHROME_CANDIDATES, given)


def find_ffmpeg(given: str | None = None) -> str | None:
    return find_program(("ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"), given)


class Cdp:
    """Just enough of the Chrome DevTools protocol over a bare websocket (no extra packages)."""

    def __init__(self, port: int, url: str = "about:blank") -> None:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{url}", method="PUT")
        target = json.load(urllib.request.urlopen(req, timeout=10))  # noqa: S310 - 127.0.0.1
        path = target["webSocketDebuggerUrl"].split(str(port), 1)[1]
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(1)
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise RuntimeError("Chrome would not open its debugging connection")
        self.n = 0

    def _read(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("Chrome closed the connection")
            out += chunk
        return out

    def _message(self) -> bytes:
        data = b""
        while True:
            b1, b2 = self._read(2)
            size = b2 & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            data += self._read(size)
            if b1 & 0x80:
                return data

    def call(self, method: str, **params) -> dict:
        self.n += 1
        payload = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        mask = os.urandom(4)
        head = bytes([0x81])
        if len(payload) < 126:
            head += bytes([0x80 | len(payload)])
        elif len(payload) < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", len(payload))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        while True:
            msg = json.loads(self._message())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"Chrome refused {method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    def js(self, expression: str):
        res = self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        if res.get("exceptionDetails"):
            raise RuntimeError("a script in the page failed")
        return res.get("result", {}).get("value")

    def wait_for(self, expression: str, seconds: float = 15):
        end = time.time() + seconds
        while time.time() < end:
            value = self.js(expression)
            if value:
                return value
            time.sleep(0.05)
        raise RuntimeError(f"timed out waiting for {expression}")


class Chrome:
    """A headless Chrome with a temporary profile. No window opens."""

    def __init__(self, exe: str, profile: Path) -> None:
        self.profile = profile
        args = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
                "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars", "--mute-audio", "about:blank"]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
        port_file = profile / "DevToolsActivePort"
        end = time.time() + 30
        while not port_file.exists() and time.time() < end:
            time.sleep(0.1)
        if not port_file.exists():
            self.close()
            raise RuntimeError("Chrome would not start headless here")
        time.sleep(0.3)
        self.port = int(port_file.read_text().split()[0])

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def __enter__(self) -> "Chrome":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class ChromeDriver(Driver):
    def __init__(self, chrome: Chrome, base: str, dark: bool = False) -> None:
        self.base = base
        self.cdp = Cdp(chrome.port)
        self.cdp.call("Page.enable")
        self.cdp.call("Emulation.setUserAgentOverride", userAgent=PHONE_AGENT)
        self.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}])
        self.set_viewport(*PHONE, SCALE)

    def set_viewport(self, w: int, h: int, scale: float) -> None:
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)

    def _settled(self) -> None:
        self.cdp.wait_for("window.__moved === undefined && document.readyState === 'complete'")
        self.cdp.js("document.fonts && document.fonts.ready.then(() => 1)")
        time.sleep(0.15)

    def _navigate(self, url: str) -> None:
        self.cdp.js("window.__moved = 1")
        self.cdp.call("Page.navigate", url=url)
        self._settled()

    def pair(self, url: str) -> None:
        self._navigate(url)
        self.cdp.wait_for("document.querySelector('form button') !== null")
        self.cdp.js("window.__moved = 1; document.querySelector('form button').click()")
        self._settled()
        self.cdp.wait_for("location.pathname === '/'")

    def open(self, path: str) -> None:
        self._navigate(self.base + path)

    def html(self) -> str:
        return self.cdp.js("document.documentElement.outerHTML") or ""

    def press(self, spec: Press) -> None:
        found = self.cdp.js(
            "(() => { const re = new RegExp(%s); const forms = [...document.forms].filter(f => re.test(f.getAttribute('action') || ''));"
            " const f = forms[%d]; if (!f) return 'no form';"
            " const b = [...f.querySelectorAll('button')].find(b => !%s || (b.name === %s && b.value === %s));"
            " if (!b) return 'no button'; window.__moved = 1; b.click(); return 'ok'; })()"
            % (json.dumps(spec.form), spec.nth, json.dumps(spec.name), json.dumps(spec.name), json.dumps(spec.value)))
        if found != "ok":
            raise RuntimeError(f"pressing {spec.form!r}: {found}")
        self._settled()

    def prepare(self, view: View) -> None:
        if view.open_details:
            self.cdp.js("document.querySelectorAll('details').forEach(d => { d.open = true; })")
        if view.highlight:
            self.cdp.js(
                "(() => { const e = document.querySelector(%s); if (!e) return; e.style.outline = '6px solid #ffb000';"
                " e.style.outlineOffset = '5px'; e.style.boxShadow = '0 0 0 12px rgba(255,176,0,0.35)'; })()" % json.dumps(view.highlight))
        if view.scroll:
            self.cdp.js("(() => { const e = document.querySelector(%s); if (e) { window.scrollTo(0, e.getBoundingClientRect().top + window.scrollY - 14); } })()" % json.dumps(view.scroll))
        else:
            self.cdp.js("window.scrollTo(0, 0)")
        time.sleep(0.2)

    def screenshot(self, dest: Path) -> None:
        self.cdp.call("Page.bringToFront")  # a tab behind another is not painted, and its screenshot waits forever
        shot = self.cdp.call("Page.captureScreenshot", format="png")
        dest.write_bytes(base64.b64decode(shot["data"]))


# ------------------------------------------------------------------------------------------------------------------------------
# The stage: a 1920 by 1080 page, rendered by the same Chrome, with the phone screenshot beside the caption.
# ------------------------------------------------------------------------------------------------------------------------------

STATIC = ROOT / "midstory" / "lookout" / "static" / "fonts"

# The organizer look's colours (docs/design/look.md): Classic for light, Night for dark. "strip" fills the title tab boxes and
# rings the phone; the text on a tab is the screen colour (the "bg" here), like the Lookout's title tab.
LIGHT = {"bg": "#C7CDBE", "ink": "#22281E", "muted": "#3A4434", "strip": "#2C3128"}
DARK = {"bg": "#151A14", "ink": "#C9D8BE", "muted": "#A9BB9D", "strip": "#2C3629"}


def _font_css() -> str:
    css = []
    for family, name in (("Atkinson Hyperlegible", "AtkinsonHyperlegible-Regular.woff2"), ("DotGothic16", "DotGothic16-Regular.woff2")):
        data = base64.b64encode((STATIC / name).read_bytes()).decode()
        weight = ""
        css.append(f"@font-face{{font-family:'{family}';{weight}src:url(data:font/woff2;base64,{data}) format('woff2');}}")
    return "".join(css)


def stage_html(scene: Scene, index: int, total: int, phone_name: str | None, dark: bool, fonts: str = "") -> str:
    c = DARK if dark else LIGHT
    css = (f"{fonts}html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:{c['bg']};color:{c['ink']};"
           "font-family:'Atkinson Hyperlegible',sans-serif;}"
           ".tag{position:absolute;left:80px;top:48px;font:40px/1 'DotGothic16',sans-serif;letter-spacing:3px;}"
           f".tag b{{background:{c['strip']};color:{c['bg']};padding:2px 14px;}}.tag span{{color:{c['muted']};margin-left:22px;}}"
           f".count{{position:absolute;right:80px;top:48px;font:40px/1 'DotGothic16',sans-serif;color:{c['muted']};}}"
           ".phone{position:absolute;left:150px;top:118px;height:940px;width:434px;border-radius:44px;background:#0b0c0b;"
           f"padding:0;box-shadow:0 0 0 6px {c['strip']},12px 14px 0 6px rgba(0,0,0,.35);overflow:hidden;}}"
           ".phone img{display:block;width:434px;height:940px;}"
           ".cap{position:absolute;left:760px;right:130px;top:0;bottom:0;display:flex;align-items:center;}"
           ".cap p{margin:0;font-size:60px;line-height:1.28;font-weight:500;}"
           ".card{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;}"
           ".card h1{margin:0;font:200px/1 'DotGothic16',sans-serif;letter-spacing:14px;"
           f"background:{c['strip']};color:{c['bg']};padding:0 50px;}}"
           ".card h2{margin:56px 0 0;font-size:64px;font-weight:500;}"
           f".card p{{margin:40px 160px 0;font-size:46px;line-height:1.3;color:{c['muted']};}}")
    tag = f'<div class="tag"><b>MIDSTORY</b><span>DEMO &middot; INVENTED NOTES</span></div><div class="count">{index} / {total}</div>'
    if scene.card is not None:
        head, line = scene.card
        body = (f'<div class="card"><h1>{html_lib.escape(head)}</h1><h2>{html_lib.escape(line)}</h2>'
                f"<p>{html_lib.escape(scene.caption)}</p></div>")
        tag = ""
    else:
        body = (f'<div class="phone"><img src="{phone_name}" alt=""></div>'
                f'<div class="cap"><p>{html_lib.escape(scene.caption)}</p></div>')
    return f"<!doctype html><html><head><meta charset=utf-8><style>{css}</style></head><body>{tag}{body}</body></html>"


# ------------------------------------------------------------------------------------------------------------------------------
# Walking the storyboard, and joining the stills.
# ------------------------------------------------------------------------------------------------------------------------------

def walk_scene(scene: Scene, rig: Rig, driver: Driver, dest: Path | None = None) -> str:
    """Do a scene's steps, check the live page, and (with a `dest`) photograph it. Returns the page's HTML."""
    for step in scene.steps:
        if isinstance(step, Run):
            rig.run_job(step.job, step.key)
        elif isinstance(step, Mark):
            rig.mark_changes()
        elif isinstance(step, Open):
            driver.open(rig.url(step.url))
        elif isinstance(step, Press):
            driver.press(dataclasses.replace(step, form=rig.url(step.form)))
    driver.prepare(scene.view)
    page = driver.html()
    check_page(page, f"scene {scene.id}")
    if dest is not None:
        driver.screenshot(dest)
    return page


def ffmpeg_command(ffmpeg: str, frames: list[Path], durations: list[float], out: Path, fade: float = FADE, fps: int = FPS) -> list[str]:
    """One looped still per scene, joined by cross-fades. Each still is looped for its duration plus a fade, and each fade starts
    where the scene's duration ends, so the scenes' times add up as they are (the video is their sum plus the last fade)."""
    if len(frames) != len(durations) or not frames:
        raise ValueError("one duration for each frame, and at least one frame")
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for f, d in zip(frames, durations):
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{d + fade:.3f}", "-i", str(f)]
    parts = [f"[{i}:v]format=yuv420p,setsar=1,fps={fps}[v{i}]" for i in range(len(frames))]
    last, offset = "v0", 0.0
    for i in range(1, len(frames)):
        offset += durations[i - 1]
        parts.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[x{i}]")
        last = f"x{i}"
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-movflags", "+faststart", str(out)]
    return cmd


class StageRenderer:
    """A second tab in the same Chrome, at stage size, so the phone tab keeps its page between scenes."""

    def __init__(self, chrome: Chrome) -> None:
        self.cdp = Cdp(chrome.port)
        self.cdp.call("Page.enable")
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=STAGE[0], height=STAGE[1], deviceScaleFactor=1, mobile=False)

    def render(self, html_path: Path, dest: Path) -> None:
        self.cdp.call("Page.bringToFront")
        self.cdp.js("window.__moved = 1")
        self.cdp.call("Page.navigate", url=html_path.resolve().as_uri())
        self.cdp.wait_for("window.__moved === undefined && document.readyState === 'complete'")
        self.cdp.wait_for("document.fonts.status === 'loaded' && [...document.images].every(i => i.complete)")
        time.sleep(0.15)
        self.cdp.call("Page.bringToFront")
        dest.write_bytes(base64.b64decode(self.cdp.call("Page.captureScreenshot", format="png")["data"]))


def make_video(out: Path, *, dark: bool, frames_only: bool, chrome_exe: str | None, ffmpeg_exe: str | None, say=print) -> int:
    chrome_path = find_chrome(chrome_exe)
    if not chrome_path:
        say("No Chrome or Chromium found. Install one, or pass --chrome PATH.")
        return 1
    ffmpeg_path = None
    if not frames_only:
        ffmpeg_path = find_ffmpeg(ffmpeg_exe)
        if not ffmpeg_path:
            say("No ffmpeg found. Install it, or pass --ffmpeg PATH, or use --frames-only.")
            return 1
    work, frames_dir = out / "work", out / "frames"
    for d in (work, frames_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    fonts = _font_css()
    total = len(STORYBOARD)
    frames: list[Path] = []
    with Rig() as rig, tempfile.TemporaryDirectory(prefix="midstory-demo-chrome-") as profile, \
            Chrome(chrome_path, Path(profile)) as chrome:
        driver = ChromeDriver(chrome, rig.base, dark)
        driver.pair(rig.pair_url())
        stage_tab = StageRenderer(chrome)
        before = rig.snapshot()
        for n, scene in enumerate(STORYBOARD, 1):
            phone = None
            if scene.card is None:
                phone = work / f"phone-{n:02d}-{scene.id}.png"
                walk_scene(scene, rig, driver, phone)
            else:
                walk_scene(scene, rig, driver)  # a card has no page, but its steps (none) still run
            stage = stage_html(scene, n, total, phone.name if phone else None, dark)
            check_page(stage, f"stage {scene.id}")
            html_path = work / f"stage-{n:02d}-{scene.id}.html"
            html_path.write_text(stage_html(scene, n, total, phone.name if phone else None, dark, fonts), encoding="utf-8")
            png = frames_dir / f"{n:02d}-{scene.id}.png"
            stage_tab.render(html_path, png)
            frames.append(png)
            say(f"  scene {n}/{total}: {scene.id}")
        if rig.snapshot() != before:
            say("The notes are not back as they were after the undo; the video would be wrong. Stopping.")
            return 1
    say(f"{len(frames)} frames in {frames_dir.relative_to(out.parent) if out.parent in frames_dir.parents else frames_dir}")
    if frames_only:
        return 0
    video = out / "midstory-demo.mp4"
    cmd = ffmpeg_command(ffmpeg_path, frames, [scene_seconds(s) for s in STORYBOARD], video)
    say("Joining the frames with ffmpeg...")
    done = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
    if done.returncode != 0:
        say("ffmpeg failed: " + (done.stderr.strip().splitlines() or ["no message"])[-1])
        return 1
    say(f"{video.name}: about {video_seconds():.0f} seconds, {video.stat().st_size / 1e6:.1f} MB")
    return 0


def shrink_png(path: Path, limit: int = MAX_STILL_BYTES, sips: str | None = None) -> None:
    """Make a PNG smaller with the Mac's own `sips` (halving its size step by step) until it is under `limit` bytes."""
    sips = shutil.which("sips") if sips is None else sips
    while path.stat().st_size > limit:
        if not sips:
            raise RuntimeError(f"{path.name} is over {limit // 1000} KB and there is no sips to shrink it")
        width = int(re.search(r"pixelWidth:\s*(\d+)", subprocess.run([sips, "-g", "pixelWidth", str(path)], capture_output=True, text=True).stdout).group(1))  # noqa: S603
        done = subprocess.run([sips, "--resampleWidth", str(int(width * 0.85)), str(path)], capture_output=True, text=True)  # noqa: S603
        if done.returncode != 0:
            raise RuntimeError(f"sips could not shrink {path.name}")


def make_stills(out: Path, *, dark: bool, chrome_exe: str | None, say=print) -> int:
    chrome_path = find_chrome(chrome_exe)
    if not chrome_path:
        say("No Chrome or Chromium found. Install one, or pass --chrome PATH.")
        return 1
    plan = stills_plan()
    out.mkdir(parents=True, exist_ok=True)
    taken = 0
    with Rig() as rig, tempfile.TemporaryDirectory(prefix="midstory-demo-chrome-") as profile, \
            Chrome(chrome_path, Path(profile)) as chrome:
        driver = ChromeDriver(chrome, rig.base, dark)
        driver.pair(rig.pair_url())
        before = rig.snapshot()
        for scene in STORYBOARD:
            if scene.card is not None:
                continue
            here = plan.get(scene.id, [])
            phone = next((s for s in here if not s.desktop), None)
            walk_scene(scene, rig, driver, out / f"{phone.name}.png" if phone else None)
            if phone:
                shrink_png(out / f"{phone.name}.png")
                say(f"  {phone.name}.png")
                taken += 1
            for still in (s for s in here if s.desktop):
                driver.set_viewport(*DESKTOP, 1)
                driver.open(rig.url(still.path))
                driver.prepare(still.view)
                check_page(driver.html(), f"still {still.name}")
                driver.screenshot(out / f"{still.name}.png")
                shrink_png(out / f"{still.name}.png")
                driver.set_viewport(*PHONE, SCALE)
                say(f"  {still.name}.png")
                taken += 1
        if rig.snapshot() != before:
            say("The notes are not back as they were after the undo; the pictures would be wrong. Stopping.")
            return 1
    say(f"{taken} pictures in {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="demo_video", description="Make the demo video from the repo, on invented notes.")
    p.add_argument("--dark", action="store_true", help="use the dark look")
    p.add_argument("--frames-only", action="store_true", help="stop after the frames (no ffmpeg)")
    p.add_argument("--out", default=str(ROOT / "build" / "demo-video"), help="where to write (default build/demo-video)")
    p.add_argument("--chrome", help="path to Chrome or Chromium")
    p.add_argument("--ffmpeg", help="path to ffmpeg")
    p.add_argument("--stills", metavar="DIR", help="make no video; write the README's screenshots into DIR")
    args = p.parse_args(argv)
    try:
        if args.stills:
            return make_stills(Path(args.stills).resolve(), dark=args.dark, chrome_exe=args.chrome)
        return make_video(Path(args.out).resolve(), dark=args.dark, frames_only=args.frames_only, chrome_exe=args.chrome,
                          ffmpeg_exe=args.ffmpeg)
    except (LeakError, RuntimeError) as exc:
        print(f"demo_video: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
