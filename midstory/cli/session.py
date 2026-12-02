"""Commands for working inside Claude Code: `today add`, `today where`, `plugin path` and `plugin session-start`.

`today add` is a person-made change, so it goes through the same guarded writer as any job's proposal: the same content checks,
a record before it applies, a line in history, and `midstory undo` puts the bytes back.

`plugin session-start` runs when a Claude Code session opens and its output goes straight into Claude's context. It prints
only words this program wrote, counts and job ids: never a card title, note text, transcript text or a run's error message.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import asks, data, scheduler, status
from midstory.cli import common, home_parent
from midstory.cli.jobs import job_states
from midstory.errors import Refused
from midstory.ids import new_run_id
from midstory.manifest import load_modules
from midstory.policy import WritePolicy
from midstory.proposal import Op, Proposal
from midstory.writer import Writer

MAX_TEXT = 2000
SECTION = "## Added"  # where `today add` puts its lines in a note that has this heading
MODULE = "you"  # the module name on a change the person made; not a job, so no job's kill switch stops it
PLUGIN_DIR = Path(__file__).resolve().parent.parent / "plugin"

_SAFE_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def plugin_dir() -> Path:
    """The plugin folder inside the installed package."""
    return PLUGIN_DIR


# ------------------------------------------------------------------ today


def _daily_folder() -> str:
    """The folder the morning-brief module writes its daily notes to, from that module's manifest."""
    module = load_modules([data.modules_dir() / "morning-brief"])["morning-brief"]
    return module.writes.folders[0][1]


def _template(day: str, line: str) -> str:
    return f"# {day}\n\n## Brief\n\n{SECTION}\n\n{line}\n"


def _today(home: common.Home, now: datetime | None = None) -> tuple[str, str]:
    """(today's date in the home's zone, the note's path relative to the notes folder)."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(ZoneInfo(home.config.zone)).strftime("%Y-%m-%d")
    return day, f"{_daily_folder()}/{day}.md"


def _check_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise Refused("There is nothing to add; give the words to put in today's note.")
    if len(text) > MAX_TEXT:
        raise Refused(f"That is {len(text)} characters; one line can be at most {MAX_TEXT}.")
    if "\n" in text or "\r" in text:
        raise Refused("A line must be on one line; send each line separately.")
    return text


def add_to_today(home_path: Path, text: str, *, now: datetime | None = None, lock_timeout: float = 10.0) -> str:
    """Add one line to today's daily note through the guarded writer. Returns the run id; raises Refused with the plain reason."""
    line = "- " + _check_text(text)
    home = common.open_home(home_path)
    day, path = _today(home, now)
    folder = path.split("/")[0]
    policy = WritePolicy.from_writes(MODULE, {folder: ["create", "append"]})
    writer = Writer(home.path, lock_timeout=lock_timeout)
    run_id = new_run_id()
    summary = "Added a line to today's daily note"

    def proposal(op: Op) -> Proposal:
        return Proposal("midstory.proposal/1", run_id, MODULE, summary, (op,))

    why = "You added this line with midstory today add."
    existing = writer.storage.read(path)
    if existing is None:
        candidates = [Op("create", path, _template(day, line), why)]
    else:
        candidates = [Op("append", path, line, why, under=SECTION), Op("append", path, line, why)]
    first = None
    for op in candidates:
        plan = writer.check(proposal(op), policy)
        if plan.ok:
            writer.apply_approved(proposal(op), policy, plan.plan_sha256)
            return run_id
        first = first or plan
    raise Refused(first.refusals[0].reason)


def _today_add(args: argparse.Namespace) -> int:
    run_id = add_to_today(args.home, args.text)
    print(f"Added to today's note. Run {run_id}.")
    print(f"Undo it with: midstory undo {run_id}")
    return 0


