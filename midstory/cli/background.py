"""Commands that run in the background or set up what feeds them: tick, schedule, calendar, transcripts, lookout, notify."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable

from midstory import approvals, asks, notify, offers, scheduler, status
from midstory.cli import common, home_parent
from midstory.cli.common import Home
from midstory.cli.jobs import job_states
from midstory.errors import MidstoryError
from midstory.feeds import audio as audio_feed
from midstory.feeds import calendar as calendar_feed
from midstory.feeds import secrets as feed_secrets
from midstory.feeds import transcripts as transcripts_feed
from midstory.lookout import pairing
from midstory.lookout import server as lookout_server
from midstory.runner import run_job
from midstory.storage.fsio import write_atomic

CALENDAR_EVERY = timedelta(minutes=30)
SOURCES_SCHEMA = "midstory.sources/1"
FEEDS_SCHEMA = "midstory.feeds-state/1"


# ------------------------------------------------------------------ small state files


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _feeds_path(home: Path) -> Path:
    return home / "state" / "feeds.json"


def _sources_path(home: Path) -> Path:
    return home / "state" / "sources.json"


def _feeds_time(home: Path, key: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(_read_json(_feeds_path(home)).get(key)))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _set_feeds_time(home: Path, key: str, when: datetime) -> None:
    data = _read_json(_feeds_path(home))
    data["schema"] = FEEDS_SCHEMA
    data[key] = when.isoformat()
    _write_json(_feeds_path(home), data)


def transcripts_folder(home: Path) -> Path | None:
    value = _read_json(_sources_path(home)).get("transcripts_folder")
    return Path(value) if isinstance(value, str) and value else None


def transcripts_app(home: Path) -> str:
    value = _read_json(_sources_path(home)).get("transcripts_app")
    return value if value in transcripts_feed.APPS else "generic"


def _sync_transcripts(home: Home, now: datetime | None = None):
    folder = transcripts_folder(home.path)
    return transcripts_feed.sync_folder(folder, home.path, now=now, app=transcripts_app(home.path), zone=home.config.zone)


# ------------------------------------------------------------------ tick


def _log(home: Path, now: datetime, step: str, exc: BaseException) -> None:
    """One plain line per failed step. Only a Midstory sentence is kept; any other error is named by its type."""
    text = str(exc) if isinstance(exc, MidstoryError) else "an unexpected problem"
    line = " ".join(f"{step} failed: {text} ({type(exc).__name__})".split())
    try:
        (home / "logs").mkdir(parents=True, exist_ok=True)
        with open(home / "logs" / "tick.log", "a", encoding="utf-8") as fh:
            fh.write(f"{now.isoformat()} {line}\n")
    except OSError:
        pass


def _guard(home: Path, now: datetime, step: str, fn: Callable[[], object]) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - one failing step must not stop the others
        _log(home, now, step, exc)


def tick_once(home: Home, now: datetime) -> None:
    """Everything the minute timer does. Never raises."""
    path = home.path
    handlers: dict = {}

    def get_handlers() -> dict:
        nonlocal handlers
        handlers = home.handlers()
        return handlers

    _guard(path, now, "recover", lambda: home.writer().recover())
    _guard(path, now, "handlers", get_handlers)
    _guard(path, now, "expire", lambda: asks.expire(path, handlers=handlers, now=now))
    if (path / "STOP").exists():
        return
    _guard(path, now, "approvals", lambda: approvals.review(path, home.modules, now=now))
    _guard(path, now, "offers", lambda: offers.review(path, home.modules, now))
    _guard(path, now, "transcripts", lambda: _tick_transcripts(home, now))
    _guard(path, now, "calendar", lambda: _tick_calendar(home, now))
    _guard(path, now, "jobs", lambda: _tick_jobs(home, now))
    _guard(path, now, "audio", lambda: _tick_audio(home, now))
    _guard(path, now, "prune", lambda: _tick_prune(home, now))
    _guard(path, now, "alerts", lambda: _tick_alerts(home, now))


def _tick_audio(home: Home, now: datetime) -> None:
    folder = audio_feed.audio_folder(home.path)
    if folder is None:
        return
    settings = audio_feed.read_settings(home.path)
    audio_feed.run(home.path, folder, settings=settings, limit=settings.get("max_files_per_tick", audio_feed.DEFAULT_PER_TICK), now=now)
    _sync_audio_transcripts(home.path, now)


def _sync_audio_transcripts(home: Path, now: datetime | None = None):
    """Carry the audio transcripts into the home through the ordinary transcripts sync."""
    out = audio_feed.output_folder(home)
    return transcripts_feed.sync_folder(out, home, now=now) if out.is_dir() else None


def _tick_transcripts(home: Home, now: datetime) -> None:
    if transcripts_folder(home.path) is not None:
        _sync_transcripts(home, now)


def _tick_calendar(home: Home, now: datetime) -> None:
    if not feed_secrets.read_calendar_urls(home.path):
        return
    last = _feeds_time(home.path, "calendar_refreshed")
    if last is not None and now - last <= CALENDAR_EVERY:
        return
    _set_feeds_time(home.path, "calendar_refreshed", now)  # before, so a slow or failing link is not retried every minute
    for problem in calendar_feed.refresh(home.path, now=now):
        _log(home.path, now, "calendar", MidstoryError(problem))


def _defaults(home: Home) -> dict[str, str]:
    return {j.full_id: j.schedule for m in home.modules.values() for j in m.jobs}


def _tick_jobs(home: Home, now: datetime) -> None:
    adapter = home.adapter()

    def run(full_id: str) -> None:
        run_job(home.path, full_id, modules=home.modules, adapter=adapter, now=now)

    scheduler.tick(home.path, defaults=_defaults(home), run_job=run, now=now)


def _tick_prune(home: Home, now: datetime) -> None:
    last = _feeds_time(home.path, "pruned")
    if last is not None and now - last < timedelta(days=1):
        return
    home.writer().prune(now)
    _set_feeds_time(home.path, "pruned", now)


def _tick_alerts(home: Home, now: datetime) -> None:
    if notify.read_topic_url(home.path) is None:
        return
    summary = status.summary(home.path, job_states(home), now)
    due = status.due_alerts(home.path, status.alerts(summary, now), now)
    for problem in notify.send_alerts(home.path, due):
        _log(home.path, now, "alerts", MidstoryError(problem))


def _tick(args: argparse.Namespace) -> int:
    try:
        home = common.open_home(args.home)
    except MidstoryError as exc:
        print(f"midstory tick: {exc}", file=sys.stderr)
        return 0
    try:
        tick_once(home, datetime.now(timezone.utc))
    except Exception as exc:  # noqa: BLE001 - the timer must never see a failure
        _log(home.path, datetime.now(timezone.utc), "tick", exc)
    return 0


# ------------------------------------------------------------------ schedule


def _scheduler_args(home: Home) -> dict:
    return common.scheduler_args(home.path, scheduler.resolve_backend("auto"))


def _schedule_install(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    backend = scheduler.resolve_backend("auto")
    with_lookout = not args.no_lookout
    written = scheduler.install("auto", lookout=with_lookout, **_scheduler_args(home))
    print("The timer is installed. It runs `midstory tick` every minute.")
    for w in written:
        print(f"  wrote {w}")
    if with_lookout and backend == "cron":
        print(f"cron can't keep the Lookout running, so start it yourself: midstory lookout --home {shlex.quote(str(home.path))}")
    elif with_lookout:
        print("The Lookout now runs in the background and starts again after a restart. To open it: midstory lookout open")
    return 0


def _schedule_uninstall(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    removed = scheduler.uninstall("auto", lookout=True, **_scheduler_args(home))
    print("The timer and the Lookout service are removed." if scheduler.resolve_backend("auto") != "cron" else "The timer is removed.")
    for r in removed:
        print(f"  removed {r}")
    return 0


def _schedule_check(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    problems = scheduler.check("auto", lookout=True, **_scheduler_args(home))
    if not problems:
        print("The timer and the Lookout service are installed and match what Midstory writes.")
        return 0
    for p in problems:
        print(p)
    return 1


def _schedule_show(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    specs = scheduler.load_schedule(home.path, _defaults(home))
    names = {j.full_id: f"{m.name} / {j.id}" for m in home.modules.values() for j in m.jobs}
    now = datetime.now(timezone.utc)
    zone = home.config.zone
    from zoneinfo import ZoneInfo

    if not names:
        print("No module has a job yet.")
    for full_id in sorted(names):
        spec = specs.get(full_id)
        if spec is None:
            print(f"{full_id}: switched off")
            continue
        text = home.modules[full_id.partition(".")[0]]
        sched = next(j.schedule for j in text.jobs if j.full_id == full_id)
        override = _read_override(home.path, full_id)
        nxt = scheduler.next_slot(spec, now, zone).astimezone(ZoneInfo(zone))
        print(f"{full_id}: {override or sched}; next {nxt.strftime('%Y-%m-%d %H:%M')} ({zone})")
    return 0


def _read_override(home: Path, full_id: str) -> str | None:
    """The schedule.toml text for a job, if the person set one."""
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover
        import tomli as tomllib  # type: ignore[no-redef]
    try:
        data = tomllib.loads((home / "schedule.toml").read_text(encoding="utf-8"))
        value = data.get("jobs", {}).get(full_id, {}).get("schedule")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


# ------------------------------------------------------------------ calendar, transcripts, notify


def _calendar_add(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    feed_secrets.add_calendar_url(home.path, sys.stdin.read())
    n = len(feed_secrets.read_calendar_urls(home.path))
    print(f"Saved. You now have {n} calendar link{'' if n == 1 else 's'}. Refresh with: midstory calendar refresh")
    return 0


def _calendar_refresh(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    now = datetime.now(timezone.utc)
    problems = calendar_feed.refresh(home.path, now=now)
    _set_feeds_time(home.path, "calendar_refreshed", now)
    if not problems:
        print("The calendar is up to date.")
        return 0
    for p in problems:
        print(p)
    return 1


def _transcripts_folder(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    folder = Path(args.path).expanduser().resolve()
    if not folder.is_dir():
        raise MidstoryError("That is not a folder; check the path.")
    app = getattr(args, "app", "generic")
    sources = {**_read_json(_sources_path(home.path)), "schema": SOURCES_SCHEMA, "transcripts_folder": str(folder)}
    sources["transcripts_app"] = app
    _write_json(_sources_path(home.path), sources)
    what = "The LokalBot export folder is set" if app == "lokalbot" else "The transcripts folder is set"
    print(f"{what}. Copy them in now with: midstory transcripts sync")
    return 0


def _transcripts_sync(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    folder = transcripts_folder(home.path)
    if folder is None:
        raise MidstoryError("No transcripts folder is set; set one with: midstory transcripts folder PATH")
    r = _sync_transcripts(home)
    print(f"Transcripts: {len(r.new)} new, {len(r.changed)} changed, {len(r.unchanged)} unchanged, {len(r.skipped)} skipped.")
    for name, reason in r.skipped:
        print(f"  skipped {name}: {reason}")
    for note in r.notes:
        print(f"  {note}")
    return 0


def _transcripts_audio(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    folder = Path(args.path).expanduser().resolve()
    if not folder.is_dir():
        raise MidstoryError("That is not a folder; check the path.")
    _write_json(_sources_path(home.path), {**_read_json(_sources_path(home.path)), "schema": SOURCES_SCHEMA, "audio_folder": str(folder)})
    print("The audio folder is set. Recordings in it are transcribed on this computer, never sent anywhere and never changed.")
    print("Do it now with: midstory transcripts audio-run")
    return 0


def _transcripts_audio_run(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    folder = audio_feed.audio_folder(home.path)
    if folder is None:
        raise MidstoryError("No audio folder is set; set one with: midstory transcripts audio PATH")
    r = audio_feed.run(home.path, folder, settings=audio_feed.read_settings(home.path))
    for line in r.lines:
        print(line)
    for note in r.notes:
        print(note)
    if not r.lines and not r.notes:
        print("No audio files are waiting.")
    _sync_audio_transcripts(home.path)
    return 0


def _notify_set(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    notify.save_topic_url(home.path, sys.stdin.read())
    print("Saved. Midstory will send alerts to that topic.")
    return 0


# ------------------------------------------------------------------ lookout


def _lookout_address(args: argparse.Namespace, home) -> tuple[str, int, tuple[str, ...]]:
    host = args.host if args.host is not None else home.config.lookout_host
    port = args.port if args.port is not None else home.config.lookout_port
    allowed = tuple(args.allow_host) if getattr(args, "allow_host", None) else home.config.lookout_allowed_hosts
    return host, port, allowed


def _print_pairing_links(home_path, host: str, port: int, allowed: tuple[str, ...]) -> None:
    code = pairing.new_code(home_path)
    shown = f"[{host}]" if ":" in host else host
    print(f"To pair a device, open this link on it within 10 minutes (it works once):\n  http://{shown}:{port}/pair/{code}", flush=True)
    if allowed:
        print(f"From your phone over Tailscale, use your own address instead:\n  https://{allowed[0]}/pair/{code}", flush=True)


def _lookout(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    ctx = lookout_server.LookoutContext(
        handlers=home.handlers,
        jobs=lambda: job_states(home),
        writer=home.writer,
        now=lambda: datetime.now(timezone.utc),
    )
    host, port, allowed = _lookout_address(args, home)
    shown = f"[{host}]" if ":" in host else host
    server = lookout_server.make_server(home.path, ctx, host, port, allowed)
    port = server.server_address[1]
    print(f"The Lookout is running at http://{shown}:{port}/ (stop it with Ctrl-C).", flush=True)
    print("Only paired devices can use it.", flush=True)
    _print_pairing_links(home.path, host, port, allowed)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _lookout_pair(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    host, port, allowed = _lookout_address(args, home)
    _print_pairing_links(home.path, host, port, allowed)
    return 0


def _lookout_is_up(host: str, port: int) -> bool:
    """True when something is listening where the Lookout should be. A plain connect; nothing is sent."""
    import socket

    target = "::1" if host in ("::", "::1") else "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((target, port), timeout=1):
            return True
    except OSError:
        return False


def _lookout_open(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    host, port, _allowed = _lookout_address(args, home)
    code = pairing.new_code(home.path)
    shown = f"[{host}]" if ":" in host else host
    if host in ("0.0.0.0", "::", ""):
        shown = "127.0.0.1"
    url = f"http://{shown}:{port}/pair/{code}"
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        result = subprocess.run([opener, url], check=False, capture_output=True)
        opened = result.returncode == 0
    except OSError:
        opened = False
    if not opened:
        print(f"Couldn't open a browser. Open this link yourself within 10 minutes (it works once):\n  {url}")
    else:
        print("Opened the pairing page in your browser. Press Pair this device there; the link works once, for 10 minutes.")
    if not _lookout_is_up(host, port):
        print(f"The Lookout doesn't seem to be running. Start it with: midstory schedule install --home {shlex.quote(str(home.path))}"
              f"\n(or, to run it just for now: midstory lookout --home {shlex.quote(str(home.path))})")
    return 0 if opened else 1


def _lookout_devices(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    devices = pairing.list_devices(home.path)
    if not devices:
        print("No device is paired. Run: midstory lookout pair")
        return 0
    for d in devices:
        print(f"{d['id']}  {d['label']}  paired {d['paired']}  last seen {d['last_seen']}")
    return 0


def _lookout_forget(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    label = pairing.forget(home.path, args.id)
    print(f"Unpaired {label or 'that device'}. It can no longer open the Lookout.")
    return 0


# ------------------------------------------------------------------ registration


def register(subparsers) -> None:
    hp = home_parent

    p = subparsers.add_parser("tick", help="run what is due now (the timers call this every minute)", parents=[hp()])
    p.set_defaults(func=_tick)

    p = subparsers.add_parser("schedule", help="show or install the job timers", parents=[hp()])
    sub = p.add_subparsers(dest="schedule_command", metavar="action", required=True)
    for name, fn, text in (
        ("install", _schedule_install, "install the one-minute timer and the Lookout background service"),
        ("uninstall", _schedule_uninstall, "remove the timer"),
        ("check", _schedule_check, "check the timer is installed and current"),
        ("show", _schedule_show, "list each job, its schedule and its next time"),
    ):
        s = sub.add_parser(name, help=text, parents=[hp()])
        if name == "install":
            s.add_argument("--no-lookout", action="store_true", help="install only the timer, not the Lookout background service")
        s.set_defaults(func=fn)

    p = subparsers.add_parser("calendar", help="add a private calendar link or refresh the calendar", parents=[hp()])
    sub = p.add_subparsers(dest="calendar_command", metavar="action", required=True)
    s = sub.add_parser("add", help="add a calendar link, read from standard input", parents=[hp()])
    s.set_defaults(func=_calendar_add)
    s = sub.add_parser("refresh", help="fetch the calendar now", parents=[hp()])
    s.set_defaults(func=_calendar_refresh)

    p = subparsers.add_parser("transcripts", help="choose the transcripts folder or sync it now", parents=[hp()])
    sub = p.add_subparsers(dest="transcripts_command", metavar="action", required=True)
    s = sub.add_parser("folder", help="set the transcripts folder", parents=[hp()])
    s.add_argument("path")
    s.add_argument("--app", choices=sorted(transcripts_feed.APPS), default="generic", help="which app wrote the files (default: generic)")
    s.set_defaults(func=_transcripts_folder)
    s = sub.add_parser("sync", help="copy new transcripts in now", parents=[hp()])
    s.set_defaults(func=_transcripts_sync)

    s = sub.add_parser("audio", help="set the folder where you drop audio recordings to be transcribed here", parents=[hp()])
    s.add_argument("path")
    s.set_defaults(func=_transcripts_audio)
    s = sub.add_parser("audio-run", help="transcribe the recordings in the audio folder now", parents=[hp()])
    s.set_defaults(func=_transcripts_audio_run)

    p = subparsers.add_parser("notify", help="set the phone notification topic", parents=[hp()])
    sub = p.add_subparsers(dest="notify_command", metavar="action", required=True)
    s = sub.add_parser("set", help="save the ntfy topic address, read from standard input", parents=[hp()])
    s.set_defaults(func=_notify_set)

    p = subparsers.add_parser("lookout", help="start the Lookout, the phone app", parents=[hp()])
    p.add_argument("--host", default=None, help="address to listen on (default: [lookout] host in config.toml, else 127.0.0.1)")
    p.add_argument("--port", type=int, default=None, help="port (default: [lookout] port in config.toml, else 8765)")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="a host name the Lookout may answer to (repeatable)")
    p.set_defaults(func=_lookout)
    sub = p.add_subparsers(dest="lookout_command", metavar="action", required=False)
    s = sub.add_parser("pair", help="print a fresh one-time link to pair another device", parents=[hp()])
    s.add_argument("--host", default=None, help="address the Lookout listens on (default: from config.toml)")
    s.add_argument("--port", type=int, default=None, help="port the Lookout listens on (default: from config.toml)")
    s.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="your Tailscale host name (repeatable)")
    s.set_defaults(func=_lookout_pair)
    s = sub.add_parser("open", help="open a fresh pairing link in your browser (to use the Lookout as a desktop app)", parents=[hp()])
    s.add_argument("--host", default=None, help="address the Lookout listens on (default: from config.toml)")
    s.add_argument("--port", type=int, default=None, help="port the Lookout listens on (default: from config.toml)")
    s.set_defaults(func=_lookout_open)
    s = sub.add_parser("devices", help="list paired devices", parents=[hp()])
    s.set_defaults(func=_lookout_devices)
    s = sub.add_parser("forget", help="unpair a device", parents=[hp()])
    s.add_argument("id", help="the device id shown by `midstory lookout devices`")
    s.set_defaults(func=_lookout_forget)
