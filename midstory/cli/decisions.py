"""Commands for decisions: list, answer and dismiss asks, and ask to move a job's state."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from midstory import approvals, asks, setup_actions
from midstory.cli import common, home_parent
from midstory.cli.jobs import _plain
from midstory.errors import MidstoryError

SHORT = 6


AskLookup = setup_actions.AskLookup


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
    # A module added since the last tick has no question to allow it yet. Raise it now, as the tick would, so `doctor`'s
    # advice ("answer it with `midstory ask`") works before the timers are installed.
    try:
        approvals.review(home.path, home.modules, now=datetime.now(timezone.utc), models=home.config.models)
    except MidstoryError:
        pass  # doctor reports a broken approvals file; listing still works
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
            if a.action is not None and a.action.do == "apply_proposal":
                print(f"   see the changes with: midstory ask show {a.id[:SHORT]}")
            print(f"   answer with: midstory ask answer {a.id[:SHORT]} OPTION")
        if a.last_error:
            print(f"   Last problem: {a.last_error}")
    print()
    print("To read one in full, with the changes it would make: midstory ask show ID")
    return 0


def _show(args: argparse.Namespace) -> int:
    from midstory.lookout.server import _apply_plan

    home = common.open_home(args.home)
    ask = resolve(home.path, args.id)
    kind = "card" if ask.is_card else ("blocker" if ask.blocks else "question")
    print(_plain(f"[{ask.id[:SHORT]}] {ask.title} ({kind})"))
    if ask.body:
        print(_plain(ask.body))
    for o in ask.options:
        print(_plain(f"- {o.id}: {o.label}" + (" (recommended)" if o.recommended else "")))
    plan = _apply_plan(home.path, ask)  # the same check the Lookout makes: the run's plan must match the question's plan hash
    if plan is None:
        return 0
    state, diffs = plan
    print()
    if state == "bad":
        print("The planned changes for this question could not be shown, so it cannot be approved. Run the job again for a fresh question.")
        return 1
    if not diffs:
        print("No file changes are planned.")
        return 0
    if state == "cut":  # the Lookout sends the person here: this prints the whole change
        print("Part of this change is long; the Lookout cannot show it whole, so read all of it here before you answer.")
    print(f"The changes ({len(diffs)}):")
    for path, diff in diffs:
        print()
        print(_plain(path))
        print(_plain(diff.rstrip("\n")))
    return 0


def _answer(args: argparse.Namespace) -> int:
    home = common.open_home(args.home)
    ask = resolve(home.path, args.id)
    done = asks.answer(
        home.path, ask.id, option=args.option, text=args.text, nonce=ask.nonce, via="cli", handlers=home.handlers()
    )
    print(f'Answered "{done.title}" with {args.option}.')
    action = done.action
    if action is not None and action.do == "apply_proposal" and (args.option == action.on or args.option in action.params.get("also_on", [])):
        run_id = action.params.get("run_id")
        if isinstance(run_id, str) and (home.path / "changes" / run_id / "record.json").is_file():
            print(f"The change was made. To undo it: midstory undo {run_id}")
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
        ask = setup_actions.request_job_state(home, args.job, state, datetime.now(timezone.utc))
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
    w = sub.add_parser("show", help="show one ask in full, with the changes it would make", parents=[home_parent()])
    w.add_argument("id")
    w.set_defaults(func=_show)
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