def _today_where(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    _day, path = _today(home)
    print(home.config.notes_root)
    print(Path(home.config.notes_root) / path)
    return 0


# ------------------------------------------------------------------ plugin


def _plugin_path(args: argparse.Namespace) -> int:
    folder = plugin_dir()
    print(folder)
    print()
    print("Add it to Claude Code with these two commands:")
    print(f"  claude plugin marketplace add {folder}")
    print("  claude plugin install midstory@midstory")
    return 0


def _run_quick(argv, **kw):
    """A subprocess with a short timeout; a command that hangs counts as no news, never as a problem."""
    try:
        return subprocess.run(argv, timeout=1.0, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 0, "", "")


def _timer_problems(home: Path) -> list[str]:
    backend = scheduler.resolve_backend("auto", _run_quick)
    return scheduler.check(backend, **common.scheduler_args(home, backend), run=_run_quick)


def session_lines(home_path: Path, now: datetime | None = None) -> list[str]:
    """The lines to show at the start of a session; empty when all is well. Never raises."""
    now = now or datetime.now(timezone.utc)
    try:
        home = common.open_home(home_path)
    except Exception:  # noqa: BLE001 - a broken or missing home is one line, never a failure
        return ["Midstory: the home folder has a problem; run `midstory doctor` and it will explain."]
    lines: list[str] = []
    try:
        waiting = len(asks.list_open(home.path, now))
        if waiting:
            lines.append(f"Midstory: {waiting} {'card is' if waiting == 1 else 'cards are'} waiting on you (midstory ask).")
    except Exception:  # noqa: BLE001
        lines.append("Midstory: the waiting cards could not be read; run `midstory doctor` and it will explain.")
    try:
        health = status.job_health(home.path, job_states(home), now)
        failed = sorted(h.job for h in health if h.failing and _SAFE_ID.match(h.job))
        if failed:
            more = f" and {len(failed) - 3} more" if len(failed) > 3 else ""
            lines.append(f"Midstory: failed their last run: {', '.join(failed[:3])}{more} (midstory status).")
    except Exception:  # noqa: BLE001
        pass
    try:
        if _timer_problems(home.path):
            lines.append("Midstory: the timers are not running, so jobs will not start (midstory doctor will explain).")
    except Exception:  # noqa: BLE001
        pass
    return lines[:3]


def _session_start(args: argparse.Namespace) -> int:
    try:
        for line in session_lines(args.home):
            print(line)
    except Exception:  # noqa: BLE001 - this command must always exit 0
        print("Midstory: something is wrong; run `midstory doctor` and it will explain.")
    return 0


# ------------------------------------------------------------------ registering


def register(subparsers) -> None:
    today = subparsers.add_parser(
        "today", help="add to today's daily note, or find it", description="Work with today's daily note.", parents=[home_parent()]
    )
    today.set_defaults(func=lambda a: today.print_help() or 2)
    sub = today.add_subparsers(dest="today_command", metavar="action")
    add = sub.add_parser(
        "add", help="add one line to today's daily note (undoable)", parents=[home_parent()],
        description="Add one line to today's daily note through the guarded writer. Use -- before text that starts with a dash.",
    )
    add.add_argument("text", metavar="TEXT")
    add.set_defaults(func=_today_add)
    where = sub.add_parser("where", help="print the notes folder and today's note path", parents=[home_parent()])
    where.set_defaults(func=_today_where)

    plugin = subparsers.add_parser(
        "plugin", help="the Claude Code plugin", description="Where the Claude Code plugin is, and its session hook.",
        parents=[home_parent()],
    )
    plugin.set_defaults(func=lambda a: plugin.print_help() or 2)
    sub = plugin.add_subparsers(dest="plugin_command", metavar="action")
    path = sub.add_parser("path", help="print the plugin folder and the commands that add it", parents=[home_parent()])
    path.set_defaults(func=_plugin_path)
    start = sub.add_parser(
        "session-start", help="what Claude Code should know when a session opens (quiet unless it matters)", parents=[home_parent()]
    )
    start.set_defaults(func=_session_start)
