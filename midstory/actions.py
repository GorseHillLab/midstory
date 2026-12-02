"""Ask actions (CONTRACTS.md section 5): what answering or expiring an ask does, from the kernel's fixed list.

`handlers(home, modules)` returns the dictionary `asks.answer` and `asks.expire` take. Each handler runs while the writer lock
is held. A handler that raises leaves the ask open with the reason.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from midstory import approvals, asks, itemnotes, jobstate, overrides, rewordask, runner
from midstory import config as config_mod
from midstory.errors import PlanStale, ProposalError, Refused
from midstory.ids import is_run_id
from midstory.manifest import Module
from midstory.proposal import Proposal
from midstory.writer import Writer

Handler = Callable[[asks.Ask, asks.Action], None]


def _find_module(modules: dict[str, Module], module_id: str) -> Module:
    m = modules.get(module_id)
    if m is None:
        raise Refused("The module that made this proposal isn't installed any more, so nothing was applied.")
    return m


def _load_proposal(home: Path, run_id: object) -> Proposal:
    if not is_run_id(run_id):
        raise Refused("This ask doesn't name a valid run, so nothing was applied.")
    try:
        data = json.loads((Path(home) / "runs" / run_id / "proposal.json").read_text(encoding="utf-8"))
        return Proposal.load(data)
    except (OSError, ValueError, ProposalError):
        raise Refused("The saved proposal for this run is missing or unreadable, so nothing was applied.") from None


def _left_as_found(home: Path, run_id: str) -> str:
    """The notes a rolled-back write left as the person had them, as one short phrase ("" when none).

    Cards never show paths and must pass the card rules, so the names are cleaned, cut short and capped at three."""
    from midstory import status

    try:
        data = json.loads((home / "changes" / run_id / "journal.json").read_text(encoding="utf-8"))
        phrase = status._left_titles(data)
    except (OSError, ValueError, AttributeError):
        return ""
    # A title can still read as a file name or an id (such as "index.md"); then say it plainly rather than lose the card.
    return "some notes" if phrase and asks.text_problem(phrase) else phrase


def handlers(home: Path, modules: dict[str, Module], now: Callable[[], datetime] | None = None) -> dict[str, Handler]:
    home = Path(home)
    clock = now or (lambda: datetime.now(timezone.utc))

    def apply_proposal(ask: asks.Ask, action: asks.Action) -> None:
        run_id = action.params.get("run_id")
        sha = action.params.get("plan_sha256")
        proposal = _load_proposal(home, run_id)
        module = _find_module(modules, proposal.module)
        try:
            record = runner.read_record(home, run_id)
        except (OSError, ValueError):
            raise Refused("The record of this run is missing, so nothing was applied.") from None
        if record.get("discarded"):
            raise Refused("This proposal was discarded, so nothing was applied.")
        if record.get("applied"):
            raise Refused("This proposal was already applied.")
        writer = Writer(home)
        try:
            writer.apply_approved(proposal, module.writes, str(sha))
        except PlanStale:
            if (home / "changes" / run_id).exists():
                # The notes changed during the write itself. The run's change record now exists, so a second ask for
                # this run could never be applied. Nothing was written: drop the run and say to run the job again.
                runner.update_record(home, run_id, discarded=True)
                left = _left_as_found(home, run_id)
                if left:
                    title = f"{module.name}: some notes were left as you edited them"
                    body = (
                        "A note changed while Midstory was filing these changes, so the filing was stopped and put back, "
                        "except for notes you had edited meanwhile. Those still hold Midstory's text next to yours: "
                        + left
                        + ". The change can still be undone from the history; it will ask you to confirm because of your edits. "
                        "This proposal was dropped; run the job again if you still want it."
                    )
                else:
                    title = f"{module.name}: your notes changed, so nothing was filed"
                    body = (
                        "A note changed while Midstory was filing these changes, so nothing was changed and this "
                        "proposal was dropped. Run the job again, or wait for it to run on its schedule."
                    )
                asks.add_card(
                    home,
                    module=module.id,
                    title=title[:79],
                    body=body,
                    dedupe_key=f"stale-write:{run_id}",
                    now=clock(),
                )
                return
            plan = writer.check(proposal, module.writes)
            if not plan.ok:
                raise Refused(
                    "The notes changed since this was proposed and the changes can't be made any more, so nothing was applied."
                ) from None
            # Nothing was applied. Keep the new plan on the run and ask again about it.
            runner.write_json(Path(home) / "runs" / run_id / "plan.json", runner.plan_to_dict(plan))
            if rewordask.request_ids_of(record):  # a question about reworded lines stays a question about them
                new = rewordask.raise_reword_ask(home, module, plan, rewordask.request_ids_of(record), clock(), dedupe_suffix="r")
            else:
                new = runner.raise_apply_ask(home, module, plan, clock(), dedupe_suffix=f":{plan.plan_sha256[:12]}")
            runner.update_record(home, run_id, plan_sha256=plan.plan_sha256, ask_id=new.id, applied=False)
            return
        runner.update_record(home, run_id, applied=True, ask_id=ask.id)
        for rid in rewordask.request_ids_of(record):  # the lines the person asked about were reworded: the requests are used
            itemnotes.close_request(home, rid, "used", clock())

    def discard_proposal(ask: asks.Ask, action: asks.Action) -> None:
        run_id = action.params.get("run_id")
        if not is_run_id(run_id):
            raise Refused("This ask doesn't name a valid run.")
        try:
            runner.update_record(home, run_id, discarded=True)
        except (OSError, ValueError):
            return  # the record is already gone; there is nothing left to discard

    def decline_proposal(ask: asks.Ask, action: asks.Action) -> None:
        """A no to an apply ask: if it was the question about reworded lines, the person declined that wording, so the
        requests close. Nothing for an ordinary run. Never raises."""
        try:
            run_id = action.params.get("run_id")
            if is_run_id(run_id):
                for rid in rewordask.request_ids_of(runner.read_record(home, run_id)):
                    itemnotes.close_request(home, rid, "declined", clock())
        except (OSError, ValueError, AttributeError):
            pass

    def set_job_state(ask: asks.Ask, action: asks.Action) -> None:
        full_id, state = action.params.get("job"), action.params.get("state")
        by_option = action.params.get("states")  # an ask whose options choose the state: {"ask": "ask", "live": "live"}
        if isinstance(by_option, dict):
            state = by_option.get(action.on)
        found = runner.find_job(modules, full_id) if isinstance(full_id, str) else None
        if found is None:
            raise Refused("This ask names a job that isn't installed, so nothing was changed.")
        if state not in jobstate.STATES:
            raise Refused("This ask names a state a job can't be in, so nothing was changed.")
        asked = action.params.get("prompt_sha256")
        if asked is not None and asked != found[1].prompt_sha256:
            raise Refused("The job's prompt changed after this was asked, so nothing was changed. Ask again to confirm the new prompt.")
        jobstate.set_state(home, full_id, state, prompt_sha256=found[1].prompt_sha256)

    def set_setting(ask: asks.Ask, action: asks.Action) -> None:
        params = action.params
        if params.get("setting") == "privacy":
            # The runner's privacy ask: let each named kind also go to the named destination.
            kinds, dest = params.get("kinds"), params.get("destination")
            exact = params.get("destinations")  # the Privacy page's question: exactly these places (may be none)
            if isinstance(exact, list) and all(d in ("claude", "local") for d in exact) and isinstance(kinds, list) and kinds:
                dest = None
            elif not isinstance(kinds, list) or not kinds or dest not in ("claude", "local"):
                raise Refused("This ask doesn't say which data may go where, so nothing was changed.")
            cfg = config_mod.load(home)
            asked = params.get("file")  # what config.toml listed for each kind when the question was raised
            if not isinstance(asked, dict):
                raise Refused("This question is from an older Midstory and can't be checked against your settings, so nothing was changed. Ask again.")
            for kind in kinds:
                if not isinstance(kind, str):
                    raise Refused("This ask names data in a form Midstory doesn't know, so nothing was changed.")
                now_in_file = cfg.privacy_file.get(kind)
                if asked.get(kind) != (None if now_in_file is None else sorted(now_in_file)):
                    raise Refused(
                        "Your privacy settings in config.toml changed after this was asked, so nothing was changed. "
                        "The stricter setting wins; ask again if you still want to allow it."
                    )
            for kind in kinds:
                allowed = sorted(set(exact)) if dest is None else sorted(set(cfg.allowed_destinations(kind)) | {dest})
                in_file = cfg.privacy_file.get(kind)
                overrides.set_override(
                    home, f"privacy.{kind}", allowed, now=clock(), file_value=None if in_file is None else list(in_file)
                )
            return
        overrides.set_setting(home, {k: params.get(k) for k in ("key", "value")})

    def approve_module_change(ask: asks.Ask, action: asks.Action) -> None:
        approvals.approve_module_change(home, modules, dict(action.params))

    return {
        "apply_proposal": apply_proposal,
        "discard_proposal": discard_proposal,
        "decline_proposal": decline_proposal,
        "set_job_state": set_job_state,
        "set_setting": set_setting,
        "approve_module_change": approve_module_change,
    }
