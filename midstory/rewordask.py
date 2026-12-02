"""A `shadow` run shown reword requests asks about the requested lines only, one ask per note (CONTRACTS.md section 2, the
spoken-reword paragraph).

The maintainer decided (12-02) that this is the one exception to "shadow first": the person asked for these lines to be
reworded, so a trial-stage job that proposed a change confined to the requested lines of a note gets one apply ask for that
note, and nothing else of the run is asked or applied. The ask goes through the same kernel path as every apply ask: its own
run folder (proposal, plan and record) so the plan check at answer time, the nonce and undo all work as they do for any
proposal. Its title and body are written here, never the agent's words.
"""

from __future__ import annotations

import dataclasses
import re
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
KERNEL_SUMMARY = "Reword requested lines"
KERNEL_WHY = "The wording you asked for."
_SEP = re.compile(r"(\r\n|\r|\n)")


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")  # the last element is what follows the final newline


def changed_lines(old_text: str, new_text: str) -> list[int] | None:
    """The 0-based indexes of the lines that differ, or None when the two texts have a different number of lines."""
    old, new = _lines(old_text), _lines(new_text)
    if len(old) != len(new):
        return None
    return [i for i, (a, b) in enumerate(zip(old, new)) if a != b]


def changes_only_this_line(old_text: str, new_text: str, line_no: int) -> bool:
    """True when the new text differs from the old in exactly one line, and that line is `line_no` (0-based)."""
    return changed_lines(old_text, new_text) == [line_no] and 0 <= line_no < len(_lines(old_text))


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


def _merge(note_text: str, contents: list[str]) -> str | None:
    """The note with the changed lines of every op put in, each line ending kept as the note has it. None when two ops give
    one line different words."""
    parts = _SEP.split(note_text)  # line, separator, line, ..., line
    chosen: dict[int, str] = {}
    for content in contents:
        new = _lines(content)
        for i in changed_lines(note_text, content) or []:
            if i in chosen and chosen[i] != new[i]:
                return None
            chosen[i] = new[i]
    for i, text in chosen.items():
        parts[2 * i] = text
    return "".join(parts)


def reword_ask_text(plan: Plan, count: int = 1) -> tuple[str, str]:
    """Kernel words only: the folder's name and fixed sentences."""
    from midstory import runner

    folder = runner._folder_word(plan.ops[0].path_on_disk)
    if count == 1:
        title, what = f"Reword this line in {folder}?", f"One line in {folder}"
    else:
        title, what = f"Reword these {count} lines in {folder}?", f"{count} lines in {folder}"
    return title, f"{what}, with the change shown. Nothing is changed until you say yes, and you can undo it afterwards."


def request_ids_of(record: dict) -> list[str]:
    """The requests a derived run's record covers (an older record holds one, under `reword_request`)."""
    ids = record.get("reword_requests")
    if isinstance(ids, list):
        return [i for i in ids if isinstance(i, str)]
    one = record.get("reword_request")
    return [one] if isinstance(one, str) else []


def raise_reword_ask(
    home: Path, module: Module, plan: Plan, request_ids: list[str] | str, now: datetime, dedupe_suffix: str = "",
) -> asks.Ask:
    ids = [request_ids] if isinstance(request_ids, str) else list(request_ids)
    title, body = reword_ask_text(plan, len(ids))
    return asks.raise_ask(
        home, module=module.id, title=title, body=body,
        options=[asks.Option("yes", "Reword it" if len(ids) == 1 else "Reword them", True), asks.Option("no", "Not this wording")],
        action=asks.Action("yes", "apply_proposal", {"run_id": plan.run_id, "plan_sha256": plan.plan_sha256}),
        dedupe_key=f"{KEY_PREFIX}{'+'.join(sorted(ids))}:{plan.plan_sha256[:12]}{dedupe_suffix}", now=now,
    )


def _ids_in_key(key: str | None) -> set[str]:
    key = key or ""
    return set(key[len(KEY_PREFIX):].split(":", 1)[0].split("+")) if key.startswith(KEY_PREFIX) else set()


def _open_asks_for(home: Path, request_ids: set[str], now: datetime) -> list[asks.Ask]:
    return [a for a in asks.list_open(home, now) if _ids_in_key(a.dedupe_key) & request_ids]


def has_open_ask(home: Path, request_id: str, now: datetime) -> bool:
    return bool(_open_asks_for(home, {request_id}, now))


