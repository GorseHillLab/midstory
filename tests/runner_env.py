"""Shared setup for the runner, staging, actions and injection tests. Invented data only, temporary folders only."""

import json
import shutil
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import jobstate
from midstory.feeds.transcripts import sync_folder
from midstory import approvals
from midstory.home import claim_notes_root
from midstory.manifest import load_modules

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
INJECTION = ROOT / "tests" / "fixtures" / "injection"
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

PRIVACY = "[privacy]\ncalendar = ['claude']\ntranscripts = ['claude']\nnotes = ['claude']\nown_answers = ['claude']\n"


class Env:
    def __init__(self, tmp_path, privacy=PRIVACY, extra=""):
        self.tmp = Path(tmp_path)
        self.notes, self.home, self.cache = self.tmp / "notes", self.tmp / "home", self.tmp / "cache"
        shutil.copytree(DEMO / "notes", self.notes)
        self.home.mkdir()
        (self.home / "config.toml").write_text(
            f"schema = 'midstory.config/1'\n[notes]\nroot = '{self.notes}'\n[time]\nzone = 'UTC'\n{privacy}\n{extra}\n"
        )
        claim_notes_root(self.notes, self.home)
        shutil.copytree(DEMO / "feeds" / "calendar", self.home / "feeds" / "calendar")
        sync_folder(DEMO / "feeds" / "transcripts", self.home, now=NOW - timedelta(hours=1))
        self.modules = load_modules([ROOT / "modules" / m for m in ("meeting-notes", "morning-brief", "commitments")])
        for m in self.modules.values():  # as if the person had allowed both modules
            approvals._store(self.home, m, None)

    def recorded(self, name):
        return DEMO / "recorded" / f"{name}.json"

    def set_state(self, full_id, state, confirmed=True):
        module, _, job = full_id.partition(".")
        h = next(j.prompt_sha256 for j in self.modules[module].jobs if j.id == job) if confirmed else None
        jobstate.set_state(self.home, full_id, state, prompt_sha256=h)

    def snapshot(self):
        out = {}
        for p in sorted(self.notes.rglob("*")):
            rel = p.relative_to(self.notes).as_posix()
            if rel != ".midstory-writer":
                out[rel] = None if p.is_dir() else p.read_bytes()
        return out

    def open_asks(self):
        d = self.home / "asks" / "open"
        return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.is_dir() else []

    def record(self, run_id):
        return json.loads((self.home / "runs" / run_id / "record.json").read_text())


def fake_claude(tmp_path, lines=None, sleep=0, exit_code=0, name="claude", child=False):
    """A small executable that stands in for `claude`: it records its argv, environment and stdin, then prints `lines`."""
    script = Path(tmp_path) / name
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time, pathlib\n"
        "here = pathlib.Path(__file__).resolve().parent\n"
        "prompt = sys.stdin.read()\n"
        "(here / 'seen.json').write_text(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'prompt': prompt,\n"
        "    'mcp': os.environ.get('ENABLE_CLAUDEAI_MCP_SERVERS'), 'pid': os.getpid(), 'pgid': os.getpgid(0)}))\n"
        + ("import subprocess\n"
           "kid = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
           "(here / 'child.pid').write_text(str(kid.pid))\n" if child else "")
        + f"time.sleep({sleep})\n"
        f"for line in {json.dumps(lines or [])}:\n"
        "    print(line, flush=True)\n"
        f"sys.exit({exit_code})\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def stream(output, cost=0.0123, tools=("Read", "Glob")):
    """Canned stream-json lines: a system line, assistant tool uses, and a result carrying the structured output."""
    lines = [json.dumps({"type": "system", "subtype": "init"})]
    for t in tools:
        lines.append(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": t, "input": {}}]}}))
    lines.append(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": cost, "structured_output": output}))
    return lines
