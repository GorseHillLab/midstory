"""`midstory transcripts wispr ...`, the tick step for Wispr Flow, its cards, and its lines in `doctor`.

Design: docs/design/wispr-flow-source.md, sections 3 and 7 (Brief B). The fetcher itself is `midstory/feeds/wispr.py`; this
file wires it in. Rules kept here:
- Every call to `claude` is an argument list (never a shell string), run with `cwd=<home>`. `login` gets the person's terminal.
- Midstory never reads, copies or stores the sign-in. It only runs `claude mcp login` and looks at what the connect check says.
- Every write to `state/wispr.json` outside `wispr.sync` happens while holding `state/wispr.lock`, after `sync` returns.
- Cards and status lines are kernel-written. A meeting title never appears in one.
- No push alert is sent for anything here.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from midstory import asks, privacy, setup_actions
from midstory import config as config_mod
from midstory.cli import common
from midstory.cli.common import Home
from midstory.errors import MidstoryError, Refused
from midstory.feeds import wispr
from midstory.feeds.files import FeedError

SIGNIN_RECHECK = timedelta(hours=6)
BACKOFF_HOURS = (2, 4, 8, 24)
CARD_REPEAT = timedelta(days=7)
FAILING_CARD_AFTER = timedelta(days=3)
MAX_SINCE_DAYS = 30
CONNECT_TIMEOUT_SECONDS = 60.0
CARD_MODULE = "midstory"
LOCK_NAME = "wispr.lock"

# What the person needs to know before signing in (design section 3, setup steps 2 and 3).
PLAN_WORDS = (
    "Midstory can read your meeting transcripts from Wispr Flow. To do that it uses Wispr Flow's own connection for Claude Code.",
    "Your Wispr Flow plan needs Notetaker and MCP access for this to work.",
    "Claude reads each transcript once while Midstory fetches it, so your privacy settings must let meeting transcripts go to Claude.",
)
SIGNIN_WORDS = (
    "The sign-in you are about to give Claude Code can also change your Wispr Flow notes and folders. Midstory only ever lets its",
    "fetcher read meetings: it holds no tool that writes. Midstory never sees or stores the sign-in itself; Claude Code keeps it.",
    "To remove it later: midstory transcripts wispr off --sign-out",
)


# ------------------------------------------------------------------ small helpers


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat()


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        t = datetime.fromisoformat(value)
    except ValueError:
        return None
    return t if t.tzinfo is not None and t.utcoffset() is not None else None


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def _when_words(t: datetime, zone: str) -> str:
    """'Tue 1 Dec at 14:00' in the person's zone. Never a title."""
    local = t.astimezone(_zone(zone))
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b')} at {local.strftime('%H:%M')}"


def _day_words(t: datetime, zone: str) -> str:
    local = t.astimezone(_zone(zone))
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b')}"


def _ago(t: datetime | None, now: datetime) -> str:
    if t is None:
        return "never"
    secs = (now - t).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 7200:
        return f"{int(secs // 60)} minutes ago"
    if secs < 86400 * 2:
        return f"{int(secs // 3600)} hours ago"
    return f"{int(secs // 86400)} days ago"


def sha8(meeting_id: str) -> str:
    return hashlib.sha256(meeting_id.encode("utf-8")).hexdigest()[:8]


def settings_for(cfg: config_mod.Config) -> wispr.Settings:
    t = config_mod.wispr_settings(cfg)
    return wispr.Settings(
        every_minutes=int(t["every_minutes"]), lookback_days=float(t["lookback_days"]),
        max_meetings_per_sync=int(t["max_meetings_per_sync"]), max_usd_per_day=float(t["max_usd_per_day"]),
    )


@contextlib.contextmanager
def try_lock(home: Path) -> Iterator[bool]:
    """Take `state/wispr.lock` without waiting. Yields False when another run (the timer, or `sync` in a terminal) holds it."""
    path = Path(home) / "state" / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _sources_set(home: Path, now: datetime) -> None:
    path = setup_actions.sources_path(home)
    data = {**setup_actions.read_json(path), "schema": setup_actions.SOURCES_SCHEMA, "wispr": {"since": _iso(now)}}
    setup_actions.write_json(path, data)


