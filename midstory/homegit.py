"""The home's git record (CONTRACTS.md section 2: "the home's git commits the record's manifest").

If the home is a git repository and git is installed, `commit` adds exactly the paths it is given and commits them. It never
raises: a failure goes to `logs/homegit.log`. Nothing under `secrets/` is ever committed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

GIT_TIMEOUT = 60
FALLBACK_IDENTITY = ("-c", "user.name=Midstory", "-c", "user.email=midstory-local")


def git_path() -> str | None:
    return shutil.which("git")


def is_repo(home: Path) -> bool:
    return (Path(home) / ".git").exists()


def _git(git: str, home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([git, *args], cwd=home, capture_output=True, text=True, check=False, timeout=GIT_TIMEOUT)


def _log(home: Path, message: str) -> None:
    try:
        logs = Path(home) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / "homegit.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {message.strip()}\n")
    except OSError:
        pass


def _relative(home: Path, path: Path) -> str | None:
    try:
        rel = Path(os.path.abspath(path)).relative_to(os.path.abspath(home))
    except ValueError:
        return None
    if not rel.parts or rel.parts[0] == "secrets" or rel.parts[0] == ".git":
        return None
    return rel.as_posix()


def commit(home: Path, paths: Iterable[Path | str], message: str) -> bool:
    """Commit `paths` (inside the home) with `message`. True if a commit was made. Never raises."""
    home = Path(home)
    try:
        git = git_path()
        if git is None or not is_repo(home):
            return False
        rels = []
        for p in paths:
            p = Path(p)
            rel = _relative(home, p if p.is_absolute() else home / p)
            if rel is not None and (home / rel).exists():
                rels.append(rel)
        if not rels:
            return False
        added = _git(git, home, "add", "--force", "--", *rels)
        if added.returncode != 0:
            _log(home, f"git add failed: {added.stderr}")
            return False
        # Only what we added: other staged paths stay out of this commit.
        args = ["-c", "commit.gpgsign=false"]
        has_identity = (
            _git(git, home, "config", "user.name").stdout.strip() and _git(git, home, "config", "user.email").stdout.strip()
        )
        if not has_identity:
            args += list(FALLBACK_IDENTITY)
        done = _git(git, home, *args, "commit", "--quiet", "-m", message, "--only", "--", *rels)
        if done.returncode != 0:
            out = (done.stdout + done.stderr).strip()
            if "nothing to commit" not in out and "no changes added" not in out:
                _log(home, f"git commit failed: {out}")
            return False
        return True
    except Exception as e:  # never raise into the writer
        _log(home, f"homegit failed: {type(e).__name__}: {e}")
        return False