def withdraw_for(home: Path, module_id: str, request_id: str, now: datetime) -> None:
    """Close, unanswered, any open reword question that covers this request."""
    for a in _open_asks_for(home, {request_id}, now):
        asks.withdraw(home, module=module_id, key_prefix=a.dedupe_key or "", keep="", now=now)


def _still_current(home: Path, module: Module, writer: Writer, ask: asks.Ask) -> bool:
    """True when an open reword ask would still apply as shown (the notes have not moved since it was raised)."""
    from midstory import actions

    try:
        params = ask.action.params if ask.action else {}
        proposal = actions._load_proposal(home, params.get("run_id"))
        return writer.check(proposal, module.writes).plan_sha256 == params.get("plan_sha256")
    except (MidstoryError, OSError, ValueError):
        return False


def _note_ops(parent: Proposal, plan: Plan, path: str) -> list[int]:
    return [
        po.index for po in plan.ops
        if po.op == "replace" and 0 <= po.index < len(parent.ops) and fold(parent.ops[po.index].path) == fold(path)
    ]


def _covered_for_note(parent: Proposal, plan: Plan, path: str, text: str, requested: dict[int, str]):
    """(merged text, ids of the requests it rewords) for one note, or None when nothing is to be asked: every replace of this
    note stays inside the requested lines (same number of lines), and at least one requested line changes."""
    contents: list[str] = []
    for index in _note_ops(parent, plan, path):
        content = parent.ops[index].content
        changed = changed_lines(text, content)
        if changed is None or not set(changed) <= set(requested):
            return None  # it adds or removes a line, or changes one nobody asked about: nothing for this note
        if changed:
            contents.append(content)
    merged = _merge(text, contents) if contents else None
    if merged is None:
        return None
    done = set(changed_lines(text, merged) or [])
    return merged, [rid for line, rid in sorted(requested.items()) if line in done]


def raise_for_run(
    home: Path, module: Module, job_full_id: str, parent: Proposal, plan: Plan, writer: Writer,
    request_ids: list[str], now: datetime,
) -> list[str]:
    """For each note with requests the shadow run was shown, one apply ask holding the change to its requested lines. Returns
    the ids of the asks raised. A note whose changes go beyond its requested lines, or that has none, gets nothing and its
    requests stay open. Never raises."""
    from midstory import runner

    raised: list[str] = []
    try:
        wanted = {r.id: r for r in itemnotes.open_requests(home, module.id)}
        by_note: dict[str, tuple[str, str, dict[int, str]]] = {}  # folded path -> (path, text, {line: request id})
        for rid in request_ids:
            req = wanted.get(rid)
            located = _line_no(writer.storage, req) if req is not None else None
            if req is None or located is None:
                continue
            entry = by_note.setdefault(fold(req.path), (req.path, located[1], {}))
            entry[2].setdefault(located[0], rid)  # two requests for one line: the first stands
        for path, text, requested in by_note.values():
            found = _covered_for_note(parent, plan, path, text, requested)
            if found is None:
                continue
            merged, rids = found
            existing = _open_asks_for(home, set(rids), now)
            if existing:
                if all(_still_current(home, module, writer, a) for a in existing):
                    continue  # the person has not answered the one already asked
                for a in existing:
                    asks.withdraw(home, module=module.id, key_prefix=a.dedupe_key or "", keep="", now=now)
            source = _note_ops(parent, plan, path)[0]
            op = dataclasses.replace(parent.ops[source], content=merged, why=KERNEL_WHY)
            derived_id = new_run_id(now)
            derived = Proposal(PROPOSAL_SCHEMA, derived_id, module.id, KERNEL_SUMMARY, (op,))
            derived_plan = writer.check(derived, module.writes)
            if derived_plan.refusals or len(derived_plan.ops) != 1:
                continue
            ask = raise_reword_ask(home, module, derived_plan, rids, now)
            rec = runner.RunRecord(derived_id, job_full_id, module.id, "ask", "ok", None, now, now, ops=1, ask_id=ask.id).to_dict()
            rec.update(derived_from=parent.run_id, reword_requests=rids)
            base = Path(home) / "runs" / derived_id
            runner.write_json(base / "proposal.json", derived.to_dict())
            runner.write_json(base / "plan.json", runner.plan_to_dict(derived_plan))
            runner.write_json(base / "record.json", rec)
            raised.append(ask.id)
    except (MidstoryError, OSError, ValueError):
        pass
    return raised
