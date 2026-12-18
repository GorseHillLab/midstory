#!/usr/bin/env python3
"""demo_video: make the 3-minute demo video from this repo, on invented notes. Standard library only.

  uv run python tools/demo_video.py [--dark] [--frames-only] [--out DIR] [--chrome PATH] [--ffmpeg PATH] [--narration DIR]
  uv run python tools/demo_video.py --stills DIR [--dark] [--chrome PATH]   (the README's and the guides' pictures)

It builds the same demo home `midstory demo` builds (Pat Example and friends), starts a Lookout on 127.0.0.1 for it, pairs a
headless Chrome, and walks the storyboard below: a proposal, the change shown, your yes (the Yes button pressed in the page, so
the phone's own form post), the note updated, then undo (the Undo button pressed in the page). Each scene is a phone-sized
screenshot placed beside its caption on a 1920 by 1080 stage that is itself rendered by Chrome; ffmpeg joins the stills.

The video has captions and is silent unless --narration is given. The Mac app's scenes show the real Lookout page at desktop
width inside a window frame drawn in HTML and CSS (no app, no screenshot of one). Everything is written under build/demo-video/
(git ignores build/). Chrome is always headless with a temporary profile: no window opens. Nothing is sent anywhere and no model
is called.

With --narration DIR it adds a voiceover: one recording per scene, DIR/<scene id>.wav (or .m4a, .aif, .aiff, .mp3), read by a
person (tools/record_narration.py records them). The clips are trimmed of silence at both ends into the work folder (the files in
DIR are never changed), each scene lasts as long as its line takes to say, and the clips are mixed into one AAC track in the mp4.
A scene with no clip stops the run (exit 2) before anything is rendered.

Pixels cannot be leak-scanned, so before each screenshot the live page's HTML is checked for a path, this computer's names, the
user name or a tailnet name, and the run stops if one is there. Pages that show paths (the Setup pages) are not in the storyboard.

With --stills DIR it makes no video. It walks the same storyboard and writes the README's and the guides' pictures into DIR (the
STILLS list below: phone shots and desktop shots of the real Lookout pages, and the first-run page `midstory setup` serves, on a
second temporary home), with the same HTML check before each one. The Setup page is shot scrolled to its install button: the
checks above it name the temporary demo home, so that part is out of the picture, and only the demo home's own path is let past
the HTML check. Pages that look at this computer (the speech-to-text program on Sources) are rendered with a program
search path holding only `claude`, so the picture says nothing about what is installed here.

Exit codes: 0 done, 1 a step failed or a page failed the leak check, 2 usage error.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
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
TOTAL_RANGE = (150.0, 180.0)  # the silent video's length in seconds, fades taken off
NARRATED_RANGE = (150.0, 200.0)  # a narrated video's length; outside it the tool warns and still makes the video
LEAD = 0.6  # seconds from a scene's start to its first spoken word (at least FADE, so speech starts after the cross-fade in)
TAIL = 0.8  # seconds of room after the last spoken word
SILENCE_DB = -45  # average loudness below this is silence: above a laptop microphone's hiss, below soft speech
KEEP_ROOM = 0.1  # seconds of room kept at each end of a trimmed clip
MIN_SOUND = 0.1  # a burst of sound shorter than this at either end is trimmed too: the tap that starts or stops a recording
AUDIO_EXTS = (".wav", ".m4a", ".aif", ".aiff", ".mp3")
HOLD_TITLE, HOLD_MAC, HOLD_NOTE, HOLD_SHORT = 3.5, 3.0, 3.0, 2.5  # extra seconds on a scene, after the caption's own time
NARRATED_HOLD = 0.5  # with a voice, a scene holds this share of its hold after the line: the voice sets the pace
START = datetime(2026, 12, 2, 8, 30, tzinfo=timezone.utc)  # the demo's own day, so the pages do not depend on today's date
PHONE_AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"

# ------------------------------------------------------------------------------------------------------------------------------
# The storyboard. One place to edit: each scene is its id, what to do (steps), what to show (view), its caption and its time.
# A scene lasts max(MIN_SECONDS, caption words / WORDS_PER_SECOND) + hold seconds (with narration: LEAD + clip + TAIL + hold * NARRATED_HOLD). {meeting} and {brief} in a URL are the ids of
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
    mac: bool = False   # shown as the Mac app's window (the Lookout page at desktop width, in a drawn frame), not a phone
    shows: str = ""     # a few words on what is on screen; the recorder tells the reader this next to the line


DAILY_NOTE = "section.dlg:last-of-type"  # the Today page's last dialog is the daily note
YES = Press(r"/asks/[^/]+/answer$", "option", "yes")
YES_BUTTON = 'form[action$="/answer"] button[value="yes"]'
UNDO_NEWEST = Press(r"/changes/{change0}/undo$")
UNDO_NEXT = Press(r"/changes/{change1}/undo$")
UNDO_BUTTON = 'form[action$="/undo"] button'

STORYBOARD: tuple[Scene, ...] = (
    Scene("title", "Midstory is a chief of staff for your notes. It reads your meetings and your day, proposes changes, and waits "
          "for your yes.",
          card=("MIDSTORY", "A demo on invented notes"), shows="the title card", hold=HOLD_TITLE),
    Scene("privacy", "It's built for privacy. Midstory runs on your own computer. There's no Midstory cloud and no account. Each "
          "job sends the AI only the kinds of data you've allowed, and your meetings can be transcribed right on your machine. The aim "
          "is to move as much of the AI onto your computer as possible, with a local-model option next on the roadmap. "
          "Everything in this demo is invented, and nothing in it leaves this computer.",
          card=("PRIVATE", "On your computer. Only what you allow. Local AI next."), shows="the privacy card"),
    Scene("mac-waiting", "This is Midstory's desktop app. This morning, a job read yesterday's two meeting transcripts, and now "
          "two things are waiting for you.",
          steps=(Run("meeting-notes.daily", "meeting"), Open("/?ask={meeting}")), mac=True,
          shows="Mac: the Waiting page, two questions", hold=HOLD_MAC),
    Scene("waiting", "The same questions reach your phone. The first one: file seven changes from those meetings. Two new meeting "
          "notes, a line in today's note, and four additions to people's pages.",
          steps=(Open("/?ask={meeting}"),), shows="phone: the question", hold=HOLD_SHORT),
    Scene("diff", "Before you answer, you see exactly what would be written, line by line. A job can never change your notes by "
          "itself. It can only ask.",
          steps=(Open("/?ask={meeting}"),), view=View(scroll="details.plan", open_details=True),
          shows="phone: the changes, line by line", hold=HOLD_SHORT),
    Scene("yes", "You decide with one tap. File them applies the changes. Not these leaves your notes exactly as they are.",
          view=View(scroll=YES_BUTTON, highlight=YES_BUTTON), shows="phone: the Yes button", hold=HOLD_SHORT),
    Scene("yes-pressed", "That tap goes to Midstory's one guarded writer. It makes the change, and keeps what it needs to put "
          "things back.", steps=(YES,), shows="phone: after the tap", hold=HOLD_SHORT),
    Scene("note", "Here's today's note. It now links the two new meeting notes, and the people's pages were updated too.",
          steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), shows="phone: today's note", hold=HOLD_NOTE),
    Scene("brief", "A second job, the morning brief, looks at the day ahead and offers a short summary for today's note.",
          steps=(Run("morning-brief.daily", "brief"), Open("/?ask={brief}")), view=View(scroll="details.plan", open_details=True),
          shows="phone: the brief's question", hold=HOLD_SHORT),
    Scene("brief-yes", "Same kind of card, same buttons. Nothing happens until you press one.",
          view=View(scroll=YES_BUTTON, highlight=YES_BUTTON), shows="phone: the Yes button", hold=HOLD_SHORT),
    Scene("brief-pressed", "Yes again. Two jobs, two changes, both made with your say-so.", steps=(YES,),
          shows="phone: after the tap", hold=HOLD_SHORT),
    Scene("brief-note", "And there's the brief in today's note: the day's events, what's due, and what's overdue.",
          steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), shows="phone: today's note", hold=HOLD_NOTE),
    Scene("mac-after", "Back on the desktop, your answers are already there. One thing is left: a heads-up that the Q3 numbers are due "
          "Friday. It needs no answer, just a glance.",
          steps=(Open("/"),), mac=True, shows="Mac: the Waiting page, one heads-up left", hold=HOLD_MAC),
    Scene("changes", "The Changes page lists everything Midstory has written, newest first, each with its own Undo button.",
          steps=(Mark(), Open("/changes")), shows="phone: the Changes page", hold=HOLD_SHORT),
    Scene("undo", "Changed your mind? Undo is one tap too.",
          view=View(scroll=UNDO_BUTTON, highlight=UNDO_BUTTON), shows="phone: the Undo button", hold=HOLD_SHORT),
    Scene("undo-pressed", "Both changes undone, newest first.",
          steps=(UNDO_NEWEST, UNDO_NEXT), shows="phone: after the undo", hold=HOLD_SHORT),
    Scene("note-back", "Today's note is back exactly as it was, byte for byte. Nothing lost, nothing left behind.",
          steps=(Open("/today"),), view=View(scroll=DAILY_NOTE), shows="phone: today's note", hold=HOLD_SHORT),
    Scene("closing", "Midstory is open source. To try this same demo yourself, run one command: midstory demo.",
          card=("MIDSTORY", "Local-first. Open source. Try it: midstory demo"), shows="the closing card", hold=HOLD_TITLE),
)


@dataclass(frozen=True)
class Still:
    """One README screenshot. A phone still photographs the storyboard scene `scene` as the video does. A desktop still is taken
    right after that scene, with the window made desktop-sized, by opening `path` and applying `view`."""
    name: str            # the file name, without .png
    scene: str           # the storyboard scene it belongs to
    desktop: bool = False
    path: str = ""       # a page to open after the scene ({meeting}, {pair} and so on); a phone still with no path is the scene
    view: View = field(default_factory=View)
    first_run: bool = False   # the first-run page of a home that is not set up yet, on a second temporary home (desktop only)
    no_programs: bool = False  # render the page with an empty program search path, so it cannot see what is installed here
    allow_home: bool = False   # the page names the demo home's own temporary path; it is scrolled out of the picture


STILLS: tuple[Still, ...] = (
    Still("phone-decision", "waiting"),   # a decision card waiting for a yes
    Still("phone-change", "diff"),        # the change shown before you approve
    Still("phone-undo", "undo"),          # the Undo button
    Still("desktop-lookout", "waiting", desktop=True, path="/?ask={meeting}"),   # the list of changes stays closed
    # the guides' pictures
    Still("desktop-setup-start", "waiting", desktop=True, first_run=True),   # "Start setting up", on a home not set up yet
    Still("desktop-setup", "waiting", desktop=True, path="/setup", allow_home=True,
          view=View(scroll="h2:nth-of-type(3)")),   # scrolled to "Install the timers and the Lookout service"
    Still("desktop-sources", "waiting", desktop=True, path="/sources", no_programs=True),
    Still("desktop-jobs", "waiting", desktop=True, path="/jobs"),
    Still("desktop-privacy", "waiting", desktop=True, path="/privacy"),
    Still("phone-today", "waiting", path="/today"),   # Today, before any change
    Still("phone-pair", "waiting", path="/pair/{pair}"),   # the page a phone opens to pair, before its button is pressed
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
        if still.first_run and not still.desktop:
            raise ValueError(f"still {still.name}: the first-run page is a desktop still")
        if still.desktop and not (still.path or still.first_run):
            raise ValueError(f"still {still.name}: a desktop still needs a page to open")
        names.add(still.name)
        plan.setdefault(still.scene, []).append(still)
    return plan


def scene_seconds(scene: Scene, clip: float | None = None) -> float:
    """How long a scene lasts. Without a voice: the caption's reading time (at least MIN_SECONDS) plus the hold. With a clip of
    `clip` seconds (trimmed): the lead-in, the clip, the tail and part of the hold (NARRATED_HOLD). This is the one place the timing lives."""
    if clip is not None:
        return LEAD + clip + TAIL + scene.hold * NARRATED_HOLD
    return max(MIN_SECONDS, len(scene.caption.split()) / WORDS_PER_SECOND) + scene.hold


def scene_durations(scenes=STORYBOARD, clips: dict[str, float] | None = None) -> list[float]:
    """Each scene's length. `clips` maps a scene id to its trimmed clip's seconds (None means a silent video)."""
    return [scene_seconds(s, None if clips is None else clips[s.id]) for s in scenes]


def scene_starts(durations: list[float]) -> list[float]:
    """When each scene begins on the cross-faded timeline: the sum of the scenes before it. The xfade chain's offsets and the
    audio placement both come from here, so the two cannot drift apart."""
    starts, total = [], 0.0
    for d in durations:
        starts.append(total)
        total += d
    return starts


def video_seconds(scenes=STORYBOARD, clips: dict[str, float] | None = None) -> float:
    """The length of the finished video: each scene's own time, plus the last scene's closing fade (each fade lies over the start
    of the next scene's still, so the scenes' times add up as they are)."""
    return sum(scene_durations(scenes, clips)) + FADE


# ------------------------------------------------------------------------------------------------------------------------------
# The leak check: pixels cannot be scanned, so the page is checked before it is photographed.
# ------------------------------------------------------------------------------------------------------------------------------

class LeakError(RuntimeError):
    pass


def mac_names() -> list[str]:
    """A Mac's own names (the local network name and the computer's name in Sharing settings). The host name Python sees can
    be a bare "Mac" from the network, which names no one, while these two often hold the owner's name."""
    if sys.platform != "darwin":
        return []
    found = []
    for key in ("LocalHostName", "ComputerName"):
        try:
            done = subprocess.run(["scutil", "--get", key], capture_output=True, text=True, timeout=5)  # noqa: S603, S607
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0 and done.stdout.strip():
            found.append(done.stdout.strip())
    return found