def _sources_unset(home: Path) -> bool:
    path = setup_actions.sources_path(home)
    data = setup_actions.read_json(path)
    if "wispr" not in data:
        return False
    data.pop("wispr")
    data["schema"] = setup_actions.SOURCES_SCHEMA
    setup_actions.write_json(path, data)
    return True


# ------------------------------------------------------------------ the privacy ask and the cards


def raise_privacy_ask(home: Path, cfg: config_mod.Config, now: datetime) -> asks.Ask:
    """The one ask for "may Midstory fetch your Wispr Flow meetings through Claude?". Same action as a job's privacy ask (answering
    either lets transcripts go to Claude), so it checks config.toml hasn't changed since it was asked."""
    file_values = {"transcripts": None if cfg.privacy_file.get("transcripts") is None else sorted(cfg.privacy_file["transcripts"])}
    tag = hashlib.sha256(json.dumps(file_values, sort_keys=True).encode()).hexdigest()[:8]
    return asks.raise_ask(
        home,
        module=CARD_MODULE,
        title="Let Midstory fetch your Wispr Flow meetings through Claude?",
        body=(
            "Midstory fetches your meeting transcripts from Wispr Flow by asking Claude to read them, and your privacy settings "
            "don't let meeting transcripts go to Claude. Nothing is fetched until you allow it."
        ),
        options=[asks.Option("allow", "Allow it"), asks.Option("keep", "Keep it blocked", True)],
        action=asks.Action("allow", "set_setting", {"setting": "privacy", "kinds": ["transcripts"], "destination": "claude", "file": file_values}),
        dedupe_key=f"privacy:source.wispr:{tag}",
        now=now,
    )


def _dismiss_cards(home: Path, now: datetime, keys: set[str] | None = None, prefix: str | None = None) -> None:
    """Dismiss open Wispr cards (by exact key, or by key prefix). Never raises."""
    try:
        for a in asks.list_open(home, now):
            key = a.dedupe_key or ""
            if a.is_card and ((keys and key in keys) or (prefix and key.startswith(prefix))):
                try:
                    asks.dismiss(home, a.id, now)
                except MidstoryError:
                    pass
    except MidstoryError:
        pass


def _card_due(state: dict, key: str, now: datetime, repeat: timedelta = CARD_REPEAT) -> bool:
    last = _parse((state.get("cards") or {}).get(key))
    return last is None or now - last >= repeat


def _card(home: Path, state: dict, key: str, title: str, body: str, now: datetime) -> None:
    if not isinstance(state.get("cards"), dict):
        state["cards"] = {}
    if not _card_due(state, key, now):
        return
    asks.add_card(home, module=CARD_MODULE, title=title[:79], body=body[:599], dedupe_key=key, now=now)
    state["cards"][key] = _iso(now)


