"""`midstory report`: one plain-text problem report a tester can send without leaking their notes or accounts.

Two layers keep private things out:

1. **An allow-list.** Everything the report states about runs, jobs, asks and staged inputs is read from the fields the kernel
   itself writes (a run's status, duration, cost and counts), and only the words and numbers of those fields are copied: a
   status from a fixed list, a number, a time. Ask titles and bodies, proposals, run reasons, note names and the contents of
   the calendar and transcripts are never read into the report at all. A module that is not one of Midstory's own is shown
   as `custom-module-N`.
2. **Patterns for free text**, which is only doctor's lines and the tails of the log files. `scrub` first replaces every private
   string it can learn from the home (the home and notes paths, the user and host names, calendar links, the ntfy topic, note
   and folder names, ask titles), then removes anything shaped like a link, email address, IP address, absolute path, token or
   quoted text. Free text can still hold something no pattern knows, such as a person's name in a sentence, so the report
   begins by asking the reader to look it over before sending it.

Reads only; the one thing written is the report file itself (mode 600).
"""

from __future__ import annotations

import getpass
import json
import os
import platform
import re
import socket
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from midstory import __version__, approvals, asks, data, jobstate, scheduler
from midstory.errors import MidstoryError, Refused
from midstory.ids import is_run_id

SCHEMA = "midstory.report/1"
RUNS_PER_JOB = 10
LOG_LINES = 50
LOG_FILES = 8
LOG_TAIL_BYTES = 64 * 1024
LINE_CAP = 300
NOTE_NAME_CAP = 5000

_STATUSES = ("ok", "refused", "failed", "timed_out", "blocked_privacy", "stopped")
_KINDS = ("calendar", "transcripts", "notes", "own_answers")
_KNOWN_LOGS = ("tick.log", "scheduler.log", "lookout.log", "homegit.log", "app.log", "ui.log")  # the last two: dev mode's
_KERNEL_DIRS = frozenset({"logs", "state", "secrets", "runs", "changes", "asks", "modules", "trash", "locks"})
# Words that are part of Midstory's own sentences; a name made of one of these is not scrubbed (it would wreck the text).
_COMMON = frozenset(
    "notes note daily inbox home logs state asks runs changes secrets modules archive today readme index midstory config "
    "calendar transcripts trash claude code python lookout test user users root admin default".split()
)

HEADER = (
    "MIDSTORY PROBLEM REPORT\n"
    "Left out on purpose: your notes and their names, calendar and transcript text, ask titles and answers, proposals, "
    "calendar links, the ntfy topic, device codes and tokens, email addresses, user and host names, IP addresses and every "
    "file path on this computer (paths show as <home>/..., <notes>/... or <path>).\n"
    "Please read this file through before you send it. Free text (doctor's lines and the end of the logs) is cleaned by "
    "patterns, which can miss a name inside a sentence. Delete any line you would rather not share."
)

# ------------------------------------------------------------------------------------------------ scrubbing

_URL = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'<>)\]]+")
_EMAIL = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
_IPV4 = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\w)")
_HEX = r"[0-9A-Fa-f]{1,4}"
_IPV6 = re.compile(
    rf"(?<![\w:])(?:(?:{_HEX}:){{7}}{_HEX}|(?:{_HEX}:){{1,7}}:(?:{_HEX}(?::{_HEX}){{0,6}})?|::(?:{_HEX}(?::{_HEX}){{0,6}})?)(?![\w:])"
)
_TLDS = "local|lan|home|internal|localdomain|com|net|org|io|dev|app|edu|co|me|us|uk|de|fr|nl|ai|sh|info|biz"
_HOST = re.compile(rf"\b[\w-]+(?:\.[\w-]+)*\.(?:{_TLDS})\b", re.IGNORECASE)
_SAFE_HOSTS = frozenset({"claude.com"})
_ABS_PATH = re.compile(r"(?<![\w.<>/:-])~?(?:/[\w.@~+%=,#-]+)+/?")
_REL_PATH = re.compile(r"(?<![\w/.<>~-])(?:[\w.~-]+/)+[\w.~-]*\.\w{1,6}\b")
_NOTE_FILE = re.compile(r"\b[\w'’-]+(?: [\w'’-]+){0,6}\.(?:md|markdown|ics)\b")
_RUN_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
_TOKEN = re.compile(r"(?<![\w-])(?:[A-Za-z0-9_-]{20,}|[0-9a-f]{12,})(?![\w-])")
_QUOTED = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”|(?<![\w])'[^'\n]*'(?![\w])")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _word(value: str) -> re.Pattern:
    return re.compile(r"(?<![\w])" + re.escape(value) + r"(?![\w])")


