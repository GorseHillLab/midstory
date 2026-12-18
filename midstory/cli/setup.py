"""`midstory init`, `midstory doctor` and `midstory demo`: the first-hour commands."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import approvals, asks, data, homegit, jobstate, privacy, runner, scheduler
from midstory import config as config_mod
from midstory import home as home_mod
from midstory.agents import CLAUDE_FLAGS, FAILURE_SENTENCES, OUTPUT_TOOL, ClaudeAdapter, RecordedAdapter, failure_cause, parse_stream
from midstory.cli import common
from midstory.cli.common import NoHome, open_home
from midstory.errors import ConfigError, MidstoryError, Refused
from midstory.feeds.transcripts import sync_folder
from midstory.setup_actions import GITIGNORE_NEEDED
from midstory.setup_actions import (
    CONFIG_TEMPLATE,
    GITIGNORE,  # noqa: F401 - kept importable from here
    MANAGED_FOLDERS,  # noqa: F401
    default_home_path,
    init_home,
    refuse_if_home_exists,
)
from midstory.setup_actions import valid_zone as _valid_zone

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
    refuse_if_home_exists(home)
    vault = args.vault
    managed = args.managed
    if vault is None and not managed:
        if sys.stdin.isatty():
            vault = _ask_notes_folder()
            managed = vault is None
        else:
            raise Refused("Say where your notes are: use --vault PATH for an existing notes folder, or --managed for a new one.")
    done = init_home(home, vault=vault, managed=managed, zone=args.zone)
    opened, notes, zone = done.opened, done.notes, done.zone
    print(f"Your Midstory home is ready: {home}")
    print(f"Your notes folder is: {notes}" + (" (new)" if managed else ""))
    print(f"Time zone: {zone}")
    print(done.git_note)
    print()
    print("What may leave this computer:")
    for line in privacy.report(opened.modules, opened.config).splitlines()[2:]:
        print(("  " + line) if line else "")
    print("Use Wispr Flow's notetaker? Later, run: midstory transcripts wispr setup")
    print("Next steps:")
    print("  1. midstory doctor  (checks that everything is in place)")
    print("  2. midstory demo     (tries Midstory on invented notes; nothing of yours is touched)")
    print("  3. midstory ask      (allow the built-in modules; their jobs start in shadow, so they change nothing yet)")
    print("  4. midstory schedule install   (starts the timers)")
    if home != default_home_path():
        print(f"This home isn't the default one, so add --home {home} to each command, or set MIDSTORY_HOME={home}.")
    return 0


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
        return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60, input="Reply with one word: ready", cwd=work,
                              env={**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"})
    finally:
        shutil.rmtree(work, ignore_errors=True)


_CLAUDE_CACHE: dict[str, tuple[float, list[tuple[bool, str]]]] = {}
CLAUDE_CACHE_SECONDS = 600


def _check_claude(live: bool, cached: bool = False, clock=time.monotonic) -> list[tuple[bool, str]]:
    """`cached` (the Lookout's Setup page) reuses the `claude --version` and `--help` lines for ten minutes in this process."""
    claude = shutil.which("claude")
    if claude is None:
        return _claude_static_lines(None)
    hit = _CLAUDE_CACHE.get(claude) if cached else None
    if hit is not None and clock() - hit[0] < CLAUDE_CACHE_SECONDS:
        lines = list(hit[1])
    else:
        lines = _claude_static_lines(claude)
        if cached:
            _CLAUDE_CACHE[claude] = (clock(), list(lines))
    return _claude_live_line(claude, lines, live)


def _claude_static_lines(claude: str | None) -> list[tuple[bool, str]]:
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
    version = re.sub(r"\s*\(Claude Code\)\s*$", "", v.stdout.strip())  # `claude --version` already ends with "(Claude Code)"
    out.append((True, f"Claude Code {version} is installed." if version else "Claude Code is installed (version unknown)."))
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
    return out


def _claude_live_line(claude: str, out: list[tuple[bool, str]], live: bool) -> list[tuple[bool, str]]:
    if not out[0][0]:  # not installed or not running: nothing more to check
        return out
    if live:
        try:
            r = _live_call(claude)
        except subprocess.TimeoutExpired:
            out.append((False, "The test call to Claude took longer than 60 seconds; check your network, then try again."))
        except (OSError, subprocess.SubprocessError):
            out.append((False, "The test call to Claude couldn't start; check the install."))
        else:
            _o, _c, tools_used, succeeded = parse_stream(r.stdout)
            # StructuredOutput is how `--json-schema` hands back the answer (agents.OUTPUT_TOOL); any other tool call fails the check.
            other_tools = [t for t in tools_used if t != OUTPUT_TOOL]
            if r.returncode == 0 and succeeded and not other_tools:  # a success from Claude itself, with no tool calls
                out.append((True, "The Claude sign-in works (a one-word test call answered)."))
            else:
                cause = failure_cause(r.stdout, r.stderr)
                if cause is None:
                    out.append((False, "The test call to Claude failed; run `claude` once in a terminal and sign in."))
                else:
                    out.append((False, "The test call to Claude failed. " + FAILURE_SENTENCES[cause]))
    else:
        out.append((True, "The Claude sign-in is checked only with `midstory doctor --live`."))
    return out


def collect_doctor(home_path: Path, live: bool = False, cached: bool = False, paths: bool = True) -> list[tuple[bool | None, str, str | None]]:
    """Doctor's lines as (status, text, fix): status True ok, False a problem, None a note (waiting on you, not broken); fix names
    the setup page button that helps ("modules", "timers", "lookout"), or None. `midstory doctor` and the Lookout both use this."""
    results: list[tuple[bool | None, str]] = []
    fixes: dict[str, str] = {}

    def add(item: tuple) -> None:
        results.append((item[0], item[1]))
        if len(item) > 2 and item[2]:
            fixes[item[1]] = item[2]

    def note(text: str, fix: str | None = None) -> None:
        add((None, text, fix))

    if sys.version_info >= (3, 10):
        add((True, f"Python {sys.version_info[0]}.{sys.version_info[1]} is new enough."))
    else:
        add((False, "Python 3.10 or newer is needed; install a newer Python."))
    add((True, "git is installed.") if homegit.git_path() else
        (False, "git isn't installed, so the home keeps no change history; install git (the rest still works)."))

    home = None
    try:
        home = open_home(home_path)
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
                note(f"The {m.name} module is waiting for you to allow it, so its jobs don't run yet: answer it in the Lookout or with `midstory ask`.", "modules")
        _check_secrets(home.path, add)
        missing = _gitignore_missing(home.path)
        if missing:
            lines = "".join(f"{n}\\n" for n in missing)
            note(
                f"The home's .gitignore doesn't list {' and '.join(missing)}, so files kept there could end up in git. "
                f"Fix it with one line, run inside the home: printf '\\n{lines}' >> .gitignore"
            )
        if not _has_notify_private(home.path):
            note(
                "Notifications on your phone may show what a card says. To make them say only that something is waiting, "
                "add these two lines to config.toml in the home: [notify] and private = true"
            )
        if home.config.overridden:
            add((True, "Settings changed by your answers are in force: " + ", ".join(home.config.overridden) + "."))
        if home.config.privacy_dropped:
            add((True, privacy.privacy_note(home.config)))
        if _valid_zone(home.config.zone):
            add((True, f"The time zone {home.config.zone} is valid."))
        else:
            add((False, f'The time zone "{home.config.zone}" is not valid; set zone in [time] to a name such as "Europe/London".'))
        _check_scheduler(home.path, add, note, paths)
        from midstory.feeds import audio as audio_feed

        line = audio_feed.doctor_line(home.path)
        if line is not None:
            results.append(line)
        from midstory.cli import background
        from midstory.feeds import lokalbot as lokalbot_feed
        from midstory.feeds import transcripts as transcripts_feed

        if background.transcripts_app(home.path) == lokalbot_feed.APP:
            results.append(lokalbot_feed.doctor_line(background.transcripts_folder(home.path), transcripts_feed.walk_files))
        from midstory.cli import wispr as wispr_cli

        results.extend(wispr_cli.doctor_results(home, live, cached))

    results.extend(_check_claude(live, cached))
    return [(ok, text, fixes.get(text)) for ok, text in results]


def cmd_doctor(args: argparse.Namespace) -> int:
    bad = 0
    for ok, text, _fix in collect_doctor(args.home, args.live):
        print({True: "ok: ", False: "PROBLEM: ", None: "note: "}[ok] + text)
        bad += ok is False
    print()
    print("Everything is in place." if not bad else f"{bad} thing(s) need attention; the lines marked PROBLEM say what to do.")
    return 0 if not bad else 1


def _has_notify_private(home: Path) -> bool:
    """True when config.toml sets [notify] private (either way); an unreadable file counts as set, so no note is made."""
    try:
        data = config_mod.tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    notify = data.get("notify")
    return isinstance(notify, dict) and "private" in notify


def _gitignore_missing(home: Path) -> list[str]:
    """The lines from GITIGNORE_NEEDED that an existing home's .gitignore lacks ([] when there is no .gitignore at all)."""
    try:
        text = (home / ".gitignore").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    have = {ln.strip().lstrip("/") for ln in text.splitlines()}
    return [n for n in GITIGNORE_NEEDED if n not in have]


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


def _check_scheduler(home: Path, add, note, paths: bool = True) -> None:
    try:
        backend = scheduler.resolve_backend("auto", subprocess.run)
        problems = scheduler.check(backend, lookout=True, **common.scheduler_args(home, backend, installed=True), run=subprocess.run, paths=paths)
    except Exception as e:
        add((False, f"The timers couldn't be checked: {e}"))
        return
    lookout_problems = [p for p in problems if p.startswith("The Lookout service")]
    problems = [p for p in problems if p not in lookout_problems]
    if lookout_problems and all(_NOT_INSTALLED.search(p) for p in lookout_problems):
        note(f"The Lookout isn't set up to run in the background yet: {_install_hint(home)} sets it up.", "lookout")
    else:
        for p in lookout_problems:
            add((False, p, "lookout"))
    if problems and all(_NOT_INSTALLED.search(p) for p in problems):
        note(f"The timers aren't installed yet, so jobs only run when you start them: {_install_hint(home)} sets them up.", "timers")
    elif problems:
        for p in problems:
            add((False, p, "timers"))
    else:
        add((True, f"The timers ({backend}) are installed and current."))
    if not lookout_problems and backend != "cron":
        add((True, "The Lookout service is installed and running."))


def _install_hint(home: Path) -> str:
    if scheduler.owner_of(sys.executable) == "app" and not scheduler.held_by_cli(home):
        return "the Setup tab"
    return "the Setup tab in the Midstory app" if scheduler.held_by_app(home) else "`midstory schedule install`"


_NOT_INSTALLED = re.compile(r"is missing;|has no line for this home;|is not loaded;")


# ------------------------------------------------------------------ demo


def _use_colour() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def _paint(text: str, code: str, colour: bool | None = None) -> str:
    return f"\033[{code}m{text}\033[0m" if (_use_colour() if colour is None else colour) else text


def _show_diff(diff: str, say=print, colour: bool | None = None) -> None:
    for line in diff.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            say(_paint(line, "1", colour))
        elif line.startswith("+"):
            say(_paint(line, "32", colour))
        elif line.startswith("-"):
            say(_paint(line, "31", colour))
        else:
            say(line)


def _snapshot(notes: Path) -> dict[str, bytes | None]:
    out: dict[str, bytes | None] = {}
    for p in sorted(notes.rglob("*")):
        rel = p.relative_to(notes).as_posix()
        if rel != home_mod.CLAIM_FILE:
            out[rel] = None if p.is_dir() else p.read_bytes()
    return out


def _answer(home_path: Path, ask: asks.Ask, option: str, handlers: dict, now: datetime) -> None:
    # On the demo's own clock: the ask was raised on it, so answering on the wall clock finds it expired once the demo's day is a week old.
    asks.answer(home_path, ask.id, option=option, nonce=ask.nonce, via="demo", handlers=handlers, now=now)


def cmd_demo(args: argparse.Namespace) -> int:
    src = data.demo_dir()
    if not (src / "notes").is_dir():
        raise Refused("The demo files are missing from this install; reinstall Midstory.")
    tmp = Path(tempfile.mkdtemp(prefix="midstory-demo-")).resolve()
    try:
        return _demo(tmp, src, assume_yes=args.yes, keep=args.keep, next_step=_demo_next_step(Path(args.home)))
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


def _demo_next_step(home: Path) -> str:
    """The step that fits after the demo: make a home if there is none at `home`, else allow the modules and try a job."""
    home = Path(home).expanduser()
    if not (home / "config.toml").is_file():
        return "Next: midstory init <your home> --vault <your notes folder>"
    where = "" if home.resolve() == default_home_path() else f" --home {shlex.quote(str(home))}"
    return (f"Next: your home at {home} is already set up. Allow the built-in modules with: midstory ask{where}\n"
            f"Then see what a job would do, changing nothing: midstory run meeting-notes.daily --dry-run{where}")


_LOOKOUT_NEXT = ("Next: your home is already set up. Allow the built-in modules under Waiting, then see what a job would do "
                 "with: midstory run meeting-notes.daily --dry-run")


class DemoEnv:
    """A demo home on the invented notes, with the modules allowed: what `_demo` builds before it runs any job."""

    JOBS = [("meeting-notes.daily", "meeting-notes"), ("morning-brief.daily", "morning-brief")]

    def __init__(self, tmp: Path, src: Path, say=print, now: datetime | None = None) -> None:
        self.src = src
        self.notes, self.home_dir, self.cache = tmp / "notes", tmp / "home", tmp / "cache"
        self.now = now or datetime.now(timezone.utc)  # a caller may fix the clock (the demo video does)
        shutil.copytree(src / "notes", self.notes)
        self.home_dir.mkdir(mode=0o700)
        (self.home_dir / "config.toml").write_text(
            CONFIG_TEMPLATE.format(schema=config_mod.SCHEMA, root=json.dumps(str(self.notes)), zone=json.dumps("UTC")),
            encoding="utf-8",
        )
        home_mod.ensure_home_id(self.home_dir)
        home_mod.claim_notes_root(self.notes, self.home_dir)
        shutil.copytree(src / "feeds" / "calendar", self.home_dir / "feeds" / "calendar")
        sync_folder(src / "feeds" / "transcripts", self.home_dir, now=self.now - timedelta(hours=1))
        say(f"Midstory demo: invented notes and a temporary home in {tmp}")
        say("Nothing here is yours, and nothing is sent anywhere: the agent's answers are recorded in advance.")

        self.home = open_home(self.home_dir)
        self.handlers = self.home.handlers()
        approvals.review(self.home_dir, self.home.modules, now=self.now, models=self.home.config.models)
        for ask in asks.list_open(self.home_dir, self.now):
            if ask.action is not None and ask.action.do == "approve_module_change":
                _answer(self.home_dir, ask, "allow", self.handlers, self.now)  # as if you had pressed Allow on the module question
        if any(not approvals.is_approved(self.home_dir, m) for m in self.home.modules.values()):
            raise Refused("The demo's modules could not be allowed; reinstall Midstory.")
        say(f"The built-in modules ({', '.join(sorted(self.home.modules))}) are allowed here, as if you had said yes.")
        for full_id, mid in self.JOBS:
            job = next(j for j in self.home.modules[mid].jobs if j.full_id == full_id)
            jobstate.set_state(self.home_dir, full_id, "ask", prompt_sha256=job.prompt_sha256)

    def run(self, full_id: str) -> runner.RunRecord:
        """Run one demo job on the notes as they are now; it raises an ask and waits for the answer."""
        rec = runner.run_job(self.home_dir, full_id, modules=self.home.modules,
                             adapter=RecordedAdapter(self.src / "recorded" / f"{full_id}.json"), now=self.now, cache_dir=self.cache)
        if rec.status != "ok" or rec.plan is None or rec.ask_id is None:
            raise Refused(f"The demo job {full_id} did not finish: {rec.reason or rec.status}")
        return rec


def _demo(tmp: Path, src: Path, *, assume_yes: bool, keep: bool, say=print, colour: bool | None = None,
          next_step: str | None = None) -> int:
    env = DemoEnv(tmp, src, say)
    notes, home_dir, home, handlers, jobs = env.notes, env.home_dir, env.home, env.handlers, env.JOBS
    before = _snapshot(notes)

    say()
    say("Each job runs on the notes as they are now, shows what it proposes, and waits for your yes (both are set to ask).")
    applied = 0
    for n, (full_id, _) in enumerate(jobs, 1):
        rec = env.run(full_id)
        say()
        say(_paint(f"Step {n}: {full_id} proposes {len(rec.plan.ops)} change(s)", "1", colour))
        for po in rec.plan.ops:
            say(f"  {po.op} {po.path_on_disk}")
            _show_diff(po.diff, say, colour)
        say()
        if assume_yes:
            go = True
        else:
            try:
                go = input("Apply these changes to the demo notes? [y/N] ").strip().lower() in ("y", "yes")
            except EOFError:
                go = False
        _answer(home_dir, asks.get(home_dir, rec.ask_id), "yes" if go else "no", handlers, env.now)  # the same ask path the Lookout uses
        if go:
            applied += 1
            say(f"{full_id}: applied.")
        else:
            say(f"{full_id}: not applied.")

    if not applied:
        say("Nothing was applied. The demo notes are as they were.")
        _finish(tmp, keep, say, next_step)
        return 0

    writer = home.writer()
    changes = writer.history(20)
    say()
    say("What changed in the demo notes:")
    for ch in changes:
        for f in ch.files:
            say(f"  {','.join(f.ops)} {f.path}")
    if _snapshot(notes) == before:
        raise Refused("The demo applied nothing; this is a bug, please report it.")
    say()
    say("Now undo. Every change is reversible, so the writer puts the notes back.")
    for ch in changes:  # newest first
        writer.undo(ch.run_id)
    if _snapshot(notes) != before:
        raise Refused("After the undo the demo notes differ from the start; this is a bug, please report it.")
    say("The demo notes are back exactly as they were.")
    _finish(tmp, keep, say, next_step)
    return 0


def _finish(tmp: Path, keep: bool, say=print, next_step: str | None = None) -> None:
    say()
    if keep:
        say(f"The demo folder is kept at {tmp}. Delete it when you are done.")
    else:
        say("The demo folder is removed.")
    say(next_step or "Next: midstory init <your home> --vault <your notes folder>")


def run_demo_text() -> str:
    """Run the demo in a temporary folder, applying its changes and undoing them, and return what the command prints. For the
    Lookout's Setup page: no questions are asked, no model is called and nothing leaves this computer."""
    src = data.demo_dir()
    if not (src / "notes").is_dir():
        raise Refused("The demo files are missing from this install; reinstall Midstory.")
    tmp = Path(tempfile.mkdtemp(prefix="midstory-demo-")).resolve()
    lines: list[str] = []
    try:
        _demo(tmp, src, assume_yes=True, keep=False, say=lambda text="": lines.append(text), colour=False,
              next_step=_LOOKOUT_NEXT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "\n".join(lines)
