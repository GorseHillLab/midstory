"""Commands that run in the background or set up what feeds them: tick, schedule, calendar, transcripts, lookout, notify."""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import shlex
import signal
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable

from midstory import actions, approvals, asks, itemnotes, notify, offers, retention, scheduler, setup_actions, status, tailscale_setup, voice
from midstory.cli import common, home_parent
from midstory.cli import wispr as wispr_cli
from midstory.cli.common import Home
from midstory.cli.jobs import job_states
from midstory.errors import MidstoryError
from midstory.feeds import audio as audio_feed
from midstory.feeds import calendar as calendar_feed
from midstory.feeds import secrets as feed_secrets
from midstory.feeds import transcripts as transcripts_feed
from midstory.lookout import firstrun, pairing
from midstory.lookout import server as lookout_server
from midstory.runner import run_job
from midstory.storage.fsio import write_atomic

CALENDAR_EVERY = timedelta(minutes=30)


# ------------------------------------------------------------------ small state files


_read_json = setup_actions.read_json
_write_json = setup_actions.write_json
_feeds_path = setup_actions.feeds_path
_sources_path = setup_actions.sources_path
_feeds_time = setup_actions.feeds_time
_set_feeds_time = setup_actions.set_feeds_time
transcripts_folder = setup_actions.transcripts_folder
transcripts_app = setup_actions.transcripts_app
SOURCES_SCHEMA = setup_actions.SOURCES_SCHEMA
FEEDS_SCHEMA = setup_actions.FEEDS_SCHEMA


def _sync_transcripts(home: Home, now: datetime | None = None):
    return setup_actions.sync_transcripts(home, now)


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


class _Updated(MidstoryError):
    """The installed version changed while this run was going (`state/runtime-version`)."""


def _guard(home: Path, now: datetime, step: str, fn: Callable[[], object], started: str | None = "") -> None:
    if started is not None and step != "heartbeat" and scheduler.runtime_is_stale(home, started):  # checked between steps; the step in hand has finished
        raise _Updated("Midstory was updated; this run stops here and the next one uses the new version")
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - one failing step must not stop the others
        _log(home, now, step, exc)


HEARTBEAT = "tick.heartbeat"


def heartbeat_path(home: Path) -> Path:
    return Path(home) / "state" / HEARTBEAT


def _heartbeat(home: Path, now: datetime) -> None:
    """Say the timer is alive: the UTC time in `state/tick.heartbeat`. Its age is what readers look at."""
    path = heartbeat_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, (now.astimezone(timezone.utc).isoformat() + "\n").encode(), 0o600)


def tick_once(home: Home, now: datetime, watch_stamp: bool = True) -> None:
    """Everything the minute timer does, then a heartbeat even when nothing was due. Never raises. Only a run a service started
    (`--service`) stops part-way when the version stamp changes; `watch_stamp=False` never does."""
    if watch_stamp:  # a service tick: if the app was updated in place and nobody opened it, move the stamp to this code
        def note(line: str) -> None:
            try:
                (home.path / "logs").mkdir(parents=True, exist_ok=True)
                with open(home.path / "logs" / "tick.log", "a", encoding="utf-8") as fh:
                    fh.write(f"{now.isoformat()} {line}\n")
            except OSError:
                pass

        try:
            scheduler.refresh_stamp(home.path, note)
        except Exception:  # noqa: BLE001 - never let this stop the tick
            note("the version stamp could not be checked")
    started = scheduler.read_stamp(home.path) if watch_stamp else None  # what the stamp said when this run began; a different one later means an update
    try:
        _tick_steps(home, now, started)
    except _Updated as exc:
        try:
            (home.path / "logs").mkdir(parents=True, exist_ok=True)
            with open(home.path / "logs" / "tick.log", "a", encoding="utf-8") as fh:
                fh.write(f"{now.isoformat()} {exc}\n")
        except OSError:
            pass
    finally:
        _guard(home.path, now, "heartbeat", lambda: _heartbeat(home.path, now))