@dataclass
class Scrubber:
    """Replaces private strings learned from one home, then anything shaped like one. `literals` maps text to its stand-in."""

    literals: dict[str, str] = field(default_factory=dict)
    words: dict[str, str] = field(default_factory=dict)  # names matched as whole words only

    def learn(self, text: object, stand_in: str, *, whole_word: bool = False, minimum: int = 3) -> None:
        if not isinstance(text, str):
            return
        text = text.strip()
        if len(text) < minimum or text.lower() in _COMMON:
            return
        (self.words if whole_word else self.literals).setdefault(text, stand_in)

    def learn_path(self, path: Path, stand_in: str) -> None:
        for p in {str(path), str(path.expanduser())}:
            self.learn(p, stand_in)
        try:
            self.learn(str(path.resolve()), stand_in)
        except OSError:
            pass
        try:  # the way doctor writes a path under the home folder
            self.learn("~/" + path.expanduser().relative_to(Path.home()).as_posix(), stand_in)
        except (ValueError, RuntimeError):
            pass

    def scrub(self, text: str, *, quoted: bool = False) -> str:
        text = _CTRL.sub("", text)
        for lit in sorted(self.literals, key=len, reverse=True):
            text = text.replace(lit, self.literals[lit])
        for word in sorted(self.words, key=len, reverse=True):
            text = _word(word).sub(self.words[word], text)
        text = _URL.sub("<link>", text)
        text = _EMAIL.sub("<email>", text)
        text = _IPV4.sub("<ip>", text)
        text = _IPV6.sub("<ip>", text)
        text = _ABS_PATH.sub("<path>", text)
        text = _REL_PATH.sub(lambda m: m.group(0) if m.group(0).split("/", 1)[0] in _KERNEL_DIRS else "<path>", text)
        text = _NOTE_FILE.sub("<note>", text)
        text = _HOST.sub(lambda m: m.group(0) if m.group(0).lower() in _SAFE_HOSTS else "<host>", text)
        text = _TOKEN.sub(lambda m: m.group(0) if _RUN_ID.fullmatch(m.group(0)) else "<token>", text)
        if quoted:
            text = _QUOTED.sub('"<text>"', text)
        return text


def _walk_names(root: Path, limit: int) -> list[str]:
    """Names of folders and notes under `root` (file stems and full names), at most `limit` entries; never reads a file."""
    names: list[str] = []
    seen = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for n in list(dirnames) + filenames:
                if n.startswith("."):
                    continue
                seen += 1
                if seen > limit:
                    return names
                names.append(n)
                if "." in n:
                    names.append(n.rsplit(".", 1)[0])
    except OSError:
        pass
    return names