def after_sync(home: Path, cfg: config_mod.Config, report: wispr.SyncReport, now: datetime) -> None:
    """After a sync, with the lock held: the cards and the few facts the status page needs. No push alerts, no titles."""
    state = wispr.load_state(home)
    if not isinstance(state.get("cards"), dict):
        state["cards"] = {}
    zone = cfg.zone

    if report.signin == "needs_signin":
        state.setdefault("signed_out_since", _iso(now))
        _card(home, state, "wispr:signin", "Wispr Flow needs you to sign in again",
              "Midstory can't reach your Wispr Flow meetings until you sign in again. In a terminal, run: midstory transcripts wispr login. "
              "Your meetings wait in Wispr Flow until then.", now)
    elif report.signin == "connected":
        if state.pop("signed_out_since", None) is not None or "wispr:signin" in state["cards"]:
            state["cards"].pop("wispr:signin", None)
            _dismiss_cards(home, now, keys={"wispr:signin"})

    if state.get("failures", 0) == 0:
        state.pop("last_problem", None)
        state["cards"].pop("wispr:failing", None)
    elif report.list_failed and report.lines:
        state["last_problem"] = " ".join(report.lines[0].split())[:200]
    if int(state.get("failures") or 0) > 0:
        base = _parse(state.get("last_ok")) or _parse(state.get("first_sync"))
        if base is not None and now - base >= FAILING_CARD_AFTER:
            _card(home, state, "wispr:failing", "Wispr Flow hasn't been fetched for days",
                  f"Midstory hasn't been able to fetch your meetings from Wispr Flow since {_day_words(base, zone)}. "
                  "In a terminal, run: midstory transcripts wispr status, to see what it last saw, or midstory doctor --live to test the connection.", now)

    for mid, entry in state["meetings"].items():
        if not isinstance(entry, dict) or entry.get("status") != "held" or entry.get("carded"):
            continue
        start = _parse(entry.get("start"))
        when = f"on {_when_words(start, zone)}" if start else "recently"
        asks.add_card(
            home, module=CARD_MODULE, title="A Wispr Flow meeting was not imported",
            body=(
                f"The transcript of your meeting {when} contained text that tried to make Midstory do something else, so Midstory "
                "left it out. You can still read it in Wispr Flow."
            ),
            dedupe_key=f"wispr:held:{sha8(mid)}", now=now,
        )
        entry["carded"] = True
    wispr.save_state(home, state)


# ------------------------------------------------------------------ the tick step


def due(state: dict, settings: wispr.Settings, now: datetime) -> bool:
    """Is a sync due? Every `every_minutes`; after failures, 2, 4, 8, then 24 hours; while signed out, a recheck every 6 hours."""
    signin = state.get("signin") if isinstance(state.get("signin"), dict) else {}
    if signin.get("status") == "needs_signin":
        last = _parse(signin.get("checked")) or _parse(state.get("last_attempt"))
        return last is None or last - now > timedelta(days=1) or now - last >= SIGNIN_RECHECK
    last = _parse(state.get("last_attempt"))
    if last is None or last - now > timedelta(days=1):  # never run, or a clock that moved back
        return True
    wait = timedelta(minutes=settings.every_minutes)
    failures = int(state.get("failures") or 0)
    if failures > 0:
        wait = max(wait, timedelta(hours=BACKOFF_HOURS[min(failures, len(BACKOFF_HOURS)) - 1]))
    return now - last >= wait


def tick(home: Home, now: datetime) -> None:
    """The last step of the tick (the caller has already stopped for `STOP`). Raises only for the caller's guard to log."""
    if not privacy.wispr_set_up(home.path):
        return
    cfg = home.config
    with try_lock(home.path) as got:
        if not got:
            return
        if privacy.wispr_blocked(cfg):
            state = wispr.load_state(home.path)
            if _card_due(state, "privacy", now, CARD_REPEAT):  # asked once a week at most, not every minute
                raise_privacy_ask(home.path, cfg, now)
                state.setdefault("cards", {})["privacy"] = _iso(now)
                wispr.save_state(home.path, state)
            return
        settings = settings_for(cfg)
        if not due(wispr.load_state(home.path), settings, now):
            return
        report = wispr.sync(
            home.path, home.feed_adapter(), now=now, settings=settings, zone=cfg.zone, model=cfg.model_for("small"), via="tick",
        )
        after_sync(home.path, cfg, report, now)


# ------------------------------------------------------------------ running `claude`


def _headless() -> bool:
    """No browser to open here: over SSH, or on Linux with no display."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY") or os.environ.get("SSH_CLIENT"):
        return True
    return sys.platform != "darwin" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _claude_path() -> str:
    claude = shutil.which("claude")
    if claude is None:
        raise Refused("The `claude` command isn't installed or isn't on your PATH. Install Claude Code from claude.com/claude-code first.")
    return claude


def _claude(home: Path, *args: str, terminal: bool = False) -> subprocess.CompletedProcess:
    """One `claude` call: an argument list, run in the home folder. With `terminal` the person's own terminal is attached."""
    cmd = [_claude_path(), *args]
    if terminal:
        return subprocess.run(cmd, cwd=home, check=False)
    return subprocess.run(cmd, cwd=home, check=False, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)