def _recover(home: Home, now: datetime) -> None:
    """Roll back any crashed write, and raise one card per run that left notes as the person had them."""
    for run_id in home.writer().recover():
        titles = actions._left_as_found(home.path, run_id)
        if not titles:
            continue
        asks.add_card(
            home.path,
            module="midstory",
            title="Some notes were left as you edited them"[:79],
            body=(
                "Midstory stopped part-way through a change (the computer may have shut down) and put it back, "
                "except for notes you had edited meanwhile. Those still hold Midstory's text next to yours: "
                + titles
                + ". The change can still be undone from the history; it will ask you to confirm because of your edits."
            ),
            dedupe_key=f"recovered:{run_id}",
            now=now,
        )


def _tick_steps(home: Home, now: datetime, started: str | None = "") -> None:
    path = home.path

    def guard(p: Path, n: datetime, step: str, fn: Callable[[], object]) -> None:
        _guard(p, n, step, fn, started)
    handlers: dict = {}

    def get_handlers() -> dict:
        nonlocal handlers
        handlers = home.handlers()
        return handlers

    guard(path, now, "recover", lambda: _recover(home, now))
    guard(path, now, "handlers", get_handlers)
    guard(path, now, "expire", lambda: asks.expire(path, handlers=handlers, now=now))
    guard(path, now, "requests", lambda: itemnotes.expire_requests(path, now))
    if (path / "STOP").exists():
        return
    guard(path, now, "voice", lambda: _tick_voice(home, now))
    guard(path, now, "approvals", lambda: approvals.review(path, home.modules, now=now, models=home.config.models))
    guard(path, now, "offers", lambda: offers.review(path, home.modules, now))
    guard(path, now, "transcripts", lambda: _tick_transcripts(home, now))
    guard(path, now, "calendar", lambda: _tick_calendar(home, now))
    guard(path, now, "jobs", lambda: _tick_jobs(home, now))
    guard(path, now, "audio", lambda: _tick_audio(home, now))
    guard(path, now, "prune", lambda: _tick_prune(home, now))
    guard(path, now, "alerts", lambda: _tick_alerts(home, now))
    guard(path, now, "wispr", lambda: _tick_wispr(home, now))


def _tick_voice(home: Home, now: datetime) -> None:
    """The voice step, for any note the Lookout's own start of it missed (it was restarting, or the process failed). Under STOP the
    tick never gets here; the step checks STOP itself as well."""
    voice.process(home.path, home.writer(), now, stop_early=voice.stamp_guard(home.path))


def _tick_wispr(home: Home, now: datetime) -> None:
    """Fetch from Wispr Flow if it is set up and due (the last step, so jobs, prune and alerts go first). See cli/wispr.py."""
    wispr_cli.tick(home, now)


def _tick_audio(home: Home, now: datetime) -> None:
    folder = audio_feed.audio_folder(home.path)
    if folder is None:
        return
    settings = audio_feed.read_settings(home.path)
    audio_feed.run(home.path, folder, settings=settings, limit=settings.get("max_files_per_tick", audio_feed.DEFAULT_PER_TICK), now=now)
    _sync_audio_transcripts(home.path, now)


def _sync_audio_transcripts(home: Path, now: datetime | None = None):
    return setup_actions.sync_audio_transcripts(home, now)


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
    retention.prune_text(home.path, now)
    _set_feeds_time(home.path, "pruned", now)


def _iphone_paired(home: Path) -> bool:
    try:
        return any(d["kind"] == "app" and d["platform"] == "iphone" for d in pairing.list_devices(home))
    except Exception:  # noqa: BLE001 - a bad devices file must not stop the alerts
        return False


def _tick_alerts(home: Home, now: datetime) -> None:
    if notify.read_topic_url(home.path) is None:
        return
    summary = status.summary(home.path, job_states(home), now)
    due = status.due_alerts(home.path, status.alerts(summary, now), now)
    # No link holds a host name (it would carry the Tailscale machine name to the ntfy server). The app's own `midstory://` link
    # is sent only when an iPhone app is paired; otherwise a tap would go nowhere, and there is no `Click` link at all.
    links: dict = {}
    if _iphone_paired(home.path):
        blocking = [a for a in asks.list_open(home.path, now) if a.blocks]
        links = {"app_links": True, "ask_id": blocking[0].id if blocking else None}
    for problem in notify.send_alerts(home.path, due, private=home.config.notify_private, **links):
        _log(home.path, now, "alerts", MidstoryError(problem))


