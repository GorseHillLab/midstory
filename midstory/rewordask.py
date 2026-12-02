"""A `shadow` run shown a reword request asks about that one line only (CONTRACTS.md section 2, the spoken-reword paragraph).

The maintainer decided (12-02) that this is the one exception to "shadow first": the person asked for this line to be
reworded, so a trial-stage job that proposed a change confined to that line gets one apply ask for it, and nothing else of the
run is asked or applied. The ask goes through the same kernel path as every apply ask: its own run folder (proposal, plan and
record) so the plan check at answer time, the nonce and undo all work as they do for any proposal. Its title and body are
written here, never the agent's words.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from pathlib import Path

from midstory import asks, itemnotes
from midstory.errors import MidstoryError
from midstory.ids import new_run_id
from midstory.manifest import Module
from midstory.names import fold
from midstory.proposal import SCHEMA as PROPOSAL_SCHEMA, Proposal
from midstory.storage import Plan
from midstory.writer import Writer

KEY_PREFIX = "reword:"
KERNEL_SUMMARY = "Reword one line"
KERNEL_WHY = "The wording you asked for, for one line."


def _lines(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def changes_only_this_line(old_text: str, new_text: str, line_no: int) -> bool:
    """True when the new text differs from the old in exactly one line, and that line is `line_no` (0-based)."""
    old, new = _lines(old_text), _lines(new_text)
    if len(old) != len(new) or not 0 <= line_no < len(old):
        return False
    return [i for i, (a, b) in enumerate(zip(old, new)) if a != b] == [line_no]


def _line_no(storage, request: itemnotes.Request) -> tuple[int, str] | None:
    """(0-based line index, the note's text) of the requested line as the notes hold it now, matched as staging matches it."""
    note = storage.read(request.path)
    if note is None:
        return None
    hits = [
        it for it in itemnotes.list_items(request.path, note.text)
        if it.id.endswith("@" + request.digest) and it.text.rstrip() == request.line.rstrip()
    ]
    return (hits[0].line_no, note.text) if len(hits) == 1 else None


def reword_ask_text(plan: Plan) -> tuple[str, str]:
    """Kernel words only: the folder's name and fixed sentences."""
    from midstory import runner

    folder = runner._folder_word(plan.ops[0].path_on_disk)
    title = f"Reword this line in {folder}?"
    body = f"One line in {folder}, with the change shown. Nothing is changed until you say yes, and you can undo it afterwards."
    return title, body


def raise_reword_ask(home: Path, module: Module, plan: Plan, request_id: str, now: datetime, dedupe_suffix: str = "") -> asks.Ask:
    title, body = reword_ask_text(plan)
    return asks.raise_ask(
        home, module=module.id, title=title, body=body,
        options=[asks.Option("yes", "Reword it", True), asks.Option("no", "Not this wording")],
        action=asks.Action("yes", "apply_proposal", {"run_id": plan.run_id, "plan_sha256": plan.plan_sha256}),
        dedupe_key=f"{KEY_PREFIX}{request_id}:{plan.plan_sha256[:12]}{dedupe_suffix}", now=now,
    )


def _open_ask_for(home: Path, request_id: str, now: datetime) -> asks.Ask | None:
    for a in asks.list_open(home, now):
        if (a.dedupe_key or "").startswith(f"{KEY_PREFIX}{request_id}:"):
            return a
    return None


def has_open_ask(home: Path, request_id: str, now: datetime) -> bool:
    return _open_ask_for(home, request_id, now) is not None


def _still_current(home: Path, module: Module, writer: Writer, ask: asks.Ask) -> bool:
    """True when an open reword ask would still apply as shown (the notes have not moved since it was raised)."""
    from midstory import actions

    try:
        params = ask.action.params if ask.action else {}
        proposal = actions._load_proposal(home, params.get("run_id"))
        return writer.check(proposal, module.writes).plan_sha256 == params.get("plan_sha256")
    except (MidstoryError, OSError, ValueError):
        return False


def raise_for_run(
    home: Path, module: Module, job_full_id: str, parent: Proposal, plan: Plan, writer: Writer,
    request_ids: list[str], now: datetime,
) -> list[str]:
    """For each request the shadow run was shown, one apply ask holding only the op that changes just that line. Returns the
    ids of the asks raised. A request with no such op is left open and nothing is raised for it. Never raises."""
    from midstory import runner

    raised: list[str] = []
    try:
        wanted = {r.id: r for r in itemnotes.open_requests(home, module.id)}
        for rid in request_ids:
            req = wanted.get(rid)
            located = _line_no(writer.storage, req) if req is not None else None
            if req is None or located is None:
                continue
            line_no, note_text = located
            index = next(
                (
                    po.index for po in plan.ops
                    if po.op == "replace" and 0 <= po.index < len(parent.ops)
                    and fold(parent.ops[po.index].path) == fold(req.path)
                    and changes_only_this_line(note_text, parent.ops[po.index].content, line_no)
                ),
                None,
            )
            if index is None:
                continue
            existing = _open_ask_for(home, rid, now)
            if existing is not None:
                if _still_current(home, module, writer, existing):
                    continue  # the person has not answered the one already asked
                asks.withdraw(home, module=module.id, key_prefix=f"{KEY_PREFIX}{rid}:", keep="", now=now)
            op = dataclasses.replace(parent.ops[index], why=KERNEL_WHY)
            derived_id = new_run_id(now)
            derived = Proposal(PROPOSAL_SCHEMA, derived_id, module.id, KERNEL_SUMMARY, (op,))
            derived_plan = writer.check(derived, module.writes)
            if derived_plan.refusals or len(derived_plan.ops) != 1:
                continue
            ask = raise_reword_ask(home, module, derived_plan, rid, now)
            rec = runner.RunRecord(derived_id, job_full_id, module.id, "ask", "ok", None, now, now, ops=1, ask_id=ask.id).to_dict()
            rec.update(derived_from=parent.run_id, reword_request=rid)
            base = Path(home) / "runs" / derived_id
            runner.write_json(base / "proposal.json", derived.to_dict())
            runner.write_json(base / "plan.json", runner.plan_to_dict(derived_plan))
            runner.write_json(base / "record.json", rec)
            itemnotes.note_ask(home, rid, ask.id)
            raised.append(ask.id)
    except (MidstoryError, OSError, ValueError):
        pass
    return raised


def settle(home: Path, now: datetime) -> None:
    """Close, as declined, each open request whose reword ask the person answered no. Never raises."""
    try:
        for req in itemnotes.open_requests(home):
            for ask_id in itemnotes.asked_ids(home, req.id):
                a = asks.get(home, ask_id)
                if a is not None and a.answer is not None and a.answer.option == "no" and not a.answer.dismissed:
                    itemnotes.close_request(home, req.id, "declined", now)
                    break
    except (MidstoryError, OSError, ValueError):
        pass
