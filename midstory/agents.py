"""Agent adapters (CONTRACTS.md section 3, step 3 and "Agent adapters").

`RecordedAdapter` returns a saved agent output with no model call (the demo and the tests). `ClaudeAdapter` runs the user's
Claude Code with exactly the locked-down command of section 3: read-only tools, no settings, hooks, plugins, skills, CLAUDE.md
files or MCP servers, the run folder as the working directory, and the whole process group killed on timeout.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from midstory.errors import MidstoryError

READ_ONLY_TOOLS = ("Read", "Glob", "Grep")
# How `--json-schema` hands back the answer: Claude Code shows it as a tool call, but it only carries the output, which the
# kernel then validates like any other. It is never passed to --tools, and no other name is let through.
OUTPUT_TOOL = "StructuredOutput"

# Every flag the command uses, in one place so `doctor` can check them against `claude --help`. `--safe-mode` becomes
# `--bare` when an API key is in the environment.
CLAUDE_FLAGS = (
    "-p",
    "--model",
    "--tools",
    "--permission-mode",
    "--permission-prompts",
    "--restricted",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
    "--max-budget-usd",
    "--json-schema",
    "--output-format",
    "--verbose",
    "--settings",
    "--safe-mode",
)
KILL_GRACE_SECONDS = 5.0
MAX_LOG_CHARS = 100_000


class AgentError(MidstoryError):
    """An adapter could not do its job (a missing recorded file, a file that is not JSON)."""


@dataclass
class AgentResult:
    output: dict | None
    cost_usd: float | None
    tool_calls: list[str] = field(default_factory=list)
    log: str = ""
    status: str = "ok"  # ok, failed or timed_out
    cause: str | None = None  # for a failure: a key of FAILURE_SENTENCES, when the cause is recognised


# One plain sentence per recognised cause, with what to do. Fixed text: never a word of what the agent or a note said.
FAILURE_SENTENCES = {
    "not_signed_in": "Claude Code is not signed in: run `claude` once and sign in.",
    "usage_limit": "Claude Code has reached its usage limit: wait for it to reset, then run the job again.",
    "not_found": "Claude Code (`claude`) was not found: install it and make sure it is on your PATH.",
}
_LIMIT_WORDS = re.compile(r"usage limit|hit your limit|limit reached|rate limit|credit balance is too low|quota", re.I)
_SIGNIN_WORDS = re.compile(
    r"not logged in|not signed in|run /login|invalid api key|authentication[_ ]?(error|failed)|"
    r"oauth token (has )?expired|invalid[_ ]bearer|failed to authenticate|\b401\b", re.I)


def failure_cause(stdout: str, stderr: str) -> str | None:
    """Name the usual reason a run failed, from Claude Code's own error text only: its stderr and an error `result` event.
    Never the assistant's or a tool's text (a note could say anything). Returns a key of FAILURE_SENTENCES, or None."""
    texts = [stderr or ""]
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "result" and ev.get("is_error"):
            for key in ("result", "error"):
                if isinstance(ev.get(key), str):
                    texts.append(ev[key])
    text = "\n".join(texts)
    if _LIMIT_WORDS.search(text):
        return "usage_limit"
    if _SIGNIN_WORDS.search(text):
        return "not_signed_in"
    return None


class Adapter(Protocol):
    name: str

    def run(self, job, run_dir: Path, prompt: str, schema: dict, model: str, max_minutes: float, max_usd: float) -> AgentResult:
        ...


class RecordedAdapter:
    """Returns the JSON saved in `path`, at no cost and with no model call."""

    name = "recorded"

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def run(self, job, run_dir, prompt, schema, model, max_minutes, max_usd) -> AgentResult:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return AgentResult(None, 0.0, [], "The recorded output could not be read as JSON.", "failed")
        if not isinstance(data, dict):
            return AgentResult(None, 0.0, [], "The recorded output is not a JSON object.", "failed")
        return AgentResult(data, 0.0, [], "recorded output", "ok")


def _rule_paths(path: Path) -> list[str]:
    """Permission-rule forms of an absolute path: a leading `//`, for the path as given and as resolved."""
    forms = {os.path.abspath(path), os.path.realpath(path)}
    return sorted(f"/{p}/**" for p in forms)


def settings_json(notes_root: Path, home: Path) -> str:
    deny = []
    for folder in (home, notes_root):
        for rule in _rule_paths(folder):
            deny.append(f"Read({rule})")
    return json.dumps({"permissions": {"blockReadsOutsideWorkingDirectories": True, "deny": deny}}, separators=(",", ":"))


def parse_stream(text: str) -> tuple[dict | None, float | None, list[str], bool]:
    """Read stream-json lines. Returns (structured output, cost, tool names, whether a successful result event was seen)."""
    tools: list[str] = []
    output: dict | None = None
    cost: float | None = None
    ok = False
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "tool_use" and isinstance(ev.get("name"), str):
            tools.append(ev["name"])
        msg = ev.get("message")
        if ev.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
            for block in msg["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("name"), str):
                    tools.append(block["name"])
        if ev.get("type") == "result":
            c = ev.get("total_cost_usd")
            cost = float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else None
            ok = not ev.get("is_error") and str(ev.get("subtype", "success")) == "success"
            so = ev.get("structured_output")
            if isinstance(so, dict):
                output = so
            else:
                output = None
                res = ev.get("result")
                if isinstance(res, str):
                    try:
                        parsed = json.loads(res)
                    except ValueError:
                        parsed = None
                    output = parsed if isinstance(parsed, dict) else None
    return output, cost, tools, ok


class ClaudeAdapter:
    """Runs `claude -p` with the locked-down flags of CONTRACTS.md section 3."""

    name = "claude"

    def __init__(self, claude: str = "claude", *, notes_root: Path, home: Path) -> None:
        self.claude = claude
        self.notes_root = Path(notes_root)
        self.home = Path(home)

    def command(self, model: str, max_usd: float, schema: dict, env: dict | None = None) -> list[str]:
        env = os.environ if env is None else env
        return [
            self.claude, "-p",
            "--model", model,
            "--tools", ",".join(READ_ONLY_TOOLS),
            "--permission-mode", "dontAsk",
            "--permission-prompts", "none",
            "--restricted",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--max-budget-usd", f"{max_usd:g}",
            "--json-schema", json.dumps(schema, separators=(",", ":")),
            "--output-format", "stream-json",
            "--verbose",
            "--settings", settings_json(self.notes_root, self.home),
            "--bare" if env.get("ANTHROPIC_API_KEY") else "--safe-mode",
        ]

    def run(self, job, run_dir, prompt, schema, model, max_minutes, max_usd) -> AgentResult:
        env = dict(os.environ)
        env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
        cmd = self.command(model, max_usd, schema, env)
        try:
            proc = subprocess.Popen(
                cmd, cwd=run_dir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", start_new_session=True,
            )
        except OSError:
            return AgentResult(None, None, [], "Claude Code could not be started; check that `claude` is installed.", "failed", "not_found")
        timed_out = False
        try:
            out, err = proc.communicate(input=prompt, timeout=max_minutes * 60.0)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill_group(proc)
            try:
                out, err = proc.communicate(timeout=KILL_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                out, err = "", ""
        output, cost, tools, ok = parse_stream(out or "")
        log = ((err or "") + "\n" + (out or ""))[:MAX_LOG_CHARS].strip()
        if timed_out:
            return AgentResult(None, cost, tools, log, "timed_out")
        if proc.returncode != 0 or not ok or output is None:
            return AgentResult(None, cost, tools, log, "failed", failure_cause(out or "", err or ""))
        return AgentResult(output, cost, tools, log, "ok")

    @staticmethod
    def _signal_group(proc: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(proc.pid, sig)  # start_new_session makes the child's pid its process group id
        except (ProcessLookupError, PermissionError):
            pass

    def _kill_group(self, proc: subprocess.Popen) -> None:
        self._signal_group(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        self._signal_group(proc, signal.SIGKILL)