def connect_check(claude: str, model: str = "haiku", timeout: float = CONNECT_TIMEOUT_SECONDS) -> str:
    """Run the fetcher's command and stop at `init`, which comes before any model call. Returns `connected`, `needs_signin` or
    `unreachable`. Runs from a fresh private empty folder, like a fetch."""
    cmd = wispr.fetch_command(claude, model=model, allowed_tool=wispr.LIST_TOOL, max_usd=wispr.LIST_MAX_USD, schema=wispr.LIST_RECEIPT_SCHEMA)
    folder = Path(tempfile.mkdtemp(prefix="midstory-wispr-check-"))
    proc = None
    try:
        os.chmod(folder, 0o700)
        try:
            proc = subprocess.Popen(
                cmd, cwd=folder, env=wispr.fetch_env(dict(os.environ)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            return "unreachable"
        timer = threading.Timer(timeout, lambda: wispr._signal_group(proc, signal.SIGKILL))
        timer.daemon = True
        timer.start()
        reader = wispr.StreamReader()
        try:
            try:
                proc.stdin.write(b"This is a connection check. Do nothing.")
                proc.stdin.close()
            except OSError:
                pass
            for raw in proc.stdout:
                reader.feed(raw.decode("utf-8", errors="replace"))
                if reader.events.init is not None or reader.abort or reader.error:
                    break  # init is all that is needed: stop before the model is called
        finally:
            timer.cancel()
    finally:
        if proc is not None:
            wispr._kill_group(proc)
            wispr._signal_group(proc, signal.SIGKILL)
        shutil.rmtree(folder, ignore_errors=True)
    if reader.signin in ("connected", "needs_signin"):
        return reader.signin
    return "unreachable"


def _connect_words(result: str) -> str:
    return {
        "connected": "Claude Code reaches Wispr Flow with your sign-in.",
        "needs_signin": "Claude Code needs you to sign in to Wispr Flow: midstory transcripts wispr login",
        "unreachable": "Claude Code can't reach Wispr Flow right now.",
    }[result]


def _flag_problem(claude: str) -> str | None:
    """A plain sentence if this Claude Code doesn't list the fetcher's extra options, else None."""
    from midstory.cli import setup

    try:
        h = setup._run_quiet([claude, "--help"], 30)
    except (OSError, subprocess.SubprocessError):
        return "`claude --help` didn't run, so Wispr Flow's options couldn't be checked."
    if h.returncode != 0:
        return "`claude --help` failed, so Wispr Flow's options couldn't be checked."
    text = h.stdout + h.stderr
    missing = [f for f in wispr.WISPR_FLAGS if not setup._flag_listed(f, text)]
    if missing:
        return f"This Claude Code doesn't list the option(s) {', '.join(missing)} that Wispr Flow needs; update Claude Code (`claude update`)."
    return None


# ------------------------------------------------------------------ doctor


_HELP_CACHE: dict[str, tuple[float, str | None]] = {}


def doctor_results(home: Home, live: bool, cached: bool, now: datetime | None = None) -> list[tuple[bool | None, str]]:
    """Doctor's Wispr Flow lines (ok, text); nothing at all unless Wispr Flow is set up."""
    import time

    if not privacy.wispr_set_up(home.path):
        return []
    now = now or datetime.now(timezone.utc)
    out: list[tuple[bool | None, str]] = []
    try:
        config_mod.wispr_settings(home.config)
    except MidstoryError as e:
        out.append((False, str(e)))
    claude = shutil.which("claude")
    if claude is None:
        out.append((False, "Wispr Flow needs the `claude` command, which isn't installed or isn't on your PATH."))
    else:
        hit = _HELP_CACHE.get(claude) if cached else None
        if hit is not None and time.monotonic() - hit[0] < 600:
            problem = hit[1]
        else:
            problem = _flag_problem(claude)
            if cached:
                _HELP_CACHE[claude] = (time.monotonic(), problem)
        out.append((False, problem) if problem else (True, "Claude Code has the extra options Wispr Flow needs."))
    if privacy.wispr_blocked(home.config):
        out.append((False, "Your privacy settings don't let meeting transcripts go to Claude, so Wispr Flow fetches nothing. "
                           "Answer the question in the Lookout, or add \"claude\" to transcripts in [privacy] in config.toml."))
    else:
        out.append((True, "Your privacy settings let meeting transcripts go to Claude, which Wispr Flow needs."))
    out.append(_timer_line(home.path, now))
    if live and claude is not None:
        result = connect_check(claude, home.config.model_for("small"))
        out.append((True, "Claude Code reaches Wispr Flow with your sign-in.") if result == "connected"
                    else (False, _connect_words(result)))
    elif not live:
        out.append((True, "The Wispr Flow connection is checked only with `midstory doctor --live`."))
    return out


def _timer_line(home: Path, now: datetime) -> tuple[bool | None, str]:
    """What the timer last saw, from `state/wispr.json` alone (no network call)."""
    try:
        state = wispr.load_state(home)
    except FeedError as e:
        return False, str(e)
    signin = state.get("signin") if isinstance(state.get("signin"), dict) else {}
    status, checked, via = signin.get("status"), _parse(signin.get("checked")), signin.get("via")
    if status == "needs_signin":
        return False, "Wispr Flow needs you to sign in again: midstory transcripts wispr login"
    if status == "connected" and via == "tick" and checked is not None:
        return True, f"The timer fetched from Wispr Flow {_ago(checked, now)}."
    if status == "unreachable":
        return None, "The timer couldn't reach Wispr Flow the last time it tried; it tries again on its own."
    return None, "The timer hasn't reached Wispr Flow yet; its first run, within 2 hours, proves the sign-in works without you."


# ------------------------------------------------------------------ the commands


def _open(args: argparse.Namespace) -> Home:
    return common.open_home(args.home)


def _need_privacy(home: Home, now: datetime) -> bool:
    """False (and says so) when transcripts may not go to Claude. Raises the ask so it shows in the Lookout."""
    if not privacy.wispr_blocked(home.config):
        return True
    raise_privacy_ask(home.path, home.config, now)
    print("Your privacy settings don't let meeting transcripts go to Claude, and Wispr Flow needs that: Claude reads each transcript once")
    print("while Midstory fetches it. Midstory has put a question in your Lookout and in `midstory ask`; allow it there, then run this again.")
    print('Or add "claude" to transcripts in [privacy] in config.toml.')
    return False


def _setup(args: argparse.Namespace) -> int:
    home = _open(args)
    now = datetime.now(timezone.utc)
    claude = _claude_path()
    problem = _flag_problem(claude)
    if problem:
        print(problem)
        return 1
    if not _need_privacy(home, now):
        return 1
    for line in PLAN_WORDS + ("",) + SIGNIN_WORDS + ("",):
        print(line)

    url = wispr.SERVER_CONFIG["url"]
    got = _claude(home.path, "mcp", "get", wispr.SERVER_NAME)
    if got.returncode == 0:
        if url not in (got.stdout or "") + (got.stderr or ""):
            print(f"Claude Code already has a server called {wispr.SERVER_NAME} that points somewhere else, so Midstory won't touch it.")
            print(f"Remove it (claude mcp remove --scope local {wispr.SERVER_NAME}) and run setup again.")
            return 1
        print("Claude Code already has the Wispr Flow connection for Midstory; keeping it.")
    else:
        added = _claude(home.path, "mcp", "add", "--scope", "local", "--transport", "http", wispr.SERVER_NAME, url)
        if added.returncode != 0:
            print("Claude Code couldn't add the Wispr Flow connection. Run `midstory doctor` to check the install, then try again.")
            return 1
        print("Added the Wispr Flow connection to Claude Code, for the Midstory home folder only.")

    login = ["mcp", "login", wispr.SERVER_NAME] + (["--no-browser"] if _headless() else [])
    print("Now sign in to Wispr Flow." + (" Follow the link it prints." if _headless() else " Your browser opens."))
    if _claude(home.path, *login, terminal=True).returncode != 0:
        print("The sign-in didn't finish. Run `midstory transcripts wispr login` to try again.")
        return 1
    result = connect_check(claude, home.config.model_for("small"))
    print(_connect_words(result))
    if result != "connected":
        print("Wispr Flow isn't switched on yet. Fix that, then run `midstory transcripts wispr setup` again.")
        return 1
    _sources_set(home.path, now)
    print("Wispr Flow is set up. Midstory fetches your meetings every couple of hours, from the timer.")
    if sys.stdin.isatty():
        if input("Fetch your recent meetings now? [y/N] ").strip().lower() in ("y", "yes"):
            return _sync_now(home, since=None)
    else:
        print("To fetch now: midstory transcripts wispr sync")
    return 0


def _login(args: argparse.Namespace) -> int:
    home = _open(args)
    now = datetime.now(timezone.utc)
    claude = _claude_path()
    if _claude(home.path, "mcp", "login", wispr.SERVER_NAME, *(["--no-browser"] if _headless() else []), terminal=True).returncode != 0:
        print("The sign-in didn't finish. Run this again to try once more.")
        return 1
    result = connect_check(claude, home.config.model_for("small"))
    print(_connect_words(result))
    if result != "connected":
        return 1
    with try_lock(home.path) as got:
        if not got:
            print("A fetch is running right now, so the sign-in note will update on its own at the next one.")
            return 0
        state = wispr.load_state(home.path)
        state["signin"] = {"status": "connected", "checked": _iso(now), "via": "terminal"}
        state.pop("signed_out_since", None)
        if isinstance(state.get("cards"), dict):
            state["cards"].pop("wispr:signin", None)
        wispr.save_state(home.path, state)
    _dismiss_cards(home.path, now, keys={"wispr:signin"})
    return 0


def _since_days(text: str, zone: str, now: datetime) -> float:
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise Refused("--since needs a date like 2026-11-20.") from None
    start = day.replace(tzinfo=_zone(zone))
    if start > now:
        raise Refused("--since can't be a date in the future.")
    days = (now - start).total_seconds() / 86400.0
    if days > MAX_SINCE_DAYS:
        raise Refused(f"--since can go back at most {MAX_SINCE_DAYS} days.")
    return max(days, 1.0)


def _sync_now(home: Home, since: str | None) -> int:
    now = datetime.now(timezone.utc)
    if (home.path / "STOP").exists():
        raise Refused("Midstory is stopped (the STOP file is in the home folder), so nothing is fetched.")
    if not privacy.wispr_set_up(home.path):
        raise Refused("Wispr Flow isn't set up. Run: midstory transcripts wispr setup")
    if not _need_privacy(home, now):
        return 1
    settings = settings_for(home.config)
    note = None
    if since is not None:
        settings.lookback_days = _since_days(since, home.config.zone, now)
    with try_lock(home.path) as got:
        if not got:
            print("A Wispr Flow fetch is already running (the timer, or another terminal). Try again in a few minutes.")
            return 1
        if since is not None:
            state = wispr.load_state(home.path)
            if state.pop("lookback_days", None) is not None:  # a shortened window from an earlier full list would override --since
                wispr.save_state(home.path, state)
            elif state["first_sync"] is None:
                note = "This is the first fetch, so it looks back 2 days only. Run it again to go further back."
        report = wispr.sync(
            home.path, home.feed_adapter(), now=now, settings=settings, zone=home.config.zone,
            model=home.config.model_for("small"), via="terminal",
        )
        after_sync(home.path, home.config, report, now)
    for line in report.lines:
        print(line)
    print(f"Wispr Flow: {report.imported} fetched, {report.held} not imported, {report.failed} failed this time, "
          f"{report.too_long} too long. Cost ${report.cost:.2f}.")
    if note:
        print(note)
    if report.imported >= settings.max_meetings_per_sync:
        print("That is the most for one fetch; run it again for more.")
    return 1 if report.signin == "needs_signin" else 0


def _sync(args: argparse.Namespace) -> int:
    return _sync_now(_open(args), args.since)


def _status(args: argparse.Namespace) -> int:
    home = _open(args)
    now = datetime.now(timezone.utc)
    if not privacy.wispr_set_up(home.path):
        print("Wispr Flow isn't set up. Run: midstory transcripts wispr setup")
        return 0
    zone = home.config.zone
    state = wispr.load_state(home.path)
    print(f"Last fetch that worked: {_ago(_parse(state.get('last_ok')), now)}.")
    print(f"Last try: {_ago(_parse(state.get('last_attempt')), now)}.")
    signin = state.get("signin") if isinstance(state.get("signin"), dict) else {}
    print("Sign-in, as the " + ("timer" if signin.get("via") == "tick" else "terminal") + " last saw it: " + str(signin.get("status", "unknown"))
          + (f" ({_ago(_parse(signin.get('checked')), now)})." if _parse(signin.get("checked")) else "."))
    counts: dict[str, int] = {}
    odd: list[str] = []
    for entry in state["meetings"].values():
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status"))
        counts[status] = counts.get(status, 0) + 1
        start = _parse(entry.get("start"))
        if status in ("held", "failed", "too_long") and start is not None:
            odd.append(f"  {status.replace('_', ' ')}: the meeting on {_when_words(start, zone)}")
    print("Meetings: " + (", ".join(f"{n} {s.replace('_', ' ')}" for s, n in sorted(counts.items())) or "none yet") + ".")
    for line in sorted(odd):
        print(line)
    today = now.astimezone(timezone.utc).date().isoformat()
    print(f"Cost today: ${float(state['cost_by_day'].get(today, 0.0)):.2f}.")
    for line in wispr_status(home.path, now):
        print(line)
    return 0


def wispr_status(home: Path, now: datetime) -> list[str]:
    from midstory import status as status_mod

    return status_mod.wispr_lines(home, now)


def _off(args: argparse.Namespace) -> int:
    home = _open(args)
    now = datetime.now(timezone.utc)
    if _sources_unset(home.path):
        print("Wispr Flow is switched off. The transcripts already fetched stay where they are.")
    else:
        print("Wispr Flow wasn't switched on.")
    _dismiss_cards(home.path, now, prefix="wispr:")
    if args.sign_out:
        for what, words in (("logout", ("mcp", "logout", wispr.SERVER_NAME)), ("remove", ("mcp", "remove", "--scope", "local", wispr.SERVER_NAME))):
            done = _claude(home.path, *words)
            ok = done.returncode == 0
            print(("Signed out of Wispr Flow." if what == "logout" else "Removed the Wispr Flow connection from Claude Code.") if ok
                  else ("Claude Code couldn't sign you out (maybe you were already signed out)." if what == "logout"
                        else "Claude Code couldn't remove the connection (maybe it was already gone)."))
    else:
        print("The Wispr Flow sign-in is still in Claude Code. To remove it too: midstory transcripts wispr off --sign-out")
    return 0


def register(parser: argparse.ArgumentParser, hp) -> None:
    """Add `setup | login | sync | status | off` under `midstory transcripts wispr`."""
    sub = parser.add_subparsers(dest="wispr_command", metavar="action", required=True)
    s = sub.add_parser("setup", help="add Wispr Flow's connection to Claude Code and sign in", parents=[hp()])
    s.set_defaults(func=_setup)
    s = sub.add_parser("login", help="sign in to Wispr Flow again (when the sign-in has expired)", parents=[hp()])
    s.set_defaults(func=_login)
    s = sub.add_parser("sync", help="fetch your Wispr Flow meetings now", parents=[hp()])
    s.add_argument("--since", metavar="YYYY-MM-DD", default=None, help="also fetch older meetings, back to this date (at most 30 days)")
    s.set_defaults(func=_sync)
    s = sub.add_parser("status", help="what was fetched, and what the sign-in looks like", parents=[hp()])
    s.set_defaults(func=_status)
    s = sub.add_parser("off", help="stop fetching from Wispr Flow (keeps what was fetched)", parents=[hp()])
    s.add_argument("--sign-out", action="store_true", help="also sign out of Wispr Flow and remove the connection from Claude Code")
    s.set_defaults(func=_off)
