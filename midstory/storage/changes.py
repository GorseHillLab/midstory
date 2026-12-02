"""Apply, undo, history, crash recovery and retention for the plain-file backend (CONTRACTS.md section 2).

Home layout used here (all inside the home folder, made on first use):
- `changes/<run_id>/journal.json` while a change is being made, then `record.json` and `prior/<n>` (prior bytes of file n);
- `trash/<run_id>/<path>`: files an undo removed, and any bytes a rollback found that were not its own;
- `STOP`: while it exists every apply refuses (undo still works).

Apply and undo share one engine (`_run`): journal first, then each file through a temporary file, and on any failure every file
is put back from the journal. An undo is a change whose targets are the files of an earlier record, so it can itself be undone.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import config as config_mod
from midstory.errors import ConfigError, PlanStale, Refused
from midstory.home import check_claim
from midstory.ids import is_run_id, new_run_id
from midstory.lock import writer_lock
from midstory.storage import Change, FileChange, Plan
from midstory.storage.fsio import fsync_dir, write_atomic, write_new

JOURNAL_SCHEMA = "midstory.journal/1"
RECORD_SCHEMA = "midstory.change/1"
ABSENT = "absent"
_OPEN_READ = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_WRITE_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_RUN_TIME = re.compile(r"\A(\d{8}T\d{6}Z)-")


def _sha(data: bytes | None) -> str:
    return ABSENT if data is None else hashlib.sha256(data).hexdigest()


@dataclass
class _Target:
    path: str  # as on disk
    new: bytes | None  # None: the file is removed (moved to trash)
    base: str  # hash the file must have right now, or "absent"
    prior: bytes | None  # bytes the file has right now
    ops: tuple[str, ...]
    mode: int | None = None


def _run_time(run_id: str) -> datetime | None:
    m = _RUN_TIME.match(run_id)
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


class ChangesMixin:
    """The write half of `FileStorage`. Needs `notes_root`, `home`, `lock_timeout`, `_clock`, `_resolve` and `check`."""

    # ------------------------------------------------------------ small helpers

    @property
    def _changes(self) -> Path:
        return self.home / "changes"

    @property
    def _trash(self) -> Path:
        return self.home / "trash"

    def _full(self, disk: str) -> Path:
        return self.notes_root.joinpath(*disk.split("/"))

    def _file_bytes(self, disk: str) -> bytes | None:
        """The bytes of a note, or None if there is no file. Refuses a symbolic link or anything but a regular file."""
        try:
            fd = os.open(self._full(disk), _OPEN_READ)
        except FileNotFoundError:
            return None
        except OSError:
            raise Refused(f"{disk} could not be read; check that it is a normal readable file.") from None
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refused(f"{disk} is not an ordinary file.")
            return f.read()

    def _load_config(self) -> config_mod.Config:
        return config_mod.load(self.home)

    def _keep_days(self) -> int:
        try:
            return self._load_config().keep_days
        except ConfigError:
            return 30

    @staticmethod
    def _json_bytes(data: dict) -> bytes:
        return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")

    def _read_record(self, run_id: str) -> dict | None:
        path = self._changes / run_id / "record.json"
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            raise Refused(f"The change record for run {run_id} could not be read; check the home folder's permissions.") from None
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise Refused(f"The change record for run {run_id} is damaged; restore it from the home's git history.") from None
        if not isinstance(rec, dict) or rec.get("schema") != RECORD_SCHEMA:
            raise Refused(f"The change record for run {run_id} has a version this Midstory does not know; update Midstory.")
        return rec

    def _all_records(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        try:
            names = sorted(os.listdir(self._changes))
        except FileNotFoundError:
            return out
        for name in names:
            if not is_run_id(name):
                continue
            rec = self._read_record(name)
            if rec is not None:
                out[name] = rec
        return out

    @staticmethod
    def _change_of(rec: dict) -> Change:
        return Change(
            run_id=rec["run_id"],
            kind=rec["kind"],
            undoes=rec.get("undoes"),
            module=rec.get("module", ""),
            summary=rec.get("summary", ""),
            at=datetime.fromisoformat(rec["at"]),
            files=tuple(
                FileChange(f["path"], tuple(f["ops"]), f["hash_before"], f["hash_after"]) for f in rec.get("files", [])
            ),
            pruned=bool(rec.get("pruned", False)),
            via=rec.get("via") if isinstance(rec.get("via"), str) else None,
        )

    # ------------------------------------------------------------ the engine

    def _dirs_to_create(self, targets: list[_Target]) -> list[str]:
        """Folders (relative, shallowest first) that the writes below will have to create."""
        out: list[str] = []
        for t in targets:
            if t.new is None:
                continue
            parts = t.path.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                rel = "/".join(parts[:i])
                if rel not in out and not os.path.lexists(self.notes_root / rel):
                    out.append(rel)
        return out

    def _run(
        self,
        run_id: str,
        kind: str,
        undoes: str | None,
        module: str,
        summary: str,
        targets: list[_Target],
        remove_dirs: list[str] = (),
        via: str | None = None,
    ) -> Change:
        """Journal, write every target, rollback on any failure, then record. Must hold the writer lock."""
        folder = self._changes / run_id
        journal = {
            "schema": JOURNAL_SCHEMA,
            "run_id": run_id,
            "state": "applying",
            "kind": kind,
            "module": module,
            "summary": summary,
            "files": [
                {
                    "path": t.path,
                    "prior": ABSENT if t.prior is None else base64.b64encode(t.prior).decode("ascii"),
                    "after": _sha(t.new),
                    "tmp": f".midstory-tmp-{secrets.token_hex(4)}",
                    "trash": t.new is None,
                    "mode": t.mode,
                }
                for t in targets
            ],
            "created_dirs": self._dirs_to_create(targets),
        }
        self._changes.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(folder)
        except FileExistsError:
            raise Refused(f"Run {run_id} already has a change record, so it is never applied twice.") from None
        write_new(folder / "journal.json", self._json_bytes(journal), 0o600)
        fsync_dir(folder)
        fsync_dir(self._changes)

        try:
            for rel in journal["created_dirs"]:
                try:
                    os.mkdir(self.notes_root / rel)
                except FileExistsError:
                    pass
                fsync_dir((self.notes_root / rel).parent)
            for t, entry in zip(targets, journal["files"]):
                self._write_target(run_id, t, entry)
            for rel in reversed(list(remove_dirs)):
                self._rmdir_if_empty(rel)
            record = self._save_record(folder, run_id, kind, undoes, module, summary, targets, journal, via)
        except BaseException:
            self._rollback(journal, folder, live=True)
            raise
        # record.json is the commit point; a journal left behind after it is cleaned up by recover()
        try:
            os.unlink(folder / "journal.json")
            fsync_dir(folder)
        except OSError:
            pass
        return self._change_of(record)

    def _save_record(self, folder, run_id, kind, undoes, module, summary, targets, journal, via=None) -> dict:
        """Write `prior/<n>` and then `record.json` (the commit point). Returns the record."""
        (folder / "prior").mkdir(exist_ok=True)
        files = []
        for n, t in enumerate(targets):
            if t.prior is not None:
                write_atomic(folder / "prior" / str(n), t.prior, 0o600)
            files.append({"path": t.path, "ops": list(t.ops), "hash_before": t.base, "hash_after": _sha(t.new)})
        record = {
            "schema": RECORD_SCHEMA,
            "run_id": run_id,
            "kind": kind,
            "undoes": undoes,
            "module": module,
            "summary": summary,
            "at": self._clock().isoformat(),
            "files": files,
            "created_dirs": journal["created_dirs"],
            "pruned": False,
        }
        if via:  # where a person's request came from; left out for every other change, so those records read as before
            record["via"] = via
        write_atomic(folder / "record.json", self._json_bytes(record), 0o600)
        return record

    def _rmdir_if_empty(self, rel: str) -> None:
        p = self.notes_root / rel
        try:
            if stat.S_ISDIR(os.lstat(p).st_mode):
                os.rmdir(p)
                fsync_dir(p.parent)
        except OSError:
            pass

    def _write_target(self, run_id: str, t: _Target, entry: dict) -> None:
        full = self._full(t.path)
        parent = full.parent
        if t.new is None:
            cur = self._file_bytes(t.path)
            if cur is None:
                return
            if _sha(cur) != t.base:
                raise PlanStale(f"{t.path} changed while it was being written; nothing was changed.")
            dest = self._trash / run_id / t.path
            dest.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(dest, cur, 0o600)
            os.unlink(full)
            entry["written"] = True
            fsync_dir(parent)
            return
        tmp = parent / entry["tmp"]
        try:
            fd = os.open(tmp, _WRITE_NEW, 0o666)
            with os.fdopen(fd, "wb") as f:
                f.write(t.new)
                f.flush()
                os.fsync(f.fileno())
            if t.mode is not None:
                os.chmod(tmp, t.mode)
            cur = self._file_bytes(t.path)
            if _sha(cur) != t.base:
                raise PlanStale(f"{t.path} changed while it was being written; nothing was changed.")
            if t.base == ABSENT:
                try:
                    os.link(tmp, full)
                except FileExistsError:
                    raise PlanStale(f"{t.path} appeared while it was being written; nothing was changed.") from None
                except OSError:  # no hard links on this file system
                    try:
                        write_new(full, t.new, 0o666)
                    except FileExistsError:
                        raise PlanStale(f"{t.path} appeared while it was being written; nothing was changed.") from None
                    except BaseException:
                        try:
                            os.unlink(full)  # the exclusive create succeeded, so a partial file here is ours
                        except OSError:
                            pass
                        raise
            else:
                os.replace(tmp, full)
            entry["written"] = True
            fsync_dir(parent)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _rollback(self, journal: dict, folder: Path, live: bool = False) -> None:
        """Put every file back from the journal and mark it rolled back.

        A file the person edited meanwhile is left as they had it. Each such file is named in the journal's `left_as_found`
        and gets a change record, so `undo --force` can reverse it. `live` is true when this process was writing the files
        and so knows which ones it wrote; after a crash (recovery) every file is treated as possibly written.
        """
        run_id = journal["run_id"]
        left: list[dict] = []
        for entry in reversed(journal["files"]):
            full = self._full(entry["path"])
            try:
                os.unlink(full.parent / entry["tmp"])
            except OSError:
                pass
            prior = None if entry["prior"] == ABSENT else base64.b64decode(entry["prior"])
            try:
                cur = self._file_bytes(entry["path"])
            except Refused:
                continue  # not a plain file; leave it alone
            if _sha(cur) == _sha(prior):
                continue
            if live and not entry.get("written"):
                continue  # this change never wrote it, so whatever is there is the person's
            if cur is not None and _sha(cur) != entry["after"]:
                # The person edited this file after the change wrote it. Their version stays; a copy of the prior bytes
                # is kept in trash, and the journal and a change record say the file was left as they had it.
                if prior is not None:
                    keep = self._trash / run_id / f"{entry['path']}.prior-{secrets.token_hex(3)}"
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    write_atomic(keep, prior, 0o600)
                entry["left_as_found"] = True
                left.append(entry)
                continue
            if prior is None:
                os.unlink(full)
            else:
                full.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(full, prior, entry.get("mode") or 0o644)
            fsync_dir(full.parent)
            if entry.get("trash"):
                try:
                    os.unlink(self._trash / run_id / entry["path"])
                except OSError:
                    pass
        for rel in reversed(journal.get("created_dirs", [])):
            self._rmdir_if_empty(rel)
        journal = dict(journal, state="rolled_back")
        names = [e["path"] for e in journal["files"] if e.get("left_as_found")]
        if names:
            journal["left_as_found"] = names
        write_atomic(folder / "journal.json", self._json_bytes(journal), 0o600)
        shutil.rmtree(folder / "prior", ignore_errors=True)
        if left:
            self._save_left_record(folder, journal, list(reversed(left)))

    def _save_left_record(self, folder: Path, journal: dict, left: list[dict]) -> None:
        """A change record for the files a rollback left as the person had them, so `undo --force` can put them back."""
        (folder / "prior").mkdir(exist_ok=True)
        files = []
        for n, e in enumerate(left):
            prior = None if e["prior"] == ABSENT else base64.b64decode(e["prior"])
            if prior is not None:
                write_atomic(folder / "prior" / str(n), prior, 0o600)
            files.append({"path": e["path"], "ops": ["left_as_found"], "hash_before": _sha(prior), "hash_after": e["after"]})
        record = {
            "schema": RECORD_SCHEMA,
            "run_id": journal["run_id"],
            "kind": "rollback",  # not "apply" and not "undo": it must not count as an applied run or mark another run undone
            "undoes": None,
            "module": journal.get("module", ""),
            "summary": f"Left as found after a failed change: {journal.get('summary', '')}",
            "at": self._clock().isoformat(),
            "files": files,
            "created_dirs": [],
            "pruned": False,
        }
        write_atomic(folder / "record.json", self._json_bytes(record), 0o600)

    # ------------------------------------------------------------ recovery

    def _recover_locked(self) -> list[str]:
        done: list[str] = []
        try:
            names = sorted(os.listdir(self._changes))
        except FileNotFoundError:
            return done
        for name in names:
            folder = self._changes / name
            jpath = folder / "journal.json"
            if not is_run_id(name) or not jpath.is_file():
                continue
            try:
                journal = json.loads(jpath.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise Refused(f"The journal for run {name} is damaged, so Midstory can't tell what to put back; ask for help.") from None
            if journal.get("schema") != JOURNAL_SCHEMA:
                raise Refused(f"The journal for run {name} has a version this Midstory does not know; update Midstory.")
            if journal.get("state") != "applying":
                continue
            if (folder / "record.json").is_file():  # finished; only the journal was left behind
                os.unlink(jpath)
                continue
            self._rollback(journal, folder)
            done.append(name)
        return done

    def recover(self) -> list[str]:
        """Roll back every journal still marked `applying`; returns their run ids."""
        with writer_lock(self.home, self.lock_timeout):
            return self._recover_locked()

    # ------------------------------------------------------------ apply

    def _stops(self, plan: Plan) -> None:
        cfg = self._load_config()
        if not cfg.writer_enabled:
            raise Refused("The writer is switched off ([writer] enabled = false in config.toml), so nothing was applied.")
        if (self.home / "STOP").exists():
            raise Refused("The STOP file is in the Midstory home folder, so nothing was applied; remove it to carry on.")
        if not cfg.module_enabled(plan.module):
            raise Refused(f"The module {plan.module} is switched off in config.toml, so nothing was applied.")
        if cfg.in_quiet_hours(self._clock()):
            raise Refused("It is inside the quiet hours set in config.toml, so nothing was applied.")

    def apply(self, plan: Plan, via: str | None = None) -> Change:
        if plan.refusals:
            raise Refused("The plan has refusals, so none of it can be applied; check the proposal again.")
        run_id = plan.run_id
        if not is_run_id(run_id):
            raise Refused("The run id is not a valid run id, so nothing was applied.")
        if (self._changes / run_id).exists():
            raise Refused(f"Run {run_id} already has a change record, so it is never applied twice.")
        self._stops(plan)
        with writer_lock(self.home, self.lock_timeout):
            self._recover_locked()
            self._stops(plan)  # again under the lock: a STOP or kill switch set while this apply waited still wins
            check_claim(self.notes_root, self.home)
            if (self._changes / run_id).exists():
                raise Refused(f"Run {run_id} already has a change record, so it is never applied twice.")
            fresh = self.check(plan.proposal, plan.policy)
            if fresh.plan_sha256 != plan.plan_sha256 or fresh.refusals:
                raise PlanStale("The notes changed since this plan was checked, so nothing was applied; check the proposal again.")
            ops_by_file: dict[str, list[str]] = {}
            for po in fresh.ops:
                ops_by_file.setdefault(po.path_on_disk, []).append(po.op)
            targets = []
            for disk, (base, new) in fresh._files.items():
                prior = self._file_bytes(disk)
                if _sha(prior) != base:
                    raise PlanStale(f"{disk} changed since this plan was checked, so nothing was applied.")
                mode = None
                if prior is not None:
                    mode = stat.S_IMODE(os.lstat(self._full(disk)).st_mode)
                targets.append(_Target(disk, new, base, prior, tuple(ops_by_file.get(disk, ())), mode))
            return self._run(run_id, "apply", None, plan.module, plan.proposal.summary, targets, via=via)

    # ------------------------------------------------------------ undo

    @staticmethod
    def _is_undone(records: dict[str, dict], run_id: str, seen: frozenset = frozenset()) -> bool:
        for r in records.values():
            if r["kind"] == "undo" and r.get("undoes") == run_id and r["run_id"] not in seen:
                if not ChangesMixin._is_undone(records, r["run_id"], seen | {run_id}):
                    return True
        return False

    def undo(self, run_id: str, force: bool = False) -> Change:
        if not is_run_id(run_id):
            raise Refused("That is not a valid run id.")
        with writer_lock(self.home, self.lock_timeout):
            self._recover_locked()
            check_claim(self.notes_root, self.home)
            records = self._all_records()
            rec = records.get(run_id)
            if rec is None:
                raise Refused(f"There is no change record for run {run_id}, so there is nothing to undo.")
            if self._is_undone(records, run_id):
                raise Refused(f"Run {run_id} was already undone.")
            too_old = f"Run {run_id} is too old to undo; prior copies are kept {self._keep_days()} days."
            if rec.get("pruned"):
                raise Refused(too_old)
            targets: list[_Target] = []
            for n, f in enumerate(rec["files"]):
                parts, st = self._resolve(f["path"].split("/"), "file")
                disk = "/".join(parts)
                cur = self._file_bytes(disk) if st is not None else None
                if _sha(cur) != f["hash_after"] and not force:
                    raise Refused(
                        f"{f['path']} has been changed since run {run_id}, so undoing would lose that edit; "
                        "use force to undo anyway (the edit is kept in the undo's own record)."
                    )
                new: bytes | None
                if f["hash_before"] == ABSENT:
                    new = None
                else:
                    try:
                        new = (self._changes / run_id / "prior" / str(n)).read_bytes()
                    except FileNotFoundError:
                        raise Refused(too_old) from None
                    if _sha(new) != f["hash_before"]:
                        raise Refused(f"The saved copy of {f['path']} for run {run_id} is damaged, so it can't be put back.")
                mode = stat.S_IMODE(os.lstat(self._full(disk)).st_mode) if cur is not None else None
                targets.append(_Target(disk, new, _sha(cur), cur, ("undo",), mode))
            return self._run(
                new_run_id(self._clock()),
                "undo",
                run_id,
                rec.get("module", ""),
                f"Undo: {rec.get('summary', '')}",
                targets,
                remove_dirs=list(rec.get("created_dirs", [])),
            )

    # ------------------------------------------------------------ history and retention

    def history(self, n: int) -> list[Change]:
        recs = sorted(self._all_records().values(), key=lambda r: (datetime.fromisoformat(r["at"]), r["run_id"]), reverse=True)
        return [self._change_of(r) for r in recs[: max(n, 0)]]

    def prune(self, now: datetime | None = None) -> int:
        """Delete prior copies and trash older than `keep_days`; the records stay, marked pruned. Returns runs pruned."""
        now = now or self._clock()
        cutoff = now - timedelta(days=self._load_config().keep_days)
        pruned: set[str] = set()
        with writer_lock(self.home, self.lock_timeout):
            for run_id, rec in self._all_records().items():
                if rec.get("pruned") or datetime.fromisoformat(rec["at"]) >= cutoff:
                    continue
                shutil.rmtree(self._changes / run_id / "prior", ignore_errors=True)
                write_atomic(self._changes / run_id / "record.json", self._json_bytes(dict(rec, pruned=True)), 0o600)
                pruned.add(run_id)
            try:
                trash = sorted(os.listdir(self._trash))
            except FileNotFoundError:
                trash = []
            for name in trash:
                at = _run_time(name) if is_run_id(name) else None
                if at is not None and at < cutoff:
                    shutil.rmtree(self._trash / name, ignore_errors=True)
                    pruned.add(name)
        return len(pruned)
