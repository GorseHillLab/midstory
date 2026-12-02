"""`midstory dev`: read what a hands-on tester sees (see midstory/devlog.py).

`dev log` prints the app's, the pages', the Lookout's and the timer's logs together in time order, each line marked with where
it came from. `dev status` says whether dev mode is on and why. Neither changes anything.
"""

from __future__ import annotations

import argparse
import sys

from midstory import devlog
from midstory.cli import home_parent
from midstory.errors import MidstoryError


def cmd_log(args: argparse.Namespace) -> int:
    since = None
    if args.since is not None:
        try:
            since = devlog.parse_since(args.since)
        except ValueError as exc:
            raise MidstoryError(f"--since: {exc}.") from None
    print(devlog.NOT_INSTRUCTIONS, flush=True)  # the build session reads these lines; they are data, whoever wrote them
    if args.follow:
        try:
            devlog.follow(args.home, lambda line: print(line, flush=True), since=since)
        except KeyboardInterrupt:
            return 0
        return 0
    lines = devlog.merged(args.home, since)
    for e in lines:
        print(e.render())
    if not lines:
        print("No log lines yet. Dev mode writes them: run `midstory dev status` to see whether it is on.", file=sys.stderr)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    on, why = devlog.status(args.home)
    print(f"Dev mode is {'on' if on else 'off'}: {why}.")
    logs = args.home / "logs"
    for s in devlog.SOURCES:
        p = logs / f"{s}.log"
        print(f"  {s}.log: {'present' if p.is_file() else 'not written yet'}")
    from midstory import scheduler

    record = scheduler.read_service(args.home)
    if record is not None:
        print(f"  the installed services {'carry' if record.get('dev') else 'do not carry'} {devlog.ENV}=1")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "dev", help="read the logs a hands-on tester's screens leave (dev mode)", parents=[home_parent()],
        description="Dev mode lets the build read what a tester sees: the Mac app's alerts and banners, the pages' problems and "
                    "actions. It is on with MIDSTORY_DEV=1, for an unsigned Mac app build, or with "
                    "`defaults write org.midstory.Midstory devMode -bool YES`.",
    )
    p.set_defaults(func=cmd_status)
    sub = p.add_subparsers(dest="dev_command", metavar="action")
    log = sub.add_parser("log", help="print app.log, ui.log, lookout.log and tick.log together, in time order", parents=[home_parent()])
    log.add_argument("--follow", "-f", action="store_true", help="keep running and print new lines as they come")
    log.add_argument("--since", default=None, metavar="TIME", help="only lines from the last TIME (90s, 10m, 2h, 1d)")
    log.set_defaults(func=cmd_log)
    st = sub.add_parser("status", help="say whether dev mode is on, and why", parents=[home_parent()])
    st.set_defaults(func=cmd_status)
