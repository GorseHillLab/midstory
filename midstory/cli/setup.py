"""`midstory init`, `midstory doctor` and `midstory demo`: the first-hour commands."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import approvals, asks, data, homegit, jobstate, privacy, runner, scheduler
from midstory import config as config_mod
from midstory import home as home_mod
from midstory.agents import CLAUDE_FLAGS, RecordedAdapter
from midstory.cli.common import NoHome, open_home
from midstory.errors import ConfigError, MidstoryError, Refused
from midstory.feeds.transcripts import sync_folder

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
"""

CONFIG_TEMPLATE = """\
schema = "{schema}"

[notes]
root = {root}

[time]
zone = {zone}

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


def register(subparsers) -> None:
    from midstory.cli import home_parent

    p = subparsers.add_parser("init", help="make a home folder with config, state, asks and logs", parents=[home_parent()],
                              description="Make a Midstory home folder and connect it to a notes folder.")
    p.add_argument("home_folder", metavar="HOME", type=Path, help="the new home folder")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--vault", type=Path, metavar="PATH", help="an existing folder of Markdown notes")
    group.add_argument("--managed", action="store_true", help="make a new notes folder inside the home")
    p.add_argument("--zone", metavar="ZONE", help='time zone name such as "Europe/London" (default: this computer\'s)')
    p.set_defaults(func=cmd_init)

    d = subparsers.add_parser("doctor", help="check the home, the notes root and the Claude Code install", parents=[home_parent()],
                              description="Check that everything Midstory needs is in place, one line per check.")
    d.add_argument("--live", action="store_true", help="also make one tiny real call to prove the Claude sign-in works")
    d.set_defaults(func=cmd_doctor)

    m = subparsers.add_parser("demo", help="run the demo notes folder through the kernel", parents=[home_parent()],
                              description="Try Midstory on invented notes in a temporary folder. No model call, no network.")
    m.add_argument("--yes", action="store_true", help="apply the changes without asking")
    m.add_argument("--keep", action="store_true", help="keep the demo folder afterwards")
    m.set_defaults(func=cmd_demo)


# ------------------------------------------------------------------ init


def _valid_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def _system_zone() -> str:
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
        if _valid_zone(name):
            return name
    return "UTC"


def _ask_notes_folder() -> Path | None:
    """One question, only at a terminal. Returns the typed folder, or None for a new notes folder."""
    print("Do you keep notes in a folder already? Type its path, or press Enter for a new notes folder.")
    try:
        answer = input("> ").strip()
    except EOFError:
        answer = ""
    return Path(answer).expanduser() if answer else None


def cmd_init(args: argparse.Namespace) -> int:
    home = Path(args.home_folder).expanduser().resolve()
    if (home / "config.toml").exists():
        raise Refused(f"There is already a Midstory home at {home}; pick a new folder, or use this one with the other commands.")
    vault = args.vault
    managed = args.managed
    if vault is None and not managed:
        if sys.stdin.isatty():
            vault = _ask_notes_folder()
            managed = vault is None
        else:
            raise Refused("Say where your notes are: use --vault PATH for an existing notes folder, or --managed for a new one.")
    zone = args.zone or _system_zone()
    if not _valid_zone(zone):
        raise ConfigError(f'"{zone}" is not a known time zone name; use one such as "Europe/London", or leave --zone out.')
    if vault is not None:
        notes = Path(vault).expanduser().resolve()
        if not notes.is_dir():
            raise Refused(f"The notes folder {notes} doesn't exist or isn't a folder; check the path.")
    else:
        notes = home / "notes"

    made_home = not home.exists()
    try:
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(home, 0o700)
        if managed:
            for folder in MANAGED_FOLDERS:
                (notes / folder).mkdir(parents=True, exist_ok=True)
        home_mod.ensure_home_id(home)
        home_mod.claim_notes_root(notes, home)
    except BaseException:
        if made_home:
            shutil.rmtree(home, ignore_errors=True)
        raise
    for sub in ("state", "asks", "logs"):
        (home / sub).mkdir(exist_ok=True, mode=0o700)
    (home / "config.toml").write_text(
        CONFIG_TEMPLATE.format(schema=config_mod.SCHEMA, root=json.dumps(str(notes)), zone=json.dumps(zone)), encoding="utf-8"
    )
    (home / ".gitignore").write_text(GITIGNORE, encoding="utf-8")

    git_note = _start_git(home)
    opened = open_home(home)
    print(f"Your Midstory home is ready: {home}")
    print(f"Your notes folder is: {notes}" + (" (new)" if managed else ""))
    print(f"Time zone: {zone}")
    print(git_note)
    print()
    print("What may leave this computer:")
    for line in privacy.report(opened.modules, opened.config).splitlines()[2:]:
        print(("  " + line) if line else "")
    print("Next steps:")
    print("  1. midstory doctor   (checks that everything is in place)")
    print("  2. midstory demo     (tries Midstory on invented notes; nothing of yours is touched)")
    print("  3. midstory schedule install   (starts the timers)")
    if home != default_home_path():
        print(f"This home isn't the default one, so add --home {home} to each command, or set MIDSTORY_HOME={home}.")
    return 0


def default_home_path() -> Path:
    env = os.environ.get("MIDSTORY_HOME")
    return (Path(env).expanduser() if env else Path.home() / "midstory-home").resolve()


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


# ------------------------------------------------------------------ doctor


def _flag_listed(flag: str, help_text: str) -> bool:
    return re.search(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])", help_text) is not None


def _unit_dir(backend: str) -> Path:
    if backend == "launchd":
        return Path.home() / "Library" / "LaunchAgents"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def _run_quiet(cmd: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout, input=stdin, cwd=tempfile.gettempdir())


def _check_claude(live: bool) -> list[tuple[bool, str]]:
    claude = shutil.which("claude")
    if claude is None:
        return [(False, "The `claude` command isn't installed or isn't on your PATH. Install Claude Code from claude.com/claude-code, "
                        "then run `claude` once to sign in.")]
    out: list[tuple[bool, str]] = []
    try:
        v = _run_quiet([claude, "--version"], 30)
    except (OSError, subprocess.SubprocessError):
        return [(False, "`claude --version` didn't run; reinstall Claude Code.")]
    if v.returncode != 0:
        return [(False, "`claude --version` failed; reinstall Claude Code.")]
    out.append((True, f"Claude Code is installed ({v.stdout.strip() or 'version unknown'})."))
    try:
        h = _run_quiet([claude, "--help"], 30)
    except (OSError, subprocess.SubprocessError):
        h = None
    if h is None or h.returncode != 0:
        out.append((False, "`claude --help` failed, so its options couldn't be checked; reinstall Claude Code."))
    else:
        text = h.stdout + h.stderr
        missing = [f for f in CLAUDE_FLAGS if not _flag_listed(f, text)]
        if missing:
            out.append((False, f"This Claude Code doesn't list the option(s) {', '.join(missing)} that Midstory needs; "
                               "update Claude Code (`claude update`)."))
        else:
            out.append((True, "Claude Code has every option Midstory needs."))
    if live:
        try:
            r = _run_quiet([claude, "-p", "--model", "haiku"], 60, "Reply with one word: ready")
        except subprocess.TimeoutExpired:
            out.append((False, "The test call to Claude took longer than 60 seconds; check your network, then try again."))
        except (OSError, subprocess.SubprocessError):
            out.append((False, "The test call to Claude couldn't start; check the install."))
        else:
            if r.returncode == 0 and r.stdout.strip():
                out.append((True, "The Claude sign-in works (a one-word test call answered)."))
            else:
                out.append((False, "The test call to Claude failed; run `claude` once in a terminal and sign in."))
    else:
        out.append((True, "The Claude sign-in is checked only with `midstory doctor --live`."))
    return out


def cmd_doctor(args: argparse.Namespace) -> int:
    results: list[tuple[bool, str]] = []
    add = results.append
    if sys.version_info >= (3, 10):
        add((True, f"Python {sys.version_info[0]}.{sys.version_info[1]} is new enough."))
    else:
        add((False, "Python 3.10 or newer is needed; install a newer Python."))
    add((True, "git is installed.") if homegit.git_path() else
        (False, "git isn't installed, so the home keeps no change history; install git (the rest still works)."))

    home = None
    try:
        home = open_home(args.home)
        add((True, f"The home opens: {home.path}."))
    except MidstoryError as e:
        add((False, str(e) if isinstance(e, NoHome) else f"The home can't be opened: {e}"))

    if home is not None:
        notes = home.config.notes_root
        if not notes.is_dir():
            add((False, f"The notes folder {notes} doesn't exist; check [notes] root in config.toml or restore the folder."))
        else:
            if os.access(notes, os.W_OK | os.X_OK):
                add((True, "The notes folder exists and can be written."))
            else:
                add((False, f"The notes folder {notes} can't be written; fix its permissions."))
            try:
                home_mod.check_claim(notes, home.path)
                add((True, "The notes folder names this home as its writer."))
            except MidstoryError as e:
                add((False, str(e)))
        for m in home.modules.values():
            try:
                approved = approvals.is_approved(home.path, m)
            except MidstoryError as e:
                add((False, f"{m.name}: {e}"))
                continue
            if approved:
                add((True, f"The {m.name} module is allowed."))
            else:
                add((False, f"The {m.name} module is waiting for you: answer it in the Hub or with `midstory ask`."))
        _check_secrets(home.path, add)
        if home.config.overridden:
            add((True, "Settings changed by your answers are in force: " + ", ".join(home.config.overridden) + "."))
        if _valid_zone(home.config.zone):
            add((True, f"The time zone {home.config.zone} is valid."))
        else:
            add((False, f'The time zone "{home.config.zone}" is not valid; set zone in [time] to a name such as "Europe/London".'))
        _check_scheduler(home.path, add)

    results.extend(_check_claude(args.live))
    bad = 0
    for ok, text in results:
        print(("ok: " if ok else "PROBLEM: ") + text)
        bad += not ok
    print()
    print("Everything is in place." if not bad else f"{bad} thing(s) need attention; the lines marked PROBLEM say what to do.")
    return 0 if not bad else 1


def _check_secrets(home: Path, add) -> None:
    folder = home / "secrets"
    if not folder.is_dir():
        return
    loose = []
    for p in sorted(folder.rglob("*")):
        try:
            if p.is_file() and (p.stat().st_mode & 0o077):
                loose.append(p)
        except OSError:
            pass
    if loose:
        for p in loose:
            add((False, f"The secrets file {p.relative_to(home).as_posix()} can be read by other users; run: chmod 600 {p}"))
    else:
        add((True, "The files in secrets/ are private (mode 600)."))


def _check_scheduler(home: Path, add) -> None:
    try:
        backend = scheduler.resolve_backend("auto", subprocess.run)
        problems = scheduler.check(backend, home=home, command=[sys.executable, "-m", "midstory"], path_env=os.environ.get("PATH", ""),
                                   unit_dir=_unit_dir(backend), run=subprocess.run)
    except Exception as e:
        add((False, f"The timers couldn't be checked: {e}"))
        return
    if problems:
        for p in problems:
            add((False, p))
    else:
        add((True, f"The timers ({backend}) are installed and current."))


# ------------------------------------------------------------------ demo


def _use_colour() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def _paint(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _use_colour() else text


def _show_diff(diff: str) -> None:
    for line in diff.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            print(_paint(line, "1"))
        elif line.startswith("+"):
            print(_paint(line, "32"))
        elif line.startswith("-"):
            print(_paint(line, "31"))
        else:
            print(line)


def _snapshot(notes: Path) -> dict[str, bytes | None]:
    out: dict[str, bytes | None] = {}
    for p in sorted(notes.rglob("*")):
        rel = p.relative_to(notes).as_posix()
        if rel != home_mod.CLAIM_FILE:
            out[rel] = None if p.is_dir() else p.read_bytes()
    return out


def _answer(home_path: Path, ask: asks.Ask, option: str, handlers: dict) -> None:
    asks.answer(home_path, ask.id, option=option, nonce=ask.nonce, via="demo", handlers=handlers)


def cmd_demo(args: argparse.Namespace) -> int:
    src = data.demo_dir()
    if not (src / "notes").is_dir():
        raise Refused("The demo files are missing from this install; reinstall Midstory.")
    tmp = Path(tempfile.mkdtemp(prefix="midstory-demo-")).resolve()
    try:
        return _demo(tmp, src, assume_yes=args.yes, keep=args.keep)
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


def _demo(tmp: Path, src: Path, *, assume_yes: bool, keep: bool) -> int:
    notes, home_dir, cache = tmp / "notes", tmp / "home", tmp / "cache"
    now = datetime.now(timezone.utc)
    shutil.copytree(src / "notes", notes)
    home_dir.mkdir(mode=0o700)
    (home_dir / "config.toml").write_text(
        CONFIG_TEMPLATE.format(schema=config_mod.SCHEMA, root=json.dumps(str(notes)), zone=json.dumps("UTC")), encoding="utf-8"
    )
    home_mod.ensure_home_id(home_dir)
    home_mod.claim_notes_root(notes, home_dir)
    shutil.copytree(src / "feeds" / "calendar", home_dir / "feeds" / "calendar")
    sync_folder(src / "feeds" / "transcripts", home_dir, now=now - timedelta(hours=1))
    print(f"Midstory demo: invented notes and a temporary home in {tmp}")
    print("Nothing here is yours, and nothing is sent anywhere: the agent's answers are recorded in advance.")

    home = open_home(home_dir)
    handlers = home.handlers()
    approvals.review(home_dir, home.modules, now=now)
    for ask in asks.list_open(home_dir, now):
        if ask.action is not None and ask.action.do == "approve_module_change":
            _answer(home_dir, ask, "allow", handlers)  # as if you had pressed Allow on the module question
    if any(not approvals.is_approved(home_dir, m) for m in home.modules.values()):
        raise Refused("The demo's modules could not be allowed; reinstall Midstory.")
    print("The two built-in modules (meeting-notes and morning-brief) are allowed here, as if you had said yes.")

    jobs = [("meeting-notes.daily", "meeting-notes"), ("morning-brief.daily", "morning-brief")]
    for full_id, mid in jobs:
        job = next(j for j in home.modules[mid].jobs if j.full_id == full_id)
        jobstate.set_state(home_dir, full_id, "ask", prompt_sha256=job.prompt_sha256)
    before = _snapshot(notes)

    print()
    def run(full_id: str) -> runner.RunRecord:
        rec = runner.run_job(home_dir, full_id, modules=home.modules, adapter=RecordedAdapter(src / "recorded" / f"{full_id}.json"),
                             now=now, cache_dir=cache)
        if rec.status != "ok" or rec.plan is None or rec.ask_id is None:
            raise Refused(f"The demo job {full_id} did not finish: {rec.reason or rec.status}")
        return rec

    print("Step 1: the two jobs run and propose changes (they are set to ask, so nothing is changed yet).")
    pending: list[tuple[str, str]] = []
    for full_id, _ in jobs:
        rec = run(full_id)
        pending.append((full_id, rec.ask_id))
        print()
        print(_paint(f"{full_id}: {len(rec.plan.ops)} proposed change(s)", "1"))
        for po in rec.plan.ops:
            print(f"  {po.op} {po.path_on_disk}")
            _show_diff(po.diff)

    print()
    if assume_yes:
        go = True
    else:
        try:
            go = input("Apply these changes to the demo notes? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            go = False
    if not go:
        for _, ask_id in pending:
            _answer(home_dir, asks.get(home_dir, ask_id), "no", handlers)
        print("Nothing was applied. The demo notes are as they were.")
        _finish(tmp, keep)
        return 0

    for full_id, ask_id in pending:
        try:
            _answer(home_dir, asks.get(home_dir, ask_id), "yes", handlers)  # through the same ask path the Hub uses
        except MidstoryError:
            # Both recorded runs write the same new daily note under their own heading, so once the first is applied the
            # second plan is stale and the writer refuses it. That is the guard working; the second stays unapplied.
            print(f"{full_id}: the notes changed after it was proposed, so the writer refused it and left the notes alone.")
            print("  (In real use the job runs again on the new notes and proposes again.)")
            _answer(home_dir, asks.get(home_dir, ask_id), "no", handlers)
    writer = home.writer()
    changes = writer.history(20)
    print("Step 2: applied. What changed in the demo notes:")
    for ch in changes:
        for f in ch.files:
            print(f"  {','.join(f.ops)} {f.path}")
    if _snapshot(notes) == before:
        raise Refused("The demo applied nothing; this is a bug, please report it.")
    print()
    print("Step 3: undo. Every change is reversible, so the writer puts the notes back.")
    for ch in changes:  # newest first
        writer.undo(ch.run_id)
    if _snapshot(notes) != before:
        raise Refused("After the undo the demo notes differ from the start; this is a bug, please report it.")
    print("The demo notes are back exactly as they were.")
    _finish(tmp, keep)
    return 0


def _finish(tmp: Path, keep: bool) -> None:
    print()
    if keep:
        print(f"The demo folder is kept at {tmp}. Delete it when you are done.")
    else:
        print("The demo folder is removed.")
    print("Next: midstory init <your home> --vault <your notes folder>")
