"""Storage interface: the only way notes are read and changed (CONTRACTS.md section 2).

`Storage` is the abstract base; `files.py` holds the v0.1 plain-file backend. A SQLite backend may follow.
`read`, `list` and `check` are built; `apply`, `undo` and `history` come with the next brief.
"""

from __future__ import annotations

import abc
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime

from midstory.policy import WritePolicy
from midstory.proposal import Proposal


@dataclass(frozen=True)
class Note:
    path: str  # relative to the notes root, `/`-separated, the name as on disk
    data: bytes
    text: str  # decoded, without a leading byte-order mark
    sha256: str  # of `data`
    mtime: float


@dataclass(frozen=True)
class PlannedOp:
    index: int  # position of the op in the proposal, from 0
    op: str
    path_on_disk: str
    base: str  # hex SHA-256 of the file before the plan, or "absent"
    diff: str  # unified diff, labelled a/<path> and b/<path>


@dataclass(frozen=True)
class Refusal:
    index: int  # position of the op in the proposal; -1 when the whole proposal is refused
    path: str
    reason: str  # one plain sentence


@dataclass(frozen=True)
class Plan:
    run_id: str
    module: str
    proposal: Proposal
    policy: WritePolicy
    ops: tuple[PlannedOp, ...]
    refusals: tuple[Refusal, ...]
    plan_sha256: str
    # path_on_disk -> (base, resulting bytes); used by the next brief's `apply`. Not part of the hash beyond the diffs.
    _files: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        return not self.refusals


@dataclass(frozen=True)
class FileChange:
    """One file in a change: the ops that touched it and its hashes before and after (`"absent"` when there was no file)."""

    path: str  # as on disk, relative to the notes root
    ops: tuple[str, ...]
    hash_before: str
    hash_after: str


@dataclass(frozen=True)
class Change:
    """The record of one applied change or undo. Holds no note text; prior bytes live beside the record, not in it."""

    run_id: str
    kind: str  # "apply" or "undo"
    undoes: str | None  # the run id an undo reverses
    module: str
    summary: str
    at: datetime  # carries a UTC offset
    files: tuple[FileChange, ...] = ()
    pruned: bool = False  # the prior copies were deleted after the retention time
    via: str | None = None  # where a person's request came from (cli, lookout, app-iphone, ...); None for a job's change


def compute_plan_sha256(proposal: Proposal, ops: tuple[PlannedOp, ...], refusals: tuple[Refusal, ...]) -> str:
    """SHA-256 over a canonical JSON of the run, each planned op with its content, and the refusals."""
    body = {
        "run_id": proposal.run_id,
        "module": proposal.module,
        "ops": [
            {
                "op": po.op,
                "path_on_disk": po.path_on_disk,
                "base": po.base,
                "content": proposal.ops[po.index].content,
                "under": proposal.ops[po.index].under,
                "create_if_missing": proposal.ops[po.index].create_if_missing,
                "diff": po.diff,
            }
            for po in ops
        ],
        "refusals": [{"index": r.index, "path": r.path, "reason": r.reason} for r in refusals],
    }
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


class Storage(abc.ABC):
    """The six calls every backend provides. Types are named in CONTRACTS.md section 2."""

    @abc.abstractmethod
    def read(self, path: str) -> Note | None:
        """Return the bytes, text, SHA-256 of the bytes and modified time of one note, or None if it is missing."""
        raise NotImplementedError

    @abc.abstractmethod
    def list(self, folder: str, glob: str) -> list[str]:
        """Return the notes under a folder that match a glob, sorted, with names as on disk."""
        raise NotImplementedError

    @abc.abstractmethod
    def check(self, proposal: Proposal, policy: WritePolicy) -> Plan:
        """Validate every op against the write policy and the notes as they are now.

        Returns a Plan (ops, each op's base hash or "absent", per-op diffs, refusals, plan_sha256). Changes nothing.
        """
        raise NotImplementedError

    @abc.abstractmethod
    def apply(self, plan: Plan, via: str | None = None) -> Change:
        """Apply a checked plan, all ops or none: lock, writer claim, re-check, journal. Returns a Change."""
        raise NotImplementedError

    @abc.abstractmethod
    def undo(self, run_id: str, force: bool = False) -> Change:
        """Put back every file a run touched; refuses edited files unless force. Returns a Change that can itself be undone."""
        raise NotImplementedError

    @abc.abstractmethod
    def history(self, n: int) -> list[Change]:
        """Return the newest n changes, newest first."""
        raise NotImplementedError

