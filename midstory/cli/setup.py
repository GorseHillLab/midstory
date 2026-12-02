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
from midstory.agents import CLAUDE_FLAGS, ClaudeAdapter, RecordedAdapter, parse_stream
from midstory.cli import common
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
    approvals.review(home, opened.modules, now=datetime.now(timezone.utc))  # asks you to allow each module; none runs before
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
    print("  3. midstory ask      (allow the built-in modules; their jobs start in shadow, so they change nothing yet)")
    print("  4. midstory schedule install   (starts the timers)")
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


def _run_quiet(cmd: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout, input=stdin, cwd=tempfile.gettempdir())


def _live_call(claude: str) -> subprocess.CompletedProcess:
    """One word to Claude through the same locked-down command the jobs use (CONTRACTS.md section 3), no tools, from a fresh
    private folder (never the shared temp folder, where another user could plant settings, hooks or a CLAUDE.md)."""
    work = Path(tempfile.mkdtemp(prefix="midstory-doctor-"))
    try:
        cmd = ClaudeAdapter(claude, notes_root=work, home=work).command("haiku", 0.05, {"type": "object"})
        i = cmd.index("--tools")
        cmd[i + 1] = ""  # no tools at all
        return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60, input="Reply with one word: ready", cwd=work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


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
            r = _live_call(claude)
        except subprocess.TimeoutExpired:
            out.append((False, "The test call to Claude took longer than 60 seconds; check your network, then try again."))
        except (OSError, subprocess.SubprocessError):
            out.append((False, "The test call to Claude couldn't start; check the install."))
        else:
            if r.returncode == 0 and parse_stream(r.stdout)[3]:  # Claude's own result says success, not just some output
                out.append((True, "The Claude sign-in works (a one-word test call answered)."))
            else:
                out.append((False, "The test call to Claude failed; run `claude` once in a terminal and sign in."))
    else:
        out.append((True, "The Claude sign-in is checked only with `midstory doctor --live`."))
    return out


def cmd_doctor(args: argparse.Namespace) -> int:
    results: list[tuple[bool | None, str]] = []  # True ok, False a problem, None a note: waiting on you, not broken
    add = results.append

    def note(text: str) -> None:
        results.append((None, text))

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
                note(f"The {m.name} module is waiting for you to allow it, so its jobs don't run yet: answer it in the Lookout or with `midstory ask`.")
        _check_secrets(home.path, add)
        if home.config.overridden:
            add((True, "Settings changed by your answers are in force: " + ", ".join(home.config.overridden) + "."))
        if home.config.privacy_dropped:
            add((True, privacy.privacy_note(home.config)))
        if _valid_zone(home.config.zone):
            add((True, f"The time zone {home.config.zone} is valid."))
        else:
            add((False, f'The time zone "{home.config.zone}" is not valid; set zone in [time] to a name such as "Europe/London".'))
        _check_scheduler(home.path, add, note)
        from midstory.feeds import audio as audio_feed

        line = audio_feed.doctor_line(home.path)
        if line is not None:
            results.append(line)
        from midstory.cli import background
        from midstory.feeds import lokalbot as lokalbot_feed
        from midstory.feeds import transcripts as transcripts_feed

        if background.transcripts_app(home.path) == lokalbot_feed.APP:
            results.append(lokalbot_feed.doctor_line(background.transcripts_folder(home.path), transcripts_feed.walk_files))

    results.extend(_check_claude(args.live))
    bad = 0
    for ok, text in results:
        print({True: "ok: ", False: "PROBLEM: ", None: "note: "}[ok] + text)
        bad += ok is False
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


def _check_scheduler(home: Path, add, note) -> None:
    try:
        backend = scheduler.resolve_backend("auto", subprocess.run)
        problems = scheduler.check(backend, lookout=True, **common.scheduler_args(home, backend), run=subprocess.run)
    except Exception as e:
        add((False, f"The timers couldn't be checked: {e}"))
        return
    lookout_problems = [p for p in problems if p.startswith("The Lookout service")]
    problems = [p for p in problems if p not in lookout_problems]
    if lookout_problems and all(_NOT_INSTALLED.search(p) for p in lookout_problems):
        note("The Lookout isn't set up to run in the background yet: `midstory schedule install` sets it up.")
    else:
        for p in lookout_problems:
            add((False, p))
    if problems and all(_NOT_INSTALLED.search(p) for p in problems):
        note("The timers aren't installed yet, so jobs only run when you start them: `midstory schedule install` sets them up.")
    elif problems:
        for p in problems:
            add((False, p))
    else:
        add((True, f"The timers ({backend}) are installed and current."))
    if not lookout_problems and backend != "cron":
        add((True, "The Lookout service is installed and running."))


_NOT_INSTALLED = re.compile(r"is missing;|has no line for this home;|is not loaded;")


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
    print(f"The built-in modules ({', '.join(sorted(home.modules))}) are allowed here, as if you had said yes.")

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

    print("Each job runs on the notes as they are now, shows what it proposes, and waits for your yes (both are set to ask).")
    applied = 0
    for n, (full_id, _) in enumerate(jobs, 1):
        rec = run(full_id)
        print()
        print(_paint(f"Step {n}: {full_id} proposes {len(rec.plan.ops)} change(s)", "1"))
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
        _answer(home_dir, asks.get(home_dir, rec.ask_id), "yes" if go else "no", handlers)  # the same ask path the Lookout uses
        if go:
            applied += 1
            print(f"{full_id}: applied.")
        else:
            print(f"{full_id}: not applied.")

    if not applied:
        print("Nothing was applied. The demo notes are as they were.")
        _finish(tmp, keep)
        return 0

    writer = home.writer()
    changes = writer.history(20)
    print()
    print("What changed in the demo notes:")
    for ch in changes:
        for f in ch.files:
            print(f"  {','.join(f.ops)} {f.path}")
    if _snapshot(notes) == before:
        raise Refused("The demo applied nothing; this is a bug, please report it.")
    print()
    print("Now undo. Every change is reversible, so the writer puts the notes back.")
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
