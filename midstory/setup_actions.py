"""What setting Midstory up does, as plain functions that return data and print nothing.

The command line (`midstory init`, `schedule`, `calendar`, `transcripts`, `notify`, `ask live|confirm|shadow`) and the Lookout's
setup pages both call these, so there is exactly one way to make a home, install the timers, save a calendar link and so on.
This module imports no command-line group and nothing from the Lookout at the top (those import it).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import approvals, asks, homegit, notify, overrides, privacy, scheduler
from midstory import config as config_mod
from midstory import home as home_mod
from midstory.cli import common
from midstory.cli.common import Home, open_home
from midstory.errors import ConfigError, MidstoryError, Refused
from midstory.feeds import audio as audio_feed
from midstory.feeds import calendar as calendar_feed
from midstory.feeds import secrets as feed_secrets
from midstory.feeds import transcripts as transcripts_feed
from midstory.runner import find_job
from midstory.storage.fsio import write_atomic, write_new

SOURCES_SCHEMA = "midstory.sources/1"
FEEDS_SCHEMA = "midstory.feeds-state/1"
SHORT = 6

GITIGNORE = """\
# Written by midstory init. Secrets, scratch files and the prior copies kept for undo stay out of git.
secrets/
trash/
runs/
logs/
changes/*/prior/
changes/*/journal.json
*.lock
state/scheduler.json
inbox/
requests/
state/lookout-devices.json
state/pairing-codes.json
"""

GITIGNORE_NEEDED = ("inbox/", "requests/", "state/lookout-devices.json", "state/pairing-codes.json")  # lines a home's .gitignore must have; `doctor` notes an older home without them

CONFIG_TEMPLATE = """\
schema = "{schema}"

[notes]
root = {root}

[time]
zone = {zone}

# Phone pushes say only "N questions waiting" or "Midstory needs a look", never what a question or problem is about.
# Set private = false to see titles and details in the push (they pass through the ntfy server).
[notify]
private = true

# What may leave this computer. Each line names a kind of data and where it may go: "claude" means Claude Code, which
# sends it to Anthropic to be read by the model; [] means it goes nowhere. A kind that is not listed goes nowhere.
# Change a line here, then run `midstory privacy` to see the result.
[privacy]
calendar = ["claude"]
transcripts = ["claude"]
notes = ["claude"]
own_answers = ["claude"]
"""

MANAGED_FOLDERS = ("Daily", "Meetings", "People")


class AskLookup(MidstoryError):
    """The id given doesn't name exactly one open ask (or the job named isn't installed)."""


# ------------------------------------------------------------------ small state files


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def feeds_path(home: Path) -> Path:
    return home / "state" / "feeds.json"


def sources_path(home: Path) -> Path:
    return home / "state" / "sources.json"


def feeds_time(home: Path, key: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(read_json(feeds_path(home)).get(key)))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def set_feeds_time(home: Path, key: str, when: datetime) -> None:
    data = read_json(feeds_path(home))
    data["schema"] = FEEDS_SCHEMA
    data[key] = when.isoformat()
    write_json(feeds_path(home), data)


def transcripts_folder(home: Path) -> Path | None:
    value = read_json(sources_path(home)).get("transcripts_folder")
    return Path(value) if isinstance(value, str) and value else None


def transcripts_app(home: Path) -> str:
    value = read_json(sources_path(home)).get("transcripts_app")
    return value if value in transcripts_feed.APPS else "generic"


# ------------------------------------------------------------------ folders and zones


def valid_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def system_zone() -> str:
    candidates = []
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz:
        candidates.append(tz)
    try:
        target = os.readlink("/etc/localtime")
        if "zoneinfo/" in target:
            candidates.append(target.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    for name in candidates:
        if valid_zone(name):
            return name
    return "UTC"


def default_home_path() -> Path:
    env = os.environ.get("MIDSTORY_HOME")
    return (Path(env).expanduser() if env else Path.home() / "midstory-home").resolve()


def _within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def check_folder(text: str | Path, *, missing: str | None = None, keep_out: Path | None = None) -> Path:
    """The resolved folder a person named, or a refusal in one plain sentence. It must exist and be a folder; it may not be `/`,
    the person's own home folder, or (when `keep_out` is given) the Midstory home or anything inside it."""
    raw = str(text).strip()
    if not raw or "\x00" in raw:
        raise Refused(missing or "That is not a folder; check the path.")
    try:
        folder = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise Refused(missing or "That is not a folder; check the path.") from None
    if not folder.is_dir():
        raise Refused(missing or "That is not a folder; check the path.")
    if folder == Path(folder.anchor):
        raise Refused("That is the top of the disk; pick a folder inside it.")
    try:
        if folder == Path.home().resolve():
            raise Refused("That is your whole home folder; pick a folder inside it.")
    except RuntimeError:
        pass
    if keep_out is not None:
        guard = Path(keep_out).expanduser().resolve()
        if folder == guard or _within(folder, guard):
            raise Refused("That folder is inside the Midstory home; pick one outside it.")
        if _within(guard, folder):
            raise Refused("That folder holds the Midstory home; pick one that doesn't contain it.")
    return folder