# ------------------------------------------------------------------ voice notes


def _voice_process(args: argparse.Namespace) -> int:
    """Transcribe and apply the waiting voice notes now (what the Lookout starts after an upload, and what the tick backs up)."""
    home = common.open_home(args.home)
    now = datetime.now(timezone.utc)
    for line in voice.process(home.path, home.writer(), now, stop_early=voice.stamp_guard(home.path)):
        print(line)
    return 0


def _voice_list(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    notes = voice.list_notes(home.path)
    if not notes:
        print("No voice notes.")
    for n in notes:
        print(f"{n['id']}  {n.get('state', '?'):<12} {n['target']['kind']:<9} {n['intent']:<7} {n.get('received', '')}")
    return 0


def _voice_show(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    note = voice.load_note(home.path, args.id) if _is_voice_id(args.id) else None
    if note is None:
        print("There is no voice note with that id; list them with: midstory voice list", file=sys.stderr)
        return 1
    shown = voice.public(note)
    target = note["target"]
    shown["target"] = f"{target['kind']} {target.get('item') or target.get('id')}"
    for key, value in shown.items():
        print(f"{key}: {value}")
    return 0


def _is_voice_id(value: str) -> bool:
    from midstory.ids import is_id

    return is_id(value)


def _voice_act(action: str):
    def run(args: argparse.Namespace) -> int:
        from midstory.errors import Refused

        home = common.open_home(args.home)
        now = datetime.now(timezone.utc)
        try:
            if not _is_voice_id(args.id):
                raise Refused("That is not a voice note id; list them with: midstory voice list")
            if action == "retry":
                voice.retry(home.path, args.id, now)
                print("Put back to be transcribed; run: midstory voice process")
            elif action == "discard":
                voice.discard(home.path, args.id, now)
                print("Discarded.")
            else:
                run_id = voice.to_today(home.path, home.writer(), args.id, now)
                print(f"Added to today's note. Run {run_id}.")
                print(f"Undo it with: midstory undo {run_id}")
        except (Refused, voice.VoiceError) as exc:
            print(f"midstory voice {action}: {exc}", file=sys.stderr)
            return 1
        return 0

    return run


def _tick(args: argparse.Namespace) -> int:
    try:
        home = common.open_home(args.home)
    except MidstoryError as exc:
        print(f"midstory tick: {exc}", file=sys.stderr)
        return 0
    try:
        tick_once(home, datetime.now(timezone.utc), watch_stamp=bool(getattr(args, "service", False)))
    except Exception as exc:  # noqa: BLE001 - the timer must never see a failure
        _log(home.path, datetime.now(timezone.utc), "tick", exc)
    return 0


# ------------------------------------------------------------------ schedule


def _scheduler_args(home: Home) -> dict:
    return common.scheduler_args(home.path, scheduler.resolve_backend("auto"))


def _schedule_install(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    with_lookout = not args.no_lookout
    if args.dry_run:
        scheduler.refuse_other_owner(home.path, _scheduler_args(home)["command"], args.take_over)
        backend, where, commands = scheduler.describe_install("auto", lookout=with_lookout, **_scheduler_args(home))
        print(f"Dry run: nothing is written and nothing is run. With the {backend} scheduler, `midstory schedule install` would "
              "write these:")
        for place, content in where:
            print(f"\n--- {place}")
            print(content.rstrip("\n"))
        print("\nand then run these commands, in this order:")
        for c in commands:
            print("  " + " ".join(shlex.quote(a) for a in c))
        print(f"\nIt would also record what it installed in {scheduler.service_path(home.path)} and stamp the version in "
              f"{scheduler.stamp_path(home.path)}.")
        print("\nTo do it for real, run the same command without --dry-run.")
        return 0
    backend, written = setup_actions.schedule_install(home, with_lookout, take_over=args.take_over)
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
    backend, removed = setup_actions.schedule_uninstall(home)
    print("The timer and the Lookout service are removed." if backend != "cron" else "The timer is removed.")
    for r in removed:
        print(f"  removed {r}")
    return 0


def _schedule_restart(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    backend, done = setup_actions.schedule_restart(home)
    if not done:
        print("Nothing to restart: cron starts a fresh `midstory tick` every minute, and has no Lookout service.")
        return 0
    print("Restarted the timer and the Lookout service.")
    return 0


def _schedule_check(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    problems = setup_actions.schedule_check(home, paths=not getattr(args, "plain", False))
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
    n = setup_actions.calendar_add(home.path, sys.stdin.read())
    print(f"Saved. You now have {n} calendar link{'' if n == 1 else 's'}. Refresh with: midstory calendar refresh")
    return 0


def _calendar_refresh(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    problems = setup_actions.calendar_refresh(home.path, datetime.now(timezone.utc))
    if not problems:
        print("The calendar is up to date.")
        return 0
    for p in problems:
        print(p)
    return 1


def _calendar_remove(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    removed = setup_actions.calendar_remove_all(home.path)
    print("Every saved calendar link is removed." if removed else "No calendar link was saved.")
    return 0


def _transcripts_folder(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    app = getattr(args, "app", "generic")
    setup_actions.transcripts_set_folder(home.path, args.path, app)
    what = "The LokalBot export folder is set" if app == "lokalbot" else "The transcripts folder is set"
    print(f"{what}. Copy them in now with: midstory transcripts sync")
    return 0


def _transcripts_sync(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    r = setup_actions.transcripts_sync(home)
    print(f"Transcripts: {len(r.new)} new, {len(r.changed)} changed, {len(r.unchanged)} unchanged, {len(r.skipped)} skipped.")
    for name, reason in r.skipped:
        print(f"  skipped {name}: {reason}")
    for note in r.notes:
        print(f"  {note}")
    return 0


def _transcripts_audio(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    setup_actions.audio_set_folder(home.path, args.path)
    print("The audio folder is set. Recordings in it are transcribed on this computer, never sent anywhere and never changed.")
    print("Do it now with: midstory transcripts audio-run")
    return 0


def _transcripts_audio_run(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    lines, notes, ok = setup_actions.audio_run(home.path)
    for line in lines:
        print(line)
    for note in notes:
        print(note)
    if not lines and not notes:
        print("No audio files are waiting.")
    return 0 if ok else 1  # no speech-to-text program: a script must see that nothing could be transcribed


def _notify_show(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    if home.config.notify_private:
        print("Private notifications are on: a push says only \"N questions waiting\" or \"Midstory needs a look\", "
              "with no link to your Lookout (a link would tell the ntfy server your machine's name); open the Lookout yourself.")
        print("To see titles and details in the push, set private = false under [notify] in config.toml.")
    else:
        print("Private notifications are off: a push carries the title and details of what needs you (they pass through the ntfy server).")
        print("To send only \"N questions waiting\", set private = true under [notify] in config.toml (add the [notify] line if it is missing).")
    try:
        saved = notify.read_topic_url(home.path) is not None
    except MidstoryError:
        saved = True
    print("A topic is saved." if saved else "No topic is saved yet; run `midstory notify set` and give the ntfy address on standard input.")
    return 0


def _notify_set(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    setup_actions.notify_set(home.path, sys.stdin.read())
    print("Saved. Midstory will send alerts to that topic.")
    return 0


def _notify_remove(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    removed = setup_actions.notify_remove(home.path)
    print("The phone notification topic is removed." if removed else "No notification topic was saved.")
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


def _lookout_context(home: Home) -> lookout_server.LookoutContext:
    return lookout_server.LookoutContext(
        # Opened fresh for every answer, so an answer is checked against the module as it is when approved, not as it was
        # when the Lookout started (CONTRACTS.md section 5).
        handlers=lambda: common.open_home(home.path).handlers(),
        jobs=lambda: job_states(home),
        writer=home.writer,
        now=lambda: datetime.now(timezone.utc),
    )


def _lookout(args: argparse.Namespace) -> int:
    if getattr(args, "service", False) and hasattr(signal, "SIGUSR1"):
        # `kill -USR1 <pid>` writes every thread's stack to the service's log and the Lookout carries on, so one that
        # hangs can show where (check-bundle.sh sends it before giving up on a Lookout that never answers). Skipped when
        # stderr is not a real file (a test running the command in-process).
        try:
            faulthandler.register(signal.SIGUSR1, all_threads=True)
        except (OSError, ValueError, RuntimeError, AttributeError):  # io.UnsupportedOperation is both OSError and ValueError
            pass
    home = common.open_home(args.home)
    ctx = _lookout_context(home)
    host, port, allowed = _lookout_address(args, home)
    shown = f"[{host}]" if ":" in host else host
    server = lookout_server.make_server(home.path, ctx, host, port, allowed)
    server.watch_stamp = bool(getattr(args, "service", False))  # only the service's Lookout restarts itself after an update
    port = server.server_address[1]
    print(f"The Lookout is running at http://{shown}:{port}/ (stop it with Ctrl-C).", flush=True)
    print("Only paired devices can use it.", flush=True)
    if getattr(args, "service", False):  # the service's output goes to logs/lookout.log: no live link or code in a log
        print("To pair a device, use Pair a phone... in the Midstory app, or run `midstory lookout pair`.", flush=True)
    else:
        _print_pairing_links(home.path, host, port, allowed)
    lookout_server.run_until_stopped(server)
    return 0


def _lookout_pair(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    host, port, allowed = _lookout_address(args, home)
    if args.revoke:  # the caller (the Mac app, when the QR view closes) spends a code nobody used
        gone = pairing.revoke_code(home.path, args.revoke)
        if args.json:
            print(json.dumps({"revoked": gone}))
        else:
            print("That pairing code can no longer be used." if gone else "No open pairing code matches that.")
        return 0
    if args.json:
        now = datetime.now(timezone.utc)
        ttl = pairing.CODE_TTL if args.ttl is None else timedelta(seconds=args.ttl)
        code = pairing.new_code(home.path, now, ttl, args.kind)
        shown = f"[{host}]" if ":" in host else host
        base = f"https://{allowed[0]}" if allowed else f"http://{shown}:{port}"
        print(json.dumps({
            "link": f"{base}/pair/{code}", "code": code, "base_url": base, "kind": args.kind,
            "expires_at": (now + ttl).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }))
        return 0
    _print_pairing_links(home.path, host, port, allowed)
    return 0


def _lookout_tailscale(args: argparse.Namespace) -> int:
    """Put the Lookout on the tailnet: `tailscale serve` (never funnel) and the name in allowed_hosts. See tailscale_setup.py."""
    home = common.open_home(args.home)

    def restart() -> bool:
        if scheduler.read_service(home.path) is None:  # no service installed: nothing to restart
            return False
        return bool(setup_actions.lookout_restart(home))  # only the Lookout: a timer restart would kill a running job

    result = tailscale_setup.setup(home.path, home.config.lookout_port, restart=restart, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result.as_json()))
    else:
        print(result.message)
        if result.link:
            print(f"  {result.link}")
        for line in result.would:
            print(f"  would {line}")
    return 0 if result.status == "ok" else 1


def _lookout_is_up(host: str, port: int) -> bool:
    """True when something is listening where the Lookout should be. A plain connect; nothing is sent."""
    import socket

    target = "::1" if host in ("::", "::1") else "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((target, port), timeout=1):
            return True
    except OSError:
        return False


_LAUNCH_PAGES: list[Path] = []


def _forget_launch_pages() -> None:
    """Remove the forwarding pages `_open_in_browser` wrote (and their private folders)."""
    while _LAUNCH_PAGES:
        page = _LAUNCH_PAGES.pop()
        try:
            page.unlink(missing_ok=True)
            page.parent.rmdir()
        except OSError:
            pass


def _open_in_browser(url: str) -> bool:
    """Open a link without putting it on a command line, where other users of this computer could read it (`ps`).

    The browser is given a mode-600 file, in a private (700) temporary folder, that forwards to the link.
    """
    import html
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="midstory-open-"))  # mkdtemp makes it 700
    page = folder / "open.html"
    safe = html.escape(url, quote=True)
    body = ('<!doctype html><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0;url={safe}"><title>Opening Midstory</title>'
            f'<p>Opening Midstory. If nothing happens, <a href="{safe}">press here</a>.</p>\n')
    try:
        fd = os.open(page, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
    except OSError:
        try:
            page.unlink(missing_ok=True)
            folder.rmdir()
        except OSError:
            pass
        return False
    _LAUNCH_PAGES.append(page)
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        ok = subprocess.run([opener, str(page)], check=False, capture_output=True).returncode == 0
    except OSError:
        ok = False
    if not ok:
        _forget_launch_pages()
    return ok


def _lookout_open(args: argparse.Namespace) -> int:
    try:
        home = common.open_home(args.home)
    except common.NoHome:
        print("There is no Midstory home yet, so first-time setup opens instead.")
        return _first_run(scheduler.resolve_home(args.home))
    host, port, _allowed = _lookout_address(args, home)
    if not _lookout_is_up(host, port):  # check first: no dead page, no pairing code
        quoted = shlex.quote(str(home.path))
        print("The Lookout isn't running, so there is nothing to open yet. Start it with: "
              f"midstory schedule install --home {quoted}"
              f"\n(or, to run it just for now: midstory lookout --home {quoted}). Then run `midstory lookout open` again.")
        return 1
    code = pairing.new_code(home.path)
    shown = f"[{host}]" if ":" in host else host
    if host in ("0.0.0.0", "::", ""):
        shown = "127.0.0.1"
    url = f"http://{shown}:{port}/pair/{code}"
    opened = _open_in_browser(url)
    if not opened:
        print(f"Couldn't open a browser. Open this link yourself within 10 minutes (it works once):\n  {url}")
    else:
        print("Opened the pairing page in your browser. Press Pair this device there; the link works once, for 10 minutes.")
    return 0 if opened else 1


def _first_run(home_path: Path, port: int = 0, app: bool = False) -> int:
    """Set Midstory up from the browser: a setup-only server on 127.0.0.1 and a one-time link, then the normal Lookout.
    With `app` (the Mac app shows the page itself) no browser is opened and stdout holds one JSON line, the link and the port;
    everything else goes to stderr."""
    server = firstrun.make_setup_server(home_path, port)
    url = f"http://127.0.0.1:{server.server_address[1]}/setup/{server.new_code()}"
    out = sys.stderr if app else sys.stdout
    try:
        if app:
            print(json.dumps({"link": url, "port": server.server_address[1]}), flush=True)
        elif _open_in_browser(url):
            print("Opened the setup page in your browser. Press Start setting up there; the link works once, for 10 minutes.", flush=True)
        else:
            print(f"Couldn't open a browser. Open this link yourself within 10 minutes (it works once):\n  {url}", flush=True)
        print("Setup runs only on this computer. Press Ctrl-C to stop.", file=out, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 1
        made = server.handover
        if made is None:
            return 1
        home = common.open_home(made)
        real = lookout_server.make_server(made, _lookout_context(home), "127.0.0.1", server.server_address[1], (), sock=server.socket)
    except BaseException:
        server.server_close()
        raise
    finally:
        _forget_launch_pages()
    print(f"Your Midstory home is ready: {made}", file=out, flush=True)
    print(f"The Lookout is running at http://127.0.0.1:{real.server_address[1]}/ (stop it with Ctrl-C). This browser is paired.", file=out, flush=True)
    print("On the Setup page, install the timers so Midstory keeps running without a terminal.", file=out, flush=True)
    try:
        real.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        real.server_close()
    return 0


def _setup(args: argparse.Namespace) -> int:
    home_path = scheduler.resolve_home(args.home)
    if (home_path / "config.toml").is_file():
        if args.app:
            print("There is already a Midstory home here, so there is no first-run setup to show.", file=sys.stderr)
            return 1
        print(f"There is already a Midstory home at {home_path}; opening the Lookout instead.")
        return _lookout_open(args)
    if args.app:
        return _first_run(home_path, args.port or 0, app=True)
    return _first_run(home_path, args.port or 0)


def _lookout_devices(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    devices = pairing.list_devices(home.path)
    if args.json:
        print(json.dumps(devices, indent=2))
        return 0
    if not devices:
        print("No device is paired. Run: midstory lookout pair")
        return 0
    for d in (d for d in devices if not d.get("parent")):
        print(f"{d['id']}  {d['label']}  paired {d['paired']}  last seen {d['last_seen']}")
        for c in (c for c in devices if c.get("parent") == d["id"]):  # a page child sits under its app
            print(f"    {c['id']}  {c['label']}  signed in {c['paired']}  last seen {c['last_seen']}")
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
    p.add_argument("--service", action="store_true", help=argparse.SUPPRESS)  # set by the units `schedule install` writes
    p.set_defaults(func=_tick)

    p = subparsers.add_parser("schedule", help="show or install the job timers", parents=[hp()])
    sub = p.add_subparsers(dest="schedule_command", metavar="action", required=True)
    for name, fn, text in (
        ("install", _schedule_install, "install the one-minute timer and the Lookout background service"),
        ("uninstall", _schedule_uninstall, "remove the timer and the Lookout background service"),
        ("restart", _schedule_restart, "restart the timer and the Lookout service (after an update)"),
        ("check", _schedule_check, "check the timer is installed and current"),
        ("show", _schedule_show, "list each job, its schedule and its next time"),
    ):
        s = sub.add_parser(name, help=text, parents=[hp()])
        if name == "check":
            s.add_argument("--plain", action="store_true", help="say what is wrong in plain words, with no file paths (what the Mac app shows)")
        if name == "install":
            s.add_argument("--no-lookout", action="store_true", help="install only the timer, not the Lookout background service")
            s.add_argument("--take-over", action="store_true", help="replace timers that the Mac app (or another install) set up for this home")
            s.add_argument("--dry-run", action="store_true", help="print the files and commands it would use, and change nothing")
        s.set_defaults(func=fn)

    p = subparsers.add_parser("calendar", help="add a private calendar link or refresh the calendar", parents=[hp()])
    sub = p.add_subparsers(dest="calendar_command", metavar="action", required=True)
    s = sub.add_parser("add", help="add a calendar link, read from standard input", parents=[hp()])
    s.set_defaults(func=_calendar_add)
    s = sub.add_parser("refresh", help="fetch the calendar now", parents=[hp()])
    s.set_defaults(func=_calendar_refresh)
    s = sub.add_parser("remove", help="forget every saved calendar link", parents=[hp()])
    s.set_defaults(func=_calendar_remove)

    p = subparsers.add_parser("transcripts", help="choose the transcripts folder or sync it now", parents=[hp()])
    sub = p.add_subparsers(dest="transcripts_command", metavar="action", required=True)
    s = sub.add_parser("folder", help="set the transcripts folder", parents=[hp()])
    s.add_argument("path")
    s.add_argument("--app", choices=sorted(transcripts_feed.APPS), default="generic", help="which app wrote the files (default: generic)")
    s.set_defaults(func=_transcripts_folder)
    s = sub.add_parser("sync", help="copy new transcripts in now", parents=[hp()])
    s.set_defaults(func=_transcripts_sync)

    s = sub.add_parser("wispr", help="fetch your meetings from Wispr Flow's notetaker", parents=[hp()])
    wispr_cli.register(s, hp)

    s = sub.add_parser("audio", help="set the folder where you drop audio recordings to be transcribed here", parents=[hp()])
    s.add_argument("path")
    s.set_defaults(func=_transcripts_audio)
    s = sub.add_parser("audio-run", help="transcribe the recordings in the audio folder now", parents=[hp()])
    s.set_defaults(func=_transcripts_audio_run)

    p = subparsers.add_parser(
        "voice", help="voice notes tied to an item: process, list, show, retry, to-today, discard", parents=[hp()],
        description="Voice notes from a paired app. Each is transcribed on this computer; a detail is added at once (and can be undone).",
    )
    sub = p.add_subparsers(dest="voice_command", metavar="action", required=True)
    for name, fn, text in (
        ("process", _voice_process, "transcribe and apply the waiting voice notes now"),
        ("list", _voice_list, "list the voice notes and their states"),
    ):
        s = sub.add_parser(name, help=text, parents=[hp()])
        s.set_defaults(func=fn)
    for name, fn, text in (
        ("show", _voice_show, "show one voice note's state and transcript"),
        ("retry", _voice_act("retry"), "try a failed voice note again"),
        ("to-today", _voice_act("to-today"), "add a held voice note to today's daily note instead"),
        ("discard", _voice_act("discard"), "drop a held voice note"),
    ):
        s = sub.add_parser(name, help=text, parents=[hp()])
        s.add_argument("id", metavar="ID")
        s.set_defaults(func=fn)

    p = subparsers.add_parser("notify", help="set the phone notification topic", parents=[hp()])
    sub = p.add_subparsers(dest="notify_command", metavar="action", required=False)
    p.set_defaults(func=_notify_show)
    s = sub.add_parser("set", help="save the ntfy topic address, read from standard input", parents=[hp()])
    s.set_defaults(func=_notify_set)
    s = sub.add_parser("remove", help="forget the saved ntfy topic address", parents=[hp()])
    s.set_defaults(func=_notify_remove)

    p = subparsers.add_parser(
        "setup", help="set Midstory up from your browser (no terminal needed after this)", parents=[hp()],
        description="Open a setup page in your browser: pick your notes folder, then continue in the Lookout.",
    )
    p.add_argument("--port", type=int, default=None, help="port for the setup page on this computer (default: any free one)")
    p.add_argument("--host", default=None, help=argparse.SUPPRESS)
    p.add_argument("--app", action="store_true", help="for the Mac app: open no browser; print one JSON line with the setup link and port")
    p.set_defaults(func=_setup)

    p = subparsers.add_parser("lookout", help="start the Lookout, the phone app", parents=[hp()])
    p.add_argument("--host", default=None, help="address to listen on (default: [lookout] host in config.toml, else 127.0.0.1)")
    p.add_argument("--port", type=int, default=None, help="port (default: [lookout] port in config.toml, else 8765)")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="a host name the Lookout may answer to (repeatable)")
    p.add_argument("--service", action="store_true", help=argparse.SUPPRESS)  # set by the units `schedule install` writes
    p.set_defaults(func=_lookout)
    sub = p.add_subparsers(dest="lookout_command", metavar="action", required=False)
    s = sub.add_parser("pair", help="print a fresh one-time link to pair another device", parents=[hp()])
    s.add_argument("--host", default=None, help="address the Lookout listens on (default: from config.toml)")
    s.add_argument("--port", type=int, default=None, help="port the Lookout listens on (default: from config.toml)")
    s.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="your Tailscale host name (repeatable)")
    s.add_argument("--json", action="store_true", help='print {"link", "code", "base_url", "kind", "expires_at"} instead of text (for apps)')
    s.add_argument("--kind", choices=("browser", "app"), default="browser", help="what the code will pair (with --json; default browser)")
    s.add_argument("--ttl", type=int, default=None, metavar="SECONDS", help="how long the code lives, at most 600 (with --json; a QR view uses 120)")
    s.add_argument("--revoke", default=None, metavar="CODE", help="make an unused code stop working (the code, or its link)")
    s.set_defaults(func=_lookout_pair)
    s = sub.add_parser("tailscale", help="put the Lookout on your tailnet for your phone (tailscale serve, never funnel)", parents=[hp()])
    s.add_argument("--json", action="store_true", help='print {"status", "message", "host", "base", "link"} instead of text (for apps)')
    s.add_argument("--dry-run", action="store_true", help="show what would run and change, and change nothing")
    s.set_defaults(func=_lookout_tailscale)
    s = sub.add_parser("open", help="open a fresh pairing link in your browser (to use the Lookout as a desktop app)", parents=[hp()])
    s.add_argument("--host", default=None, help="address the Lookout listens on (default: from config.toml)")
    s.add_argument("--port", type=int, default=None, help="port the Lookout listens on (default: from config.toml)")
    s.set_defaults(func=_lookout_open)
    s = sub.add_parser("devices", help="list paired devices", parents=[hp()])
    s.add_argument("--json", action="store_true", help="print the records as JSON (never a token or hash)")
    s.set_defaults(func=_lookout_devices)
    s = sub.add_parser("forget", help="unpair a device", parents=[hp()])
    s.add_argument("id", help="the device id shown by `midstory lookout devices`")
    s.set_defaults(func=_lookout_forget)