def forbidden_strings() -> list[tuple[str, bool]]:
    """(needle, whole_word). Paths and the tailnet suffix match anywhere; names match only as whole words."""
    out: list[tuple[str, bool]] = [(s, False) for s in ("/Users/", "/home/", "/var/folders", "/private/", "/tmp/", ".ts.net")]
    names = []
    try:
        host = socket.gethostname()
        names += [host, host.split(".")[0]]
    except OSError:
        pass
    names += mac_names()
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
        try:
            self.env = DemoEnv(self.tmp, data.demo_dir(), say=lambda *a, **k: None, now=self.clock)
            ctx = dataclasses.replace(background._lookout_context(self.env.home), now=lambda: self.clock)
            self.server = make_server(self.env.home_dir, ctx, port=0)
            threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        except BaseException:
            self.__exit__()     # `with` does not call __exit__ when __enter__ raises; the demo's clock would stay on for the rest of the process
            raise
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
        return f"{self.base}/pair/{self.pair_code()}"

    def pair_code(self) -> str:
        """A new one-time pairing code on the demo home (the same way `midstory lookout pair` makes one)."""
        from midstory.lookout import pairing
        return pairing.new_code(self.env.home_dir, self.clock)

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


def chrome_args(exe: str, profile: Path) -> list[str]:
    """Chrome's command line. --use-mock-keychain and --password-store=basic keep it away from the Mac's keychain and the Linux
    keyring: with a temporary HOME, macOS would otherwise put up a "Keychain Not Found" dialog on the screen."""
    args = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--use-mock-keychain", "--password-store=basic", "--disable-gpu", "--hide-scrollbars",
            "--mute-audio", "about:blank"]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        args.insert(-1, "--no-sandbox")
    return args


