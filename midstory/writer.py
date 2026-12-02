"""The one guarded writer: the kernel's front door to notes (CONTRACTS.md section 2).

No job writes notes except through this module. It loads the home's config, builds the file storage backend, and offers
`check`, `apply_approved`, `undo`, `history`, `recover` and `prune`. Module manifests are not loaded here yet; the caller
passes the `WritePolicy`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from midstory import config as config_mod, homegit
from midstory.errors import PlanStale, Refused
from midstory.ids import is_run_id
from midstory.policy import WritePolicy
from midstory.proposal import Proposal
from midstory.storage import Change, Plan
from midstory.storage.files import FileStorage


class Writer:
    def __init__(
        self, home: Path, lock_timeout: float = 60.0, clock: Callable[[], datetime] | None = None
    ) -> None:
        self.home = Path(home)
        cfg = config_mod.load(self.home)
        self.storage = FileStorage(cfg.notes_root, self.home, lock_timeout=lock_timeout, clock=clock)

    def check(self, proposal: Proposal, policy: WritePolicy) -> Plan:
        """Check a proposal against the policy and the notes as they are now. Changes nothing."""
        return self.storage.check(proposal, policy)

    def apply_approved(self, proposal: Proposal, policy: WritePolicy, plan_sha256: str, via: str | None = None) -> Change:
        """Apply what the person approved: check again now, and refuse with PlanStale if the plan is no longer the approved one."""
        plan = self.storage.check(proposal, policy)
        if plan.plan_sha256 != plan_sha256:
            raise PlanStale("The notes or the rules changed since you approved this, so nothing was applied; it needs a new check.")
        change = self.storage.apply(plan, via=via)
        self._record(change)
        return change

    def undo(self, run_id: str, force: bool = False) -> Change:
        if not is_run_id(run_id):
            raise Refused("That is not a valid run id.")
        change = self.storage.undo(run_id, force)
        self._record(change)
        return change

    def _record(self, change: Change) -> None:
        """Commit the change's record in the home's git (does nothing if the home isn't a git repo; never raises)."""
        homegit.commit(self.home, [self.home / "changes" / change.run_id / "record.json"], f"{change.kind} {change.run_id}: {change.summary}"[:200])

    def history(self, n: int = 20) -> list[Change]:
        return self.storage.history(n)

    def recover(self) -> list[str]:
        return self.storage.recover()

    def prune(self, now: datetime | None = None) -> int:
        return self.storage.prune(now)
