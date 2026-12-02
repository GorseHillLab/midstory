"""Commands that run jobs and report on them: run, undo, status, privacy."""

from __future__ import annotations

import argparse
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from midstory import jobstate, privacy, runner, status
from midstory.agents import RecordedAdapter
from midstory.cli import common, home_parent
from midstory.cli.common import Home
from midstory.errors import Refused
from midstory.runner import run_job

_STATUS_WORDS = {
    "ok": "ran as planned",
    "stopped": "was stopped before it started",
    "failed": "failed",
    "refused": "was refused by the writer",
    "blocked_privacy": "was blocked by your privacy settings",
    "timed_out": "ran out of time",
}

_WAITING = "A question is waiting for you (ask {short}). Answer it in the Lookout or with: midstory ask"


def job_states(home: Home) -> dict[str, str]:
    """Full job id -> state, for every job of every module."""
    return {j.full_id: jobstate.get_state(home.path, j.full_id) for m in home.modules.values() for j in m.jobs}


def _plain(text: str) -> str:
    """Text for the screen: any control character other than tab and newline becomes a visible `?` (a second line of defence)."""
    return "".join("?" if unicodedata.category(c) == "Cc" and c not in "\t\n" else c for c in text)


def _show(text: str) -> None:
    print(_plain(text))


def _run(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    adapter = RecordedAdapter(args.recorded) if args.recorded else home.adapter()
    rec = run_job(home.path, args.job, modules=home.modules, adapter=adapter, dry_run=args.dry_run)
    print(f"{args.job} {_STATUS_WORDS.get(rec.status, rec.status)}.")
    if rec.reason:
        _show(rec.reason)
    if rec.status in ("failed", "timed_out") and runner.log_path(home.path, rec.run_id).is_file():
        print(f"The agent's log: {runner.log_path(home.path, rec.run_id)}")
    if rec.status == "ok":
        print(f"State: {rec.state}. Proposed {rec.ops} change{'' if rec.ops == 1 else 's'}.")
        if args.dry_run:
            print("This was a dry run: nothing was saved or changed.")
            if rec.plan is not None:
                for po in rec.plan.ops:
                    print()
                    _show(po.diff.rstrip("\n"))
        elif rec.applied:
            print(f"The changes were made. Undo them with: midstory undo {rec.run_id}")
        elif rec.ask_id:
            print(_WAITING.format(short=rec.ask_id[:6]))
        elif rec.state == "shadow":
            print("The job is in shadow, so the proposal was kept and nothing was changed.")
    elif rec.ask_id:
        print(_WAITING.format(short=rec.ask_id[:6]))
    return 0 if rec.status == "ok" else 1


def _newest_undoable(home: Home) -> str:
    changes = home.writer().history(10_000)
    undone = {c.undoes for c in changes if c.kind == "undo" and c.undoes}
    for c in changes:  # newest first
        if c.kind == "apply" and c.run_id not in undone:
            return c.run_id
    raise Refused("There is no change to undo.")


def _undo(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    run_id = args.run_id or _newest_undoable(home)
    change = home.writer().undo(run_id, args.force)
    print(f"Undone: {run_id}. Put back:")
    for f in change.files:
        print(f"  {f.path}")
    if not change.files:
        print("  (no files)")
    return 0


def _status(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    s = status.summary(home.path, job_states(home), datetime.now(timezone.utc))
    print(status.render_text(s), end="")
    first = next((h.job for h in s.jobs if h.never_run), None)
    if first is not None:
        print()
        print(f"{first} has never run. Run a job now with: midstory run JOB")
        print(f"To see what it would change without changing anything: midstory run {first} --dry-run")
    return 0


def _privacy(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    print(privacy.report(home.modules, home.config, wispr=privacy.wispr_set_up(home.path)), end="")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("run", help="run one job now", description="Run one job now.", parents=[home_parent()])
    p.add_argument("job", help="the job, as module.job")
    p.add_argument("--dry-run", action="store_true", help="show the diffs and change nothing")
    p.add_argument("--recorded", type=Path, default=None, metavar="FILE", help="use a recorded answer instead of Claude")
    p.set_defaults(func=_run)

    p = subparsers.add_parser(
        "undo", help="undo the changes of one run",
        description="Undo a run's changes (default: the newest not yet undone).", parents=[home_parent()],
    )
    p.add_argument("run_id", nargs="?", default=None)
    p.add_argument("--force", action="store_true", help="undo even if notes changed since")
    p.set_defaults(func=_undo)

    p = subparsers.add_parser("status", help="show job state, recent runs and failures", parents=[home_parent()])
    p.set_defaults(func=_status)

    p = subparsers.add_parser(
        "privacy", help="show what data may leave this computer, and to which models", parents=[home_parent()]
    )
    p.set_defaults(func=_privacy)