def _config_strings(value: object, out: list[str]) -> None:
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            out.append(str(k))
            _config_strings(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _config_strings(v, out)


def _feed_folders(home: Path) -> list[Path]:
    """The folders named in `state/sources.json` (audio, transcripts and any other path the setup saved). Reads one small file."""
    try:
        data = json.loads((home / "state" / "sources.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found: list[str] = []
    _config_strings(data, found)
    return [Path(v) for v in found if v.startswith(("/", "~"))]


def build_scrubber(home: Path, notes_root: Path | None, *, folder_names: list[str] = (), module_values: object = None) -> Scrubber:
    """A scrubber that knows this home's private strings. Everything it learns stays in memory; none of it is written."""
    s = Scrubber()
    # Paths (longest first at replace time): the notes folder, the home, then the user's own home folder.
    if notes_root is not None:
        s.learn_path(Path(notes_root), "<notes>")
    s.learn_path(Path(home), "<home>")
    # Every folder a feed is set up to read (audio, transcripts, Wispr): a name with spaces must not be cut at the first space.
    for folder in _feed_folders(Path(home)):
        s.learn_path(folder, "<path>")
    s.learn_path(Path.home(), "<path>")
    # People and machines.
    for name in (_safe(getpass.getuser), Path.home().name, os.environ.get("USER"), os.environ.get("LOGNAME")):
        s.learn(name, "<user>", whole_word=True)
    for name in (_safe(socket.gethostname), _safe(platform.node)):
        if name:
            s.learn(name, "<host>", whole_word=True)
            s.learn(name.split(".")[0], "<host>", whole_word=True)
    # Secrets kept in the home: calendar links, the ntfy topic (whole, and each long part of it).
    for url in _secret_lines(Path(home) / "secrets"):
        s.learn(url, "<link>")
        for part in re.split(r"[/?&=#]+", url):
            s.learn(part, "<token>", minimum=6)
    # Names of notes and folders, and ask titles, and anything the person typed into config.
    if notes_root is not None:
        for n in _walk_names(Path(notes_root), NOTE_NAME_CAP):
            s.learn(n, "<note>", minimum=4)
    # Names of the files the feeds made or read (a transcript's name holds a meeting title).
    for root in [Path(home) / "feeds", *_feed_folders(Path(home))]:
        for n in _walk_names(root, NOTE_NAME_CAP):
            s.learn(n, "<note>", minimum=4)
    for n in folder_names:
        s.learn(n.strip("/"), "<folder>", minimum=3)
    strings: list[str] = []
    _config_strings(module_values, strings)
    for t in strings:
        s.learn(t, "<setting>", minimum=4)
    try:
        for a in asks.list_open(Path(home)):
            s.learn(a.title, "<ask>", minimum=4)
    except Exception:  # noqa: BLE001 - a damaged ask must not stop the report
        pass
    return s


def _safe(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def _secret_lines(folder: Path) -> list[str]:
    out: list[str] = []
    try:
        files = sorted(p for p in folder.iterdir() if p.is_file() and not p.is_symlink())[:20]
    except OSError:
        return out
    for p in files:
        try:
            out += [ln.strip() for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()[:50] if ln.strip()]
        except OSError:
            pass
    return out


# ------------------------------------------------------------------------------------------------ gathering


def _spec_words(spec: scheduler.Spec) -> str:
    at = spec.at.strftime("%H:%M") if spec.at else ""
    if spec.kind == "hourly":
        return "hourly"
    if spec.kind == "weekly" and spec.weekday is not None:
        return f"weekly {scheduler.DAYS[spec.weekday]} {at}"
    return f"daily {at}"


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _time_text(value: object) -> str:
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return "unknown time"
    if dt.tzinfo is None:
        return "unknown time"
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%MZ")


@dataclass(frozen=True)
class RunLine:
    started: datetime
    text: str
    staged: dict[str, int]


def _read_runs(home: Path) -> dict[str, list[RunLine]]:
    """Per job id, its runs oldest first. Only the allow-listed fields of each record are kept."""
    out: dict[str, list[RunLine]] = {}
    base = Path(home) / "runs"
    try:
        dirs = sorted(p for p in base.iterdir() if p.is_dir() and is_run_id(p.name))
    except OSError:
        return out
    for d in dirs:
        try:
            rec = json.loads((d / "record.json").read_text(encoding="utf-8"))
            job, status = rec["job"], rec["status"]
            started = datetime.fromisoformat(rec["started"])
            if not isinstance(job, str) or status not in _STATUSES or started.tzinfo is None:
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        dur, cost = _number(rec.get("duration_s")), _number(rec.get("cost_usd"))
        staged = rec.get("staged") if isinstance(rec.get("staged"), dict) else {}
        counts = {k: int(v) for k, v in staged.items() if k in _KINDS and isinstance(v, int) and not isinstance(v, bool)}
        kind = "" if status == "ok" else f", error kind {status}"
        text = (f"{started.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%MZ')}  {status}  "
                f"{'?' if dur is None else f'{dur:.1f}'}s  ${0.0 if cost is None else cost:.4f}{kind}")
        out.setdefault(job, []).append(RunLine(started, text, counts))
    for runs in out.values():
        runs.sort(key=lambda r: r.started)
    return out


def _scheduler_lines(home: Path) -> list[str]:
    from midstory.cli import common
    from midstory.cli.setup import _NOT_INSTALLED
    import subprocess

    try:
        backend = scheduler.resolve_backend("auto", subprocess.run)
        problems = scheduler.check(backend, lookout=True, **common.scheduler_args(home, backend, installed=True), run=subprocess.run)
    except Exception:  # noqa: BLE001
        return ["Backend: could not be found or checked", "Timers: unknown", "Lookout service: unknown"]
    lookout = [p for p in problems if p.startswith("The Lookout service")]
    timers = [p for p in problems if p not in lookout]
    if not timers:
        t = "installed and current"
    elif all(_NOT_INSTALLED.search(p) for p in timers):
        t = "not installed"
    else:
        t = "installed but out of date or not loaded"
    if backend == "cron":
        lk = "not applicable (cron has no Lookout service)"
    elif not lookout:
        lk = "installed and running"
    elif all(_NOT_INSTALLED.search(p) for p in lookout):
        lk = "not installed"
    else:
        lk = "installed but not running"
    return [f"Backend: {backend}", f"Timers: {t}", f"Lookout service: {lk}"]


def _claude_version(raw_doctor: list[tuple]) -> str:
    for _ok, text, *_ in raw_doctor:
        if re.match(r"Claude Code .*is installed", text):
            m = re.search(r"\d+\.\d+(?:\.\d+)?(?:[-+.\w]*)", text)
            return m.group(0) if m else "unknown"
    return "not found"


def _tail(path: Path, lines: int) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - LOG_TAIL_BYTES))
            raw = f.read(LOG_TAIL_BYTES)
    except OSError:
        return []
    return raw.decode("utf-8", errors="replace").splitlines()[-lines:]


def build(home_path: Path, now: datetime | None = None, *, doctor_lines: list[tuple] | None = None) -> str:
    """The whole report as text. `doctor_lines` is for tests; by default it is what `midstory doctor` would say."""
    from midstory.cli import common
    from midstory.cli.setup import collect_doctor

    home_path = Path(home_path).expanduser()
    now = now or datetime.now(timezone.utc)
    raw_doctor = doctor_lines if doctor_lines is not None else collect_doctor(home_path)

    try:
        home = common.open_home(home_path)
    except MidstoryError:
        home = None

    cfg = home.config if home else None
    sc = build_scrubber(
        home_path, cfg.notes_root if cfg else None,
        folder_names=list(cfg.folder_kinds) if cfg else [],
        module_values=cfg.module_values if cfg else None,
    )

    # Modules and jobs: first-party names are kept, anyone else's become custom-module-N.
    first_party = data.modules_dir().resolve()
    alias: dict[str, str] = {}
    if home:
        for m in home.modules.values():
            try:
                mine = m.folder.resolve().is_relative_to(first_party)
            except (OSError, ValueError):
                mine = False
            if not mine:
                n = len(alias) + 1
                alias[m.id] = f"custom-module-{n}"
                sc.learn(m.id, alias[m.id], whole_word=True, minimum=2)
                sc.learn(m.name, alias[m.id], whole_word=True, minimum=2)
                for j in m.jobs:
                    sc.learn(j.full_id, f"{alias[m.id]}.{j.id}", minimum=2)

    out: list[str] = [HEADER, "", f"Made: {now.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%MZ')} (report format {SCHEMA})", ""]

    out += ["== Versions ==", f"Midstory: {__version__}", f"Python: {platform.python_version()}",
            f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
            f"Claude Code: {sc.scrub(_claude_version(raw_doctor))}", ""]

    out += ["== Timers and the Lookout =="] + _scheduler_lines(home_path) + [""]

    out += ["== Doctor =="]
    for ok, text, *_ in raw_doctor:
        out.append({True: "ok: ", False: "PROBLEM: ", None: "note: "}.get(ok, "note: ") + sc.scrub(str(text)))
    out.append("")

    runs = _read_runs(home_path)
    staged_total: dict[str, int] = {}
    out.append("== Modules and jobs ==")
    if home is None:
        out.append("The home could not be opened (see Doctor).")
    else:
        defaults = {j.full_id: j.schedule for m in home.modules.values() for j in m.jobs}
        try:
            schedule = scheduler.load_schedule(home_path, defaults)
            sched_note = ""
        except MidstoryError:
            schedule = {k: scheduler.parse_spec(v) for k, v in defaults.items()}
            sched_note = " (schedule.toml has a problem; showing the module's own)"
        for m in home.modules.values():
            try:
                allowed = "allowed" if approvals.is_approved(home_path, m) else "waiting to be allowed"
            except MidstoryError:
                allowed = "allowed state unknown"
            switched = "" if home.config.modules.get(m.id, True) else ", switched off in config"
            name = alias.get(m.id, m.id)
            version = m.version if re.fullmatch(r"[\w.+-]{1,20}", m.version) else "?"
            out.append(f"Module {name} (version {version}): {allowed}{switched}")
            for j in m.jobs:
                jname = f"{alias[m.id]}.{j.id}" if m.id in alias else j.full_id
                spec = schedule.get(j.full_id)
                when = "off" if spec is None else _spec_words(spec)
                out.append(f"  Job {jname}: state {jobstate.get_state(home_path, j.full_id)}, schedule {when}{sched_note}")
                mine = runs.get(j.full_id, [])[-RUNS_PER_JOB:]
                if not mine:
                    out.append("    no runs yet")
                for r in reversed(mine):
                    out.append("    " + r.text)
                    for k, v in r.staged.items():
                        staged_total[k] = staged_total.get(k, 0) + v
    out.append("")

    out.append("== Open asks (counts only) ==")
    try:
        open_asks = asks.list_open(home_path) if home else []
        cards = sum(1 for a in open_asks if a.is_card)
        out += [f"Questions: {len(open_asks) - cards}", f"Cards: {cards}", f"Blocking jobs: {sum(1 for a in open_asks if a.blocks)}"]
    except MidstoryError:
        out.append("The asks could not be read.")
    out.append("")

    out.append(f"== Staged inputs (files given to the last {RUNS_PER_JOB} runs of each job, by kind) ==")
    out += [f"{k}: {staged_total.get(k, 0)}" for k in _KINDS]
    out.append("")

    out.append(f"== Logs (last {LOG_LINES} lines of each, cleaned) ==")
    logs = home_path / "logs"
    try:
        files = sorted(p for p in logs.iterdir() if p.suffix == ".log" and p.is_file() and not p.is_symlink())[:LOG_FILES]
    except OSError:
        files = []
    if not files:
        out.append("No logs yet.")
    for i, p in enumerate(files, 1):
        out.append(f"--- {p.name if p.name in _KNOWN_LOGS else f'other-{i}.log'} ---")
        for line in _tail(p, LOG_LINES):
            out.append(sc.scrub(line, quoted=True)[:LINE_CAP])
    out.append("")
    return "\n".join(out)


def default_path(home: Path, now: datetime | None = None) -> Path:
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return Path(home) / "logs" / f"midstory-report-{stamp}.txt"


def write(text: str, path: Path) -> Path:
    """Write the report to a new file (mode 600). Never overwrites a file."""
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Refused("That file already exists, so the report was not written; pick another name with --out.") from None
    except OSError:
        raise Refused("The report file could not be written; check the folder with --out.") from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def summary(text: str) -> str:
    """One paragraph saying what is in the report, with the counts the reader will want."""
    problems = sum(1 for ln in text.splitlines() if ln.startswith("PROBLEM: "))
    return (
        "The report holds: version numbers (Midstory, Python, your system, Claude Code); whether the timers and the Lookout "
        "service are installed and running; doctor's lines "
        f"({problems} marked PROBLEM); each module and job with its state, schedule and its last {RUNS_PER_JOB} runs "
        "(outcome, time taken, cost, error kind); how many asks are open and of what kind; how many input files were staged, by "
        f"kind; and the last {LOG_LINES} lines of each log with names, paths, links, addresses and tokens taken out. It holds none of "
        "your notes, calendar or transcript text. Please read it before you send it."
    )
