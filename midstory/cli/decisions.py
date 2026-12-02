"""Commands for decisions: list, answer and dismiss asks, and ask to move a job's state."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from midstory import asks
from midstory.cli import common, home_parent
from midstory.errors import MidstoryError
from midstory.runner import find_job

SHORT = 6


class AskLookup(MidstoryError):
    """The id given doesn't name exactly one open ask."""


def resolve(home, text: str) -> asks.Ask:
    """The open ask a full id or a short id (the first 6 characters or more) names."""
    open_asks = asks.list_open(home)
    text = text.strip().lower()
    hits = [a for a in open_asks if a.id == text] or [a for a in open_asks if text and a.id.startswith(text)]
    if not hits:
        raise AskLookup("No open ask has that id; list them with: midstory ask")
    if len(hits) > 1:
        raise AskLookup("More than one open ask starts with that; use more characters of the id.")
    return hits[0]


def _list(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    items = asks.list_open(home.path)
    if not items:
        print("Nothing is waiting on you.")
        return 0
    for n, a in enumerate(items, 1):
        kind = "card" if a.is_card else ("blocker" if a.blocks else "question")
        print(f"{n}. [{a.id[:SHORT]}] {a.title} ({kind})")
        if a.body:
            print(f"   {a.body}")
        for o in a.options:
            mark = " (recommended)" if o.recommended else ""
            print(f"   - {o.id}: {o.label}{mark}")
        if a.is_card:
            print(f"   dismiss with: midstory ask dismiss {a.id[:SHORT]}")
        else:
            print(f"   answer with: midstory ask answer {a.id[:SHORT]} OPTION")
        if a.last_error:
            print(f"   Last problem: {a.last_error}")
    return 0


def _answer(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    ask = resolve(home.path, args.id)
    done = asks.answer(
        home.path, ask.id, option=args.option, text=args.text, nonce=ask.nonce, via="cli", handlers=home.handlers()
    )
    print(f'Answered "{done.title}" with {args.option}.')
    return 0


def _dismiss(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    ask = resolve(home.path, args.id)
    done = asks.dismiss(home.path, ask.id)
    print(f'Dismissed "{done.title}".')
    return 0


def _move(state: str):
    def run(args: argparse.Namespace) -> int:
        home = common.open_home(args.home)
        found = find_job(home.modules, args.job)
        if found is None:
            raise AskLookup(f"There is no job called {args.job}; check the name.")
        module, job = found
        if state == "live":
            body = "The job would then make its simple changes without asking each time. You can undo every change."
        elif state == "ask":
            body = "The job would then propose its changes and ask you before filing each set. You can undo every change."
        else:
            body = "The job would then only keep its proposals and change nothing."
        title = f"Have {module.name} {job.id} ask before each change?" if state == "ask" else f"Move {module.name} {job.id} to {state}?"
        label = "Yes, ask me each time" if state == "ask" else f"Move to {state}"
        ask = asks.raise_ask(
            home.path,
            module=module.id,
            title=title,
            body=body,
            options=[asks.Option("yes", label), asks.Option("no", "Leave it", True)],
            action=asks.Action("yes", "set_job_state", {"job": job.full_id, "state": state, "prompt_sha256": job.prompt_sha256}),
            dedupe_key=f"job-state:{job.full_id}:{state}:{job.prompt_sha256[:16]}",
            now=datetime.now(timezone.utc),
        )
        print(f"A question is waiting in the Lookout or with: midstory ask (ask {ask.id[:SHORT]}).")
        return 0

    return run


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "ask", help="list or answer open asks", description="List open asks, or answer, dismiss or raise one.",
        parents=[home_parent()],
    )
    p.set_defaults(func=_list)
    sub = p.add_subparsers(dest="ask_command", metavar="action")
    a = sub.add_parser("answer", help="answer an ask", parents=[home_parent()])
    a.add_argument("id")
    a.add_argument("option")
    a.add_argument("--text", default=None)
    a.set_defaults(func=_answer)
    d = sub.add_parser("dismiss", help="dismiss an information card", parents=[home_parent()])
    d.add_argument("id")
    d.set_defaults(func=_dismiss)
    for name, state, text in (("live", "live", "ask to let a job file its changes without asking"),
                              ("confirm", "ask", "ask to have a job ask you before each change"),
                              ("shadow", "shadow", "ask to move a job back to shadow (it proposes, changes nothing)")):
        s = sub.add_parser(name, help=text, parents=[home_parent()])
        s.add_argument("job", help="the job, as module.job")
        s.set_defaults(func=_move(state))