def checked_home(text: str | Path, *, require_empty: bool = True) -> Path:
    """Where a new home may go: not empty, not `/`, not the person's own home folder, not a file, and not a folder that already
    holds anything (a home is only ever made in a new or empty folder, so nothing of the person's is touched)."""
    raw = str(text).strip()
    if not raw or "\x00" in raw:
        raise Refused("Say where the Midstory home should go.")
    try:
        home = Path(raw).expanduser().resolve()
        own = Path.home().resolve()
    except (OSError, RuntimeError, ValueError):
        raise Refused("That is not a place the Midstory home can go.") from None
    if home == Path(home.anchor) or home == own:
        raise Refused("The Midstory home needs its own folder; pick a new one such as midstory-home.")
    if home.exists() and not home.is_dir():
        raise Refused("There is a file where the Midstory home should go; pick another place.")
    if require_empty and home.is_dir() and not (home / "config.toml").exists():
        try:
            has_files = any(home.iterdir())
        except OSError:
            raise Refused("That folder can't be read; pick another place for the Midstory home.") from None
        if has_files:
            raise Refused("That folder already has files in it; pick a new or empty folder for the Midstory home.")
    return home


def _toml_string(text: str) -> str:
    """A TOML basic string: JSON escaping, with non-ASCII text kept as it is (TOML has no surrogate pairs) and DEL escaped."""
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


# ------------------------------------------------------------------ init


@dataclass
class InitResult:
    home: Path
    notes: Path
    zone: str
    managed: bool
    git_note: str
    opened: Home


def refuse_if_home_exists(home: Path) -> None:
    if (home / "config.toml").exists():
        raise Refused(f"There is already a Midstory home at {home}; pick a new folder, or use this one with the other commands.")


