"""`midstory report`: write a problem report that is safe to send (see midstory/report.py)."""

from __future__ import annotations

import argparse
from pathlib import Path

from midstory import report
from midstory.cli import home_parent


def cmd_report(args: argparse.Namespace) -> int:
    text = report.build(args.home)
    path = report.write(text, args.out if args.out is not None else report.default_path(args.home))
    print(f"Report written to: {path}")
    print()
    print(report.summary(text))
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "report", help="write a problem report that is safe to send", parents=[home_parent()],
        description="Write one plain-text problem report with no notes, names, links, addresses or paths in it.",
    )
    p.add_argument("--out", type=Path, default=None, metavar="FILE", help="where to write it (default: the home's logs folder)")
    p.set_defaults(func=cmd_report)