class Chrome:
    """A headless Chrome with a temporary profile. No window opens."""

    def __init__(self, exe: str, profile: Path) -> None:
        self.profile = profile
        self.proc = subprocess.Popen(chrome_args(exe, profile), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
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


MAC_WINDOW = (1088, 680)  # the Lookout page as shown in the drawn window, in stage pixels (DESKTOP scaled to 85%)
MAC_BAR = 44          # the title bar's height
MAC_LEFT, MAC_TOP = 60, 190


def mac_css(c: dict, dark: bool) -> str:
    """The Mac app's window, drawn: title bar in the screen colour the app uses (Classic in light, Night in dark), three plain
    circles, the title, a "Pair a phone…" button at the right, then the page. Rounded corners and a soft shadow."""
    w, h = MAC_WINDOW
    edge = "rgba(201,216,190,.16)" if dark else "rgba(34,40,30,.28)"
    return (f".macwin{{position:absolute;left:{MAC_LEFT}px;top:{MAC_TOP}px;width:{w}px;height:{h + MAC_BAR}px;border-radius:16px;"
            f"overflow:hidden;background:{c['bg']};box-shadow:0 0 0 1px {edge},0 30px 70px rgba(0,0,0,.38),0 8px 20px rgba(0,0,0,.25);}}"
            f".macbar{{position:relative;height:{MAC_BAR}px;display:flex;align-items:center;background:{c['bg']};"
            f"border-bottom:1px solid {edge};}}"
            ".macbtns{display:flex;gap:9px;margin-left:16px;}"
            ".macbtns i{display:block;width:13px;height:13px;border-radius:50%;}"
            ".macbtns i:nth-child(1){background:#ff5f57;}.macbtns i:nth-child(2){background:#febc2e;}.macbtns i:nth-child(3){background:#28c840;}"
            f".mactitle{{margin-left:26px;font:700 17px/1 'Atkinson Hyperlegible',sans-serif;color:{c['ink']};}}"
            f".macpair{{position:absolute;right:14px;top:8px;height:26px;padding:0 14px;border-radius:14px;box-sizing:border-box;"
            f"border:1px solid {edge};font:700 14px/24px 'Atkinson Hyperlegible',sans-serif;color:{c['ink']};}}"
            f".macwin img{{display:block;width:{w}px;height:{h}px;}}"
            f".macap{{left:{MAC_LEFT + w + 60}px;right:70px;}}.macap p{{font-size:48px;}}")


def mac_window_html(img_name: str) -> str:
    return ('<div class="macwin"><div class="macbar"><div class="macbtns"><i></i><i></i><i></i></div>'
            '<div class="mactitle">Midstory</div><div class="macpair">Pair a phone&hellip;</div></div>'
            f'<img src="{img_name}" alt=""></div>')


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
    if scene.mac:
        css += mac_css(c, dark)
    tag = f'<div class="tag"><b>MIDSTORY</b><span>DEMO &middot; INVENTED NOTES</span></div><div class="count">{index} / {total}</div>'
    if scene.card is not None:
        head, line = scene.card
        body = (f'<div class="card"><h1>{html_lib.escape(head)}</h1><h2>{html_lib.escape(line)}</h2>'
                f"<p>{html_lib.escape(scene.caption)}</p></div>")
        tag = ""
    elif scene.mac:
        body = (mac_window_html(phone_name) + f'<div class="cap macap"><p>{html_lib.escape(scene.caption)}</p></div>')
    else:
        body = (f'<div class="phone"><img src="{phone_name}" alt=""></div>'
                f'<div class="cap"><p>{html_lib.escape(scene.caption)}</p></div>')
    return f"<!doctype html><html><head><meta charset=utf-8><style>{css}</style></head><body>{tag}{body}</body></html>"


# ------------------------------------------------------------------------------------------------------------------------------
# Walking the storyboard, and joining the stills.
# ------------------------------------------------------------------------------------------------------------------------------

def walk_scene(scene: Scene, rig: Rig, driver: Driver, dest: Path | None = None) -> str:
    """Do a scene's steps, check the live page, and (with a `dest`) photograph it. Returns the page's HTML. A Mac scene is the same
    page at desktop width (device scale 2, for a sharp picture in the drawn window); every other scene is phone-sized."""
    driver.set_viewport(*DESKTOP, 2) if scene.mac else driver.set_viewport(*PHONE, SCALE)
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


def ffmpeg_command(ffmpeg: str, frames: list[Path], durations: list[float], out: Path, fade: float = FADE, fps: int = FPS,
                   clips: list[Path] | None = None, lead: float = LEAD, room: float = KEEP_ROOM) -> list[str]:
    """One looped still per scene, joined by cross-fades. Each still is looped for its duration plus a fade, and each fade starts
    where the scene's duration ends, so the scenes' times add up as they are (the video is their sum plus the last fade).
    With `clips` (one trimmed clip per scene, in order) the clips are placed at each scene's start plus `lead`, mixed into one
    track (a trimmed clip keeps `room` seconds of quiet at its start, so it is placed that much earlier and the first spoken word
    lands `lead` seconds after the scene's start), high-passed at 80 Hz, loudness-normalised to about -16 LUFS and written as AAC at 48 kHz."""
    if len(frames) != len(durations) or not frames:
        raise ValueError("one duration for each frame, and at least one frame")
    if clips is not None and len(clips) != len(frames):
        raise ValueError("one clip for each frame")
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for f, d in zip(frames, durations):
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{d + fade:.3f}", "-i", str(f)]
    starts = scene_starts(durations)
    parts = [f"[{i}:v]format=yuv420p,setsar=1,fps={fps}[v{i}]" for i in range(len(frames))]
    last = "v0"
    for i in range(1, len(frames)):
        parts.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={starts[i]:.3f}[x{i}]")
        last = f"x{i}"
    audio_args: list[str] = []
    if clips:
        total = sum(durations) + fade
        n = len(frames)
        for clip in clips:  # the clips are inputs after the stills, so their indexes follow the last frame's
            cmd += ["-i", str(clip)]
        for k in range(n):
            delay_ms = round((starts[k] + lead - room) * 1000)
            parts.append(f"[{n + k}:a]aresample=48000,aformat=channel_layouts=mono,adelay={delay_ms}:all=1[a{k}]")
        mix = "".join(f"[a{k}]" for k in range(n))
        parts.append(f"{mix}amix=inputs={n}:normalize=0:duration=longest,highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11,"
                     f"aresample=48000,atrim=end={total:.3f}[aout]")
        audio_args = ["-map", "[aout]", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k", "-t", f"{total:.3f}"]
    graph = ";".join(parts)
    cmd += ["-filter_complex"]
    cmd += [graph, "-map", f"[{last}]", *audio_args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-map_metadata", "-1", "-movflags", "+faststart", str(out)]
    return cmd


# ------------------------------------------------------------------------------------------------------------------------------
# Narration: find a clip for every scene, trim each one, measure it.
# ------------------------------------------------------------------------------------------------------------------------------

def find_clips(folder: Path, scenes=STORYBOARD) -> tuple[dict[str, Path], list[str], list[Path], list[str]]:
    """Look in `folder` for one clip per scene (`<scene id>.<ext>`, ext in AUDIO_EXTS, any case). Returns (clips by scene id,
    ids with no clip, audio files that match no scene, ids with more than one clip). Hidden files and sub-folders are ignored."""
    ids = [s.id for s in scenes]
    found: dict[str, list[Path]] = {i: [] for i in ids}
    extra: list[Path] = []
    for f in sorted(folder.iterdir()):
        if f.name.startswith(".") or not f.is_file() or f.suffix.lower() not in AUDIO_EXTS:
            continue
        (found[f.stem] if f.stem in found else extra).append(f)
    missing = [i for i in ids if not found[i]]
    dupes = [i for i in ids if len(found[i]) > 1]
    return {i: found[i][0] for i in ids if found[i]}, missing, extra, dupes


def find_ffprobe(ffmpeg: str) -> str | None:
    """ffprobe next to the given ffmpeg, or else on the PATH."""
    sibling = Path(ffmpeg).with_name("ffprobe")
    if os.path.isabs(ffmpeg) and os.access(sibling, os.X_OK):
        return str(sibling)
    return shutil.which("ffprobe")


def trim_command(ffmpeg: str, src: Path, dest: Path) -> list[str]:
    """Cut silence off both ends (the end by reversing, trimming and reversing back), keeping KEEP_ROOM at each end; a burst
    shorter than MIN_SOUND at an end (a tap on the phone) goes too. 48 kHz mono WAV, whatever the source was, with none of the
    source's tags (a voice memo's title can be the place it was recorded)."""
    one = (f"silenceremove=start_periods=1:start_duration={MIN_SOUND}:start_threshold={SILENCE_DB}dB:"
           f"start_silence={KEEP_ROOM}:detection=rms")
    return [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-map_metadata", "-1", "-af",
            f"{one},areverse,{one},areverse",
            "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(dest)]


def probe_seconds(ffprobe: str, path: Path) -> float:
    done = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],  # noqa: S603
                          capture_output=True, text=True)
    try:
        return float(done.stdout.strip())
    except ValueError:
        raise RuntimeError(f"ffprobe could not measure {path.name}") from None


def prepare_clips(ffmpeg: str, ffprobe: str, clips: dict[str, Path], work: Path) -> dict[str, tuple[Path, float]]:
    """Trim each clip into `work` (the originals are never touched) and measure it. {scene id: (trimmed file, seconds)}."""
    work.mkdir(parents=True, exist_ok=True)
    out: dict[str, tuple[Path, float]] = {}
    for scene_id, src in clips.items():
        dest = work / f"{scene_id}.wav"
        done = subprocess.run(trim_command(ffmpeg, src, dest), capture_output=True, text=True)  # noqa: S603
        if done.returncode != 0:
            raise RuntimeError(f"ffmpeg could not read the clip for {scene_id!r}: " + (done.stderr.strip().splitlines() or ["no message"])[-1])
        seconds = probe_seconds(ffprobe, dest)
        if seconds < 0.2:
            raise RuntimeError(f"the clip for {scene_id!r} is silent or empty")
        out[scene_id] = (dest, seconds)
    return out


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


def make_video(out: Path, *, dark: bool, frames_only: bool, chrome_exe: str | None, ffmpeg_exe: str | None, say=print,
               narration: Path | None = None) -> int:
    clips: dict[str, Path] = {}
    if narration is not None:  # checked first, so a missing line stops the run before anything is rendered
        if not narration.is_dir():
            say(f"--narration: {narration.name} is not a folder.")
            return 2
        clips, missing, extra, dupes = find_clips(narration)
        for f in extra:
            say(f"warning: {f.name} matches no scene (was a scene renamed?); it is not used.")
        if dupes:
            say("More than one clip for: " + ", ".join(dupes) + ". Keep one for each scene.")
        if missing:
            say("No clip for: " + ", ".join(missing) + ". Every scene needs one (cards too), named <scene id>.wav.")
        if dupes or missing:
            return 2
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
    trimmed: dict[str, tuple[Path, float]] = {}
    if clips and ffmpeg_path:
        ffprobe = find_ffprobe(ffmpeg_path)
        if not ffprobe:
            say("No ffprobe found next to ffmpeg or on the PATH.")
            return 1
        say("Trimming the clips...")
        trimmed = prepare_clips(ffmpeg_path, ffprobe, clips, work / "clips")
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
            if scene.card is None:  # a phone or Mac scene: the page's picture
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
    seconds = {i: t[1] for i, t in trimmed.items()} if trimmed else None
    durations = scene_durations(STORYBOARD, seconds)
    cmd = ffmpeg_command(ffmpeg_path, frames, durations, video,
                         clips=[trimmed[s.id][0] for s in STORYBOARD] if trimmed else None)
    say("Joining the frames with ffmpeg...")
    done = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
    if done.returncode != 0:
        say("ffmpeg failed: " + (done.stderr.strip().splitlines() or ["no message"])[-1])
        return 1
    length = video_seconds(STORYBOARD, seconds)
    say(f"{video.name}: about {length:.0f} seconds, {video.stat().st_size / 1e6:.1f} MB")
    low, high = NARRATED_RANGE if seconds else TOTAL_RANGE
    if seconds and not low <= length <= high:
        say(f"warning: the narrated video is {length:.0f} seconds; the aim is {low:.0f} to {high:.0f}.")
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


@contextlib.contextmanager
def no_programs():
    """A program search path with nothing on it but `claude`, for a moment, so a page that looks for installed programs (the
    speech-to-text one) finds none while the Lookout's own status line still sees Claude Code, as it does for a person who has
    set it up. Chrome and the Lookout are already running; only the page being made is affected (the Lookout answers in this
    same process)."""
    saved = os.environ.get("PATH")
    claude = shutil.which("claude")
    with tempfile.TemporaryDirectory(prefix="midstory-demo-nopath-") as only:
        if claude:
            os.symlink(claude, Path(only) / "claude")
        os.environ["PATH"] = only
        try:
            yield
        finally:
            if saved is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved


def first_run_still(driver: "ChromeDriver", dest: Path, name: str) -> None:
    """The page `midstory setup` opens, on a second temporary home that is not set up: the same SetupServer, with the same
    headless Chrome and the same HTML check. Nothing is pressed, so no home is made."""
    from midstory.lookout.firstrun import SetupServer

    with tempfile.TemporaryDirectory(prefix="midstory-demo-firstrun-") as tmp:
        server = SetupServer(default_home=Path(tmp) / "home", discover=lambda: [])  # no search of this computer's folders
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            port = server.server_address[1]
            driver.set_viewport(*DESKTOP, 1)
            driver._navigate(f"http://127.0.0.1:{port}/setup/{server.new_code()}")
            driver.prepare(View())
            check_page(driver.html(), f"still {name}")
            driver.screenshot(dest)
        finally:
            server.shutdown()
            server.server_close()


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
            phone = next((s for s in here if not s.desktop and not s.path), None)
            walk_scene(scene, rig, driver, out / f"{phone.name}.png" if phone else None)
            if phone:
                shrink_png(out / f"{phone.name}.png")
                say(f"  {phone.name}.png")
                taken += 1
            for still in (s for s in here if s is not phone):
                dest = out / f"{still.name}.png"
                if still.first_run:
                    first_run_still(driver, dest, still.name)
                else:
                    driver.set_viewport(*DESKTOP, 1) if still.desktop else driver.set_viewport(*PHONE, SCALE)
                    if "{pair}" in still.path:
                        rig.asks["pair"] = rig.pair_code()
                    with no_programs() if still.no_programs else contextlib.nullcontext():
                        driver.open(rig.url(still.path))
                    driver.prepare(still.view)
                    page = driver.html()
                    if still.allow_home:
                        page = page.replace(str(rig.tmp), "[the demo home]")
                    if still.no_programs:  # the product's own install advice names "a Mac" in general, which the name check reads as this one
                        from midstory.feeds import audio as audio_feed
                        page = page.replace(html_lib.escape(audio_feed.install_hint()), "[install advice]")
                    check_page(page, f"still {still.name}")
                    driver.screenshot(dest)
                shrink_png(dest)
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
    p.add_argument("--narration", metavar="DIR", help="add a voiceover: one clip per scene, DIR/<scene id>.wav (or m4a, aif, mp3)")
    p.add_argument("--stills", metavar="DIR", help="make no video; write the README's and the guides' pictures into DIR")
    args = p.parse_args(argv)
    if args.stills and args.narration:
        p.error("--stills makes no video, so --narration does not apply")
    try:
        if args.stills:
            return make_stills(Path(args.stills).resolve(), dark=args.dark, chrome_exe=args.chrome)
        return make_video(Path(args.out).resolve(), dark=args.dark, frames_only=args.frames_only, chrome_exe=args.chrome,
                          ffmpeg_exe=args.ffmpeg,
                          narration=Path(args.narration).resolve() if args.narration else None)
    except (LeakError, RuntimeError) as exc:
        print(f"demo_video: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