def _start_git(home: Path) -> str:
    git = homegit.git_path()
    if git is None:
        return "git isn't installed, so the home keeps no change history; install git and run `git init` in the home later."
    try:
        done = subprocess.run([git, "-c", "init.defaultBranch=main", "init", "--quiet"], cwd=home, capture_output=True, text=True,
                              check=False, timeout=homegit.GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return "git could not be started, so the home keeps no change history."
    if done.returncode != 0:
        return "git could not set up the home, so it keeps no change history."
    homegit.commit(home, [home / "config.toml", home / ".gitignore", home / "home.json"], "Start the Midstory home")
    return "The home keeps a git history of what Midstory changes."


def _copy_home_claude_md(home: Path) -> None:
    """Give a new home the CLAUDE.md template of the Claude Code plugin, unless it already has a CLAUDE.md."""
    from midstory.cli.session import plugin_dir

    target = home / "CLAUDE.md"
    template = plugin_dir() / "templates" / "home-CLAUDE.md"
    if target.exists() or not template.is_file():
        return
    target.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")


def init_home(home_folder: str | Path, *, vault: str | Path | None, managed: bool, zone: str | None) -> InitResult:
    """Make a Midstory home and connect it to a notes folder: what `midstory init` does after it knows the answers."""
    home = checked_home(home_folder, require_empty=False)
    refuse_if_home_exists(home)
    if vault is None and not managed:
        raise Refused("Say where your notes are: use --vault PATH for an existing notes folder, or --managed for a new one.")
    zone = zone or system_zone()
    if not valid_zone(zone):
        raise ConfigError(f'"{zone}" is not a known time zone name; use one such as "Europe/London", or leave --zone out.')
    if vault is not None:
        resolved = Path(vault).expanduser().resolve()
        notes = check_folder(
            resolved, keep_out=home, missing=f"The notes folder {resolved} doesn't exist or isn't a folder; check the path."
        )
    else:
        notes = home / "notes"
    checked_home(home)  # last, so a notes folder that is wrong is named before a home folder that has files in it

    made_home = not home.exists()
    claim = notes / home_mod.CLAIM_FILE
    claim_was_there = os.path.lexists(claim)
    try:
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(home, 0o700)
        if managed:
            for folder in MANAGED_FOLDERS:
                (notes / folder).mkdir(parents=True, exist_ok=True)
        home_mod.ensure_home_id(home)
        home_mod.claim_notes_root(notes, home)
        for sub in ("state", "asks", "logs"):
            (home / sub).mkdir(exist_ok=True, mode=0o700)
        (home / "config.toml").write_text(
            CONFIG_TEMPLATE.format(schema=config_mod.SCHEMA, root=_toml_string(str(notes)), zone=_toml_string(zone)),
            encoding="utf-8",
        )
        write_new(home / ".gitignore", GITIGNORE.encode("utf-8"), 0o644)
        _copy_home_claude_md(home)

        git_note = _start_git(home)
        opened = open_home(home)
        approvals.review(home, opened.modules, now=datetime.now(timezone.utc), models=opened.config.models)  # asks you to allow each module; none runs before
    except BaseException:
        # Leave nothing half-made: a claim left in the notes folder would lock it to a home that never worked.
        if not claim_was_there:
            try:
                claim.unlink()
            except OSError:
                pass
        if made_home:
            shutil.rmtree(home, ignore_errors=True)
        else:
            for child in home.iterdir():  # the home was an empty folder when this began
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink()
        raise
    return InitResult(home, notes, zone, managed, git_note, opened)


# ------------------------------------------------------------------ the timers and the Lookout service


def schedule_install(
    home: Home, with_lookout: bool = True, defer_lookout: bool = False, take_over: bool = False, run=None
) -> tuple[str, list]:
    """Record what is being installed (`state/service.json`) and stamp the version, then install the one-minute timer (and the
    Lookout service). Refuses when another owner (the app, or the command line) installed it, unless `take_over`. Returns the backend and
    what was written."""
    backend = scheduler.resolve_backend("auto")
    args = common.scheduler_args(home.path, backend)
    scheduler.refuse_other_owner(home.path, args["command"], take_over)
    scheduler.prove_command(args["command"], **({"run": run} if run else {}))  # before anything is written
    # The record and the stamp go first: a Lookout that starts as the units load must not read an old (or no) stamp and then
    # find a new one. If installing fails, put back what was there.
    before = {p: p.read_bytes() if p.exists() else None for p in (scheduler.service_path(home.path), scheduler.stamp_path(home.path))}
    scheduler.write_service(home.path, args["command"], args["path_env"], dev=args["dev"])
    try:
        written = scheduler.install("auto", lookout=with_lookout, defer_lookout=defer_lookout, **args)
    except BaseException:
        for p, old in before.items():
            if old is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(old)
        raise
    return backend, list(written)


def schedule_uninstall(home: Home, defer_lookout: bool = False) -> tuple[str, list]:
    backend = scheduler.resolve_backend("auto")
    removed = scheduler.uninstall("auto", lookout=True, defer_lookout=defer_lookout, **common.scheduler_args(home.path, backend))
    scheduler.forget_service(home.path)  # the owner record and the version stamp go with the units
    return backend, list(removed)


def schedule_restart(home: Home) -> tuple[str, list]:
    """Restart the timer and the Lookout service (after an update). The new processes read the version stamp as it is."""
    backend = scheduler.resolve_backend("auto")
    done = scheduler.restart("auto", lookout=True, **common.scheduler_args(home.path, backend, installed=True))
    return backend, list(done)


def lookout_restart(home: Home) -> list:
    """Restart only the Lookout service (after its settings change); the timer, and any job it is running, are left alone."""
    backend = scheduler.resolve_backend("auto")
    return list(scheduler.restart("auto", lookout=True, timer=False, **common.scheduler_args(home.path, backend, installed=True)))


def schedule_check(home: Home, *, paths: bool = True) -> list[str]:
    """Problems with the timer and the Lookout service. With `paths` off, each sentence names no file or folder."""
    backend = scheduler.resolve_backend("auto")
    return list(scheduler.check("auto", lookout=True, paths=paths, **common.scheduler_args(home.path, backend, installed=True)))


# ------------------------------------------------------------------ calendar links, ntfy topic


def calendar_add(home: Path, text: str) -> int:
    """Save one calendar link; returns how many links are saved now."""
    feed_secrets.add_calendar_url(home, text)
    return len(feed_secrets.read_calendar_urls(home))


def calendar_count(home: Path) -> int:
    return len(feed_secrets.read_calendar_urls(home))


def calendar_refresh(home: Path, now: datetime) -> list[str]:
    """Fetch the calendar now. Returns plain-sentence problems (empty when all went well)."""
    problems = calendar_feed.refresh(home, now=now)
    set_feeds_time(home, "calendar_refreshed", now)
    return problems


def _remove_secret(path: Path) -> bool:
    if not os.path.lexists(path):
        return False
    if path.is_dir() and not path.is_symlink():
        raise MidstoryError(f"{path.name} must be a plain file, not a folder; replace it with a regular file.")
    path.unlink()
    return True


def calendar_remove_all(home: Path) -> bool:
    """Forget every saved calendar link. The day files already written are left as they are."""
    return _remove_secret(Path(feed_secrets._file(home)))


def voice_set(home: Path, on: bool, now: datetime | None = None) -> None:
    """Turn voice notes on or off (`[voice] enabled`), kept as a setting that `config.toml` doesn't have to change. Privacy is
    untouched: until the person allows `voice_notes` the jobs that read the two folders are blocked, as they are today."""
    overrides.set_override(Path(home), "voice.enabled", bool(on), now=now)


def notify_set(home: Path, text: str) -> None:
    notify.save_topic_url(home, text)


def notify_is_set(home: Path) -> bool:
    try:
        return notify.read_topic_url(home) is not None
    except MidstoryError:
        return True  # something is saved there, even if it can't be used until fixed


def notify_remove(home: Path) -> bool:
    return _remove_secret(Path(notify._file(home)))


# ------------------------------------------------------------------ transcripts and audio


def transcripts_set_folder(home: Path, folder_text: str | Path, app: str = "generic") -> Path:
    folder = check_folder(folder_text, keep_out=home)
    if app not in transcripts_feed.APPS:
        raise MidstoryError("That app isn't one Midstory reads transcripts from; pick generic or LokalBot.")
    sources = {**read_json(sources_path(home)), "schema": SOURCES_SCHEMA, "transcripts_folder": str(folder), "transcripts_app": app}
    write_json(sources_path(home), sources)
    return folder


def transcripts_sync(home: Home, now: datetime | None = None):
    folder = transcripts_folder(home.path)
    if folder is None:
        raise MidstoryError("No transcripts folder is set; set one with: midstory transcripts folder PATH")
    return sync_transcripts(home, now)


def sync_transcripts(home: Home, now: datetime | None = None):
    folder = transcripts_folder(home.path)
    return transcripts_feed.sync_folder(folder, home.path, now=now, app=transcripts_app(home.path), zone=home.config.zone)


def sync_audio_transcripts(home: Path, now: datetime | None = None):
    """Carry the audio transcripts into the home through the ordinary transcripts sync."""
    out = audio_feed.output_folder(home)
    return transcripts_feed.sync_folder(out, home, now=now) if out.is_dir() else None


def audio_set_folder(home: Path, folder_text: str | Path) -> Path:
    folder = check_folder(folder_text, keep_out=home)
    write_json(sources_path(home), {**read_json(sources_path(home)), "schema": SOURCES_SCHEMA, "audio_folder": str(folder)})
    return folder


def audio_run(home: Path) -> tuple[list[str], list[str], bool]:
    """Transcribe what is waiting in the audio folder now, then carry the transcripts in. Returns (lines, notes, ok); ok is False
    when no speech-to-text program could be used, or when it was run and failed on every file. Another run holding the lock is
    not a failure."""
    folder = audio_feed.audio_folder(home)
    if folder is None:
        raise MidstoryError("No audio folder is set; set one with: midstory transcripts audio PATH")
    r = audio_feed.run(home, folder, settings=audio_feed.read_settings(home))
    sync_audio_transcripts(home)
    ok = r.busy or (r.engine is not None and not (r.failed and not r.transcribed))
    return list(r.lines), list(r.notes), ok


# ------------------------------------------------------------------ job states, through asks


STATE_BODIES = {
    "live": "The job would then make its simple changes without asking each time. You can undo every change.",
    "ask": "The job would then propose its changes and ask you before filing each set. You can undo every change.",
    "shadow": "The job would then only keep its proposals and change nothing.",
}


def request_job_state(home: Home, job_name: str, state: str, now: datetime | None = None) -> asks.Ask:
    """Raise the ask that moves a job to `state` (shadow, ask or live). Nothing changes until the ask is answered yes."""
    found = find_job(home.modules, job_name)
    if found is None:
        raise AskLookup(f"There is no job called {job_name}; check the name.")
    if state not in STATE_BODIES:
        raise Refused("A job's state must be shadow, ask or live.")
    module, job = found
    title = f"Have {module.name} {job.id} ask before each change?" if state == "ask" else f"Move {module.name} {job.id} to {state}?"
    label = "Yes, ask me each time" if state == "ask" else f"Move to {state}"
    return asks.raise_ask(
        home.path,
        module=module.id,
        title=title,
        body=STATE_BODIES[state],
        options=[asks.Option("yes", label), asks.Option("no", "Leave it", True)],
        action=asks.Action("yes", "set_job_state", {"job": job.full_id, "state": state, "prompt_sha256": job.prompt_sha256}),
        dedupe_key=f"job-state:{job.full_id}:{state}:{job.prompt_sha256[:16]}",
        now=now or datetime.now(timezone.utc),
    )


def request_privacy(home: Home, kind: str, destinations: list[str], now: datetime | None = None) -> asks.Ask:
    """Raise the privacy question for one kind of data: where it may go (a list of "claude" and "local", empty for nowhere).
    It carries what config.toml lists for the kind now, like the runner's question, and nothing changes until it is answered yes."""
    chosen = sorted({d for d in destinations if d in ("claude", "local")})
    in_file = home.config.privacy_file.get(kind)
    file_value = None if in_file is None else sorted(in_file)
    tag = hashlib.sha256(json.dumps([file_value, chosen]).encode()).hexdigest()[:8]
    name = privacy.kind_name(kind)
    places = " and ".join(privacy.DESTINATION_NAMES[d] for d in chosen) if chosen else "nowhere"
    return asks.raise_ask(
        home.path,
        module="midstory",
        title=f"Let {name} go to {places}?"[:79],
        body=f"You asked for {name} to be allowed to go to {places} and nowhere else. Nothing changes until you say yes.",
        options=[asks.Option("yes", "Yes, change it"), asks.Option("no", "Leave it", True)],
        action=asks.Action(
            "yes", "set_setting", {"setting": "privacy", "kinds": [kind], "destinations": chosen, "file": {kind: file_value}}
        ),
        dedupe_key=f"privacy-set:{kind}:{tag}",
        now=now or datetime.now(timezone.utc),
    )


# ------------------------------------------------------------------ finding notes folders


_SKIP_DIRS = {"node_modules", "Library", "venv", "site-packages", "__pycache__", "Applications"}


def discover_notes_folders(
    user_home: Path | None = None, *, max_depth: int = 3, seconds: float = 3.0, limit: int = 12, clock=time.monotonic
) -> list[Path]:
    """Folders that look like a notes folder: ones holding `.obsidian` at most `max_depth` levels under the person's home folder
    (a few seconds of looking at most, never following a link), `~/Notes`, `~/Documents/Notes`, and on a Mac the Obsidian
    iCloud folders. Sorted, no repeats."""
    base = Path(user_home) if user_home is not None else Path.home()
    deadline = clock() + seconds
    found: dict[str, Path] = {}

    def real_dir(p: Path) -> bool:
        try:
            return p.is_dir() and not p.is_symlink()
        except OSError:
            return False

    def walk(folder: Path, depth: int) -> None:
        if clock() > deadline or len(found) >= limit:
            return
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            return
        names = set()
        subs = []
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    names.add(e.name)
                    subs.append(e)
            except OSError:
                continue
        if ".obsidian" in names and depth > 0:
            found[str(folder)] = folder
        if depth >= max_depth:
            return
        for e in sorted(subs, key=lambda x: x.name):
            if e.name.startswith(".") or e.name in _SKIP_DIRS:
                continue
            walk(Path(e.path), depth + 1)

    walk(base, 0)
    for extra in (base / "Notes", base / "Documents" / "Notes"):
        if real_dir(extra):
            found[str(extra)] = extra
    icloud = base / "Library" / "Mobile Documents" / "iCloud~md~obsidian" / "Documents"
    if sys.platform == "darwin" and real_dir(icloud):
        try:
            for e in sorted(os.scandir(icloud), key=lambda x: x.name):
                if e.is_dir(follow_symlinks=False):
                    found[e.path] = Path(e.path)
        except OSError:
            pass
    return sorted(found.values(), key=str)[: limit + 4]
