"""Status: the run record and the quiet status view, showing only what needs attention.

Named in CONTRACTS.md section 3, step 6 (status, cost, duration, proposal, diff and log go to the run record; failures go to
status). Status stays quiet unless something matters: failures show on the status page at once, but a push is sent only for
something critical, something that needs the person, or a job that has been failing for hours.

Reads (never writes, except `state/status.json` in `due_alerts`): `runs/<run_id>/record.json`, `changes/<run_id>/journal.json`
and the open asks. Sending an alert is not built here.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory import asks as _asks
from midstory.agents import FAILURE_SENTENCES
from midstory.errors import MidstoryError
from midstory.ids import is_run_id

RUN_SCHEMA = "midstory.run/1"
STATE_SCHEMA = "midstory.status-state/1"
CRITICAL_DAYS = 7

# Statuses that count toward a failing streak. `ok` ends it; `stopped` (the person stopped it) is neither.
_FAILING = frozenset({"refused", "failed", "timed_out", "blocked_privacy"})
_STATUSES = _FAILING | {"ok", "stopped"}

_WORDS = {
    "ok": "ok",
    "refused": "refused",
    "failed": "failed",
    "timed_out": "timed out",
    "blocked_privacy": "blocked by privacy settings",
    "stopped": "stopped",
}

_RUN_ID_TEXT = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")


class StatusError(MidstoryError):
    """The status state could not be saved. The message says what to check."""


@dataclass(frozen=True)
class JobHealth:
    job: str
    state: str
    never_run: bool
    last_run: datetime | None
    last_status: str | None
    last_reason: str | None
    last_ok: datetime | None
    consecutive_failures: int
    failing_since: datetime | None
    streak_status: str | None  # status of the newest run in the failing streak
    streak_reason: str | None
    cost_24h: float
    cost_7d: float

    @property
    def failing(self) -> bool:
        return self.consecutive_failures > 0


@dataclass(frozen=True)
class Critical:
    key: str
    text: str
    when: datetime
    alert_text: str = ""  # what a push says: counts only, never a note's name (a name can be one a model chose)


@dataclass(frozen=True)
class Summary:
    now: datetime
    jobs: tuple[JobHealth, ...]
    open_asks: int
    blockers: int
    critical: tuple[Critical, ...]
    problems: tuple[str, ...]
    all_well: bool


@dataclass(frozen=True)
class Alert:
    kind: str  # "critical", "needs_you" or "failing"
    key: str
    title: str
    body: str
    count: int = 0  # for "needs_you": how many questions are waiting


# ------------------------------------------------------------------------------------------------ reading


def _aware(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now needs a time with a UTC offset")
    return now


def _parse_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("not a time")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("no UTC offset")
    return dt


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _run_dirs(home: Path, sub: str) -> list[Path]:
    base = Path(home) / sub
    try:
        return sorted(p for p in base.iterdir() if p.is_dir() and is_run_id(p.name))
    except OSError:
        return []


@dataclass(frozen=True)
class _Run:
    job: str
    status: str
    reason: str | None
    started: datetime
    finished: datetime
    cost: float


def _load_run(path: Path) -> _Run:
    d = _read_json(path)
    if d.get("schema") != RUN_SCHEMA:
        raise ValueError("other schema")
    job, status = d.get("job"), d.get("status")
    if not isinstance(job, str) or status not in _STATUSES:
        raise ValueError("bad fields")
    started = _parse_time(d.get("started"))
    finished = _parse_time(d["finished"]) if d.get("finished") is not None else started
    cost = d.get("cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        cost = 0.0
    reason = d.get("reason")
    return _Run(job, status, reason if isinstance(reason, str) else None, started, finished, float(cost))


def _count_problem(n: int, what: str) -> list[str]:
    if n == 0:
        return []
    if n == 1:
        return [f"One {what} could not be read and was left out."]
    return [f"{n} {what}s could not be read and were left out."]


def _load_runs(home: Path) -> tuple[list[_Run], list[str]]:
    runs: list[_Run] = []
    skipped = 0
    for d in _run_dirs(home, "runs"):
        try:
            runs.append(_load_run(d / "record.json"))
        except (OSError, ValueError, KeyError, TypeError):
            skipped += 1
    return runs, _count_problem(skipped, "run record")


def _run_id_time(run_id: str) -> datetime:
    return datetime.strptime(run_id[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def _critical(home: Path, now: datetime) -> tuple[list[Critical], list[str]]:
    found: list[Critical] = []
    unreadable = 0
    cutoff = now - timedelta(days=CRITICAL_DAYS)
    for d in _run_dirs(home, "changes"):
        when = _run_id_time(d.name)
        if when < cutoff:
            continue
        try:
            journal = _read_json(d / "journal.json")
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            unreadable += 1
            continue
        if journal.get("state") == "rolled_back":
            day = when.strftime("%d %b")
            left = _left_titles(journal)
            alert_text = ""
            if left:
                n_left = len([p for p in journal["left_as_found"] if isinstance(p, str)]) or 1
                alert_text = (
                    f"A change to your notes failed part-way on {day} and was put back, except for "
                    f"{_plural(n_left, 'note', 'notes')} you had edited meanwhile. "
                    "Midstory's text is saved next to your edits; look them over. "
                    "`midstory undo --force RUN` can still reverse the change (RUN is the run's id in `midstory history`)."
                )
                text = (
                    f"A change to your notes failed part-way on {day} and was put back, except for notes you had edited "
                    f"meanwhile. Those were left as you edited them: {left}. "
                    "Midstory's text is saved next to your edits; look them over. "
                    "`midstory undo --force RUN` can still reverse the change (RUN is the run's id in `midstory history`)."
                )
            else:
                text = (
                    f"A change to your notes failed part-way on {day} and was put back. "
                    "Your notes should be as they were; look them over, and undo or retry the change."
                )
            found.append(Critical(key=f"critical:{d.name}", text=text, when=when, alert_text=alert_text or text))
    return found, _count_problem(unreadable, "change record")


# ------------------------------------------------------------------------------------------------ health


def _left_titles(journal: dict) -> str:
    """The notes a rollback left as the person edited them, by title (file name without folder or extension), as one phrase.

    Titles come from file names, so they are cut short, stripped of control characters and capped at three; paths never show.
    """
    left = journal.get("left_as_found")
    if not isinstance(left, list):
        return ""
    titles = []
    for p in left:
        if not isinstance(p, str):
            continue
        t = "".join(c for c in Path(p).stem if c.isprintable() and c not in "`/\\").strip()[:60]
        if t:
            titles.append(t)
    if not titles:
        return "" if not left else "some notes"
    shown = ", ".join(titles[:3])
    return shown + (f" and {len(titles) - 3} more" if len(titles) > 3 else "")


def _health(job: str, state: str, runs: list[_Run], now: datetime) -> JobHealth:
    mine = sorted((r for r in runs if r.job == job), key=lambda r: r.started)
    if not mine:
        return JobHealth(job, state, True, None, None, None, None, 0, None, None, None, 0.0, 0.0)
    last = mine[-1]
    oks = [r for r in mine if r.status == "ok"]
    streak: list[_Run] = []
    for r in reversed(mine):
        if r.status == "stopped":
            continue
        if r.status not in _FAILING:
            break
        streak.append(r)
    c24 = sum(r.cost for r in mine if r.started >= now - timedelta(hours=24))
    c7 = sum(r.cost for r in mine if r.started >= now - timedelta(days=7))
    return JobHealth(
        job=job, state=state, never_run=False,
        last_run=last.started, last_status=last.status, last_reason=last.reason,
        last_ok=max(r.finished for r in oks) if oks else None,
        consecutive_failures=len(streak),
        failing_since=streak[-1].started if streak else None,
        streak_status=streak[0].status if streak else None,
        streak_reason=streak[0].reason if streak else None,
        cost_24h=round(c24, 6), cost_7d=round(c7, 6),
    )


def _health_from(jobs: dict[str, str], runs: list[_Run], now: datetime) -> list[JobHealth]:
    out = [_health(j, s, runs, now) for j, s in jobs.items()]
    return sorted(out, key=lambda h: (not h.failing, h.job))


def job_health(home: Path, jobs: dict[str, str], now: datetime) -> list[JobHealth]:
    """Health of each known job, failing first, then by job id."""
    now = _aware(now)
    runs, _ = _load_runs(home)
    return _health_from(jobs, runs, now)


def voice_lines(home: Path) -> list[str]:
    """Plain lines about voice notes, only when something matters (waiting for a speech-to-text program, held, failed). Quiet
    otherwise; never raises. Ids and counts only: never a transcript."""
    try:
        from midstory import itemnotes, voice

        line = itemnotes.shadow_wait_line(home)
        return voice.waiting_lines(home) + ([line] if line else [])
    except Exception:  # noqa: BLE001 - status must always render
        return []


def summary(home: Path, jobs: dict[str, str], now: datetime) -> Summary:
    now = _aware(now)
    runs, problems = _load_runs(home)
    health = _health_from(jobs, runs, now)
    critical, more = _critical(home, now)
    open_asks = _asks.list_open(home, now)
    blockers = sum(1 for a in open_asks if a.blocks)
    all_well = not any(h.failing for h in health) and blockers == 0 and not critical
    problems = problems + wispr_lines(home, now) + voice_lines(home)
    return Summary(
        now=now, jobs=tuple(health), open_asks=len(open_asks), blockers=blockers,
        critical=tuple(sorted(critical, key=lambda c: c.when, reverse=True)),
        problems=tuple(problems + more), all_well=all_well,
    )


# ------------------------------------------------------------------------------------------------ text


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _ago(when: datetime | None, now: datetime) -> str:
    if when is None:
        return "never"
    secs = (now - when).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 3600 * 2:
        return f"{int(secs // 60)} min ago"
    if secs < 86400 * 2:
        return f"{int(secs // 3600)} h ago"
    return f"{int(secs // 86400)} days ago"


def _safe_reason(reason: str | None) -> str:
    """A run's reason, only if it is one plain sentence with no path or run id in it."""
    if not reason or "/" in reason or "\\" in reason or "\n" in reason or _RUN_ID_TEXT.search(reason):
        return ""
    return " " + reason.strip().rstrip(".") + "."


_NEXT = {
    "blocked_privacy": "Change the privacy setting for that data, or pick a model it allows.",
    "refused": "Read the reason and fix what it names, then run the job again.",
    "timed_out": "Try it again, or give the job more time.",
    "failed": "Run it again; if it keeps failing, look at its log.",
}


_CAUSE_OF = {sentence: key for key, sentence in FAILURE_SENTENCES.items()}


def recognised_cause(h: JobHealth) -> str | None:
    """The recognised cause of a job's failing streak (a key of `agents.FAILURE_SENTENCES`), if its newest run's reason is one
    of the runner's fixed cause sentences."""
    return _CAUSE_OF.get(h.streak_reason or "") if h.streak_status == "failed" else None


def _failing_line(h: JobHealth, now: datetime, *, with_reason: bool = True) -> str:
    what = {
        "blocked_privacy": "was blocked by your privacy settings",
        "refused": "was refused",
        "timed_out": "ran out of time",
        "failed": "failed",
    }.get(h.streak_status or "", "had a problem")
    since = ""
    if h.consecutive_failures > 1 and h.failing_since is not None:
        since = f" {h.consecutive_failures} times in a row, since {_ago(h.failing_since, now)}"
    cause = recognised_cause(h)
    if cause:  # the cause's own sentence says what to do, and is fixed text, so alerts may carry it
        return f"{h.job} {what}{since}. {FAILURE_SENTENCES[cause]}"
    nxt = _NEXT.get(h.streak_status or "", _NEXT["failed"])
    reason = _safe_reason(h.streak_reason) if with_reason else ""  # alerts leave the machine: fixed text only
    return f"{h.job} {what}{since}.{reason} {nxt}"


def render_text(s: Summary) -> str:
    if s.all_well and not s.problems:
        total = len(s.jobs)
        never = sum(1 for h in s.jobs if h.never_run)
        if total == 0:
            first = "No jobs are set up yet."
        elif never == 0:
            first = f"All {total} jobs ran as planned." if total > 1 else "The job ran as planned."
        else:
            first = f"{total - never} of {_plural(total, 'job', 'jobs')} ran as planned; {never} not yet."
        if s.open_asks == 0:
            second = "Nothing is waiting on you."
        else:
            second = f"{_plural(s.open_asks, 'question is', 'questions are')} waiting for you, but nothing is stuck."
        return f"{first} {second}\n"

    lines: list[str] = []
    for c in s.critical:
        lines.append(f"Critical: {c.text}")
    if s.blockers:
        lines.append(
            f"{_plural(s.blockers, 'job is', 'jobs are')} held up until you answer a question. "
            "Answer the waiting questions to let the work go on."
        )
    failing = [h for h in s.jobs if h.failing]
    by_cause: dict[str, list[JobHealth]] = {}
    for h in failing:
        if (c := recognised_cause(h)) is not None:
            by_cause.setdefault(c, []).append(h)
    said: set[str] = set()
    for h in failing:
        c = recognised_cause(h)
        if c is None or len(by_cause[c]) < 2:
            lines.append(_failing_line(h, s.now))
        elif c not in said:  # several jobs with one cause: say it once
            said.add(c)
            since = min((x.failing_since for x in by_cause[c] if x.failing_since is not None), default=None)
            when = f" since {_ago(since, s.now)}" if since is not None else ""
            tail = "" if c == "usage_limit" else " They will run again at their next time."
            lines.append(f"{len(by_cause[c])} jobs could not run{when}: {FAILURE_SENTENCES[c]}{tail}")
    lines.extend(s.problems)

    if s.jobs:
        rows = [("Job", "State", "Last run", "Result")]
        for h in s.jobs:
            result = "not run yet" if h.never_run else _WORDS.get(h.last_status or "", "unknown")
            rows.append((h.job, h.state, _ago(h.last_run, s.now), result))
        widths = [max(len(r[i]) for r in rows) for i in range(4)]
        lines.append("")
        for r in rows:
            lines.append("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------------ alerts


def alerts(s: Summary, now: datetime, failing_hours: float = 6) -> list[Alert]:
    """What deserves a push: each rolled-back write, any open blocker, any job failing for `failing_hours` or more."""
    now = _aware(now)
    out: list[Alert] = []
    for c in s.critical:
        out.append(Alert("critical", c.key, "A change to your notes was put back", c.alert_text[:599]))
    if s.blockers:
        out.append(Alert(
            "needs_you", "needs_you",
            "A job is waiting for your answer" if s.blockers == 1 else f"{s.blockers} jobs are waiting for your answers",
            "Some work cannot go on until you answer. Open your questions and answer them.",
            s.open_asks,
        ))
    for h in s.jobs:
        if h.failing_since is not None and now - h.failing_since >= timedelta(hours=failing_hours):
            hours = int((now - h.failing_since).total_seconds() // 3600)
            out.append(Alert(
                "failing", f"failing:{h.job}", f"{h.job} has been failing for {hours} hours"[:79],
                _failing_line(h, now, with_reason=False)[:599],
            ))
    return out


def _state_path(home: Path) -> Path:
    return Path(home) / "state" / "status.json"


def _load_sent(home: Path) -> dict[str, datetime]:
    try:
        d = _read_json(_state_path(home))
        if d.get("schema") != STATE_SCHEMA or not isinstance(d.get("sent"), dict):
            return {}
        return {k: _parse_time(v) for k, v in d["sent"].items()}
    except (OSError, ValueError, TypeError):
        return {}


def _save_sent(home: Path, sent: dict[str, datetime]) -> None:
    path = _state_path(home)
    data = {"schema": STATE_SCHEMA, "sent": {k: v.isoformat(timespec="seconds") for k, v in sorted(sent.items())}}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".status-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as e:
        raise StatusError("The status state could not be saved; check that the home folder can be written to.") from e


def due_alerts(home: Path, alerts: list[Alert], now: datetime, repeat_hours: float = 24) -> list[Alert]:
    """The alerts not sent in the last `repeat_hours`. Records them, and forgets keys that no longer alert."""
    now = _aware(now)
    sent = _load_sent(home)
    keep = {a.key for a in alerts}
    new = {k: v for k, v in sent.items() if k in keep}
    due: list[Alert] = []
    for a in alerts:
        last = new.get(a.key)
        if last is None or now - last >= timedelta(hours=repeat_hours):
            due.append(a)
            new[a.key] = now
    if new != sent:
        _save_sent(home, new)
    return due


# ------------------------------------------------------------------------------------------------ Wispr Flow


def _day(when: datetime, zone: str) -> str:
    from zoneinfo import ZoneInfo

    try:
        local = when.astimezone(ZoneInfo(zone))
    except Exception:  # noqa: BLE001 - a bad zone name must not hide the status page
        local = when
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b')}"


def wispr_lines(home: Path, now: datetime) -> list[str]:
    """Quiet status lines for the Wispr Flow source: nothing while all is well, and nothing if it isn't set up.

    Reads `state/wispr.json` and config.toml only. Titles never appear (the state holds none, and none is read). Never raises.
    """
    from midstory import config as _config
    from midstory import privacy as _privacy
    from midstory.feeds import wispr as _wispr
    from midstory.feeds.files import FeedError

    now = _aware(now)
    if not _privacy.wispr_set_up(home):
        return []
    zone, max_usd = "UTC", 1.0
    try:
        cfg = _config.load(home)
        zone = cfg.zone
        max_usd = float(_config.wispr_settings(cfg)["max_usd_per_day"])
    except MidstoryError:
        pass
    try:
        state = _wispr.load_state(home)
    except FeedError as e:
        return [f"Wispr Flow: {str(e).rstrip('.')}."]
    out: list[str] = []

    def when(key: str, table: dict | None = None) -> datetime | None:
        try:
            return _parse_time((table if table is not None else state).get(key))
        except (ValueError, TypeError):
            return None

    signin = state.get("signin") if isinstance(state.get("signin"), dict) else {}
    if signin.get("status") == "needs_signin":
        since = when("signed_out_since") or when("checked", signin)
        shown = f" since {_day(since, zone)}" if since else ""
        out.append(f"Wispr Flow: signed out{shown}; meetings wait in Wispr until you sign in again (midstory transcripts wispr login).")
    elif int(state.get("failures") or 0) > 0:
        last = when("last_ok") or when("first_sync")
        if last is not None and now - last >= timedelta(hours=24):
            said = state.get("last_problem")
            tail = f"; the last try said: {said.strip()}" if isinstance(said, str) and said.strip() else ""
            out.append(f"Wispr Flow: nothing fetched since {_day(last, zone)}{tail}")
    today = now.astimezone(timezone.utc).date().isoformat()
    try:
        spent = float(state["cost_by_day"].get(today, 0.0))
    except (TypeError, ValueError):
        spent = 0.0
    if spent >= max_usd:
        out.append("Wispr Flow: today's cost limit is reached; fetching resumes tomorrow.")
    if any(
        isinstance(e, dict) and e.get("status") == "too_long" and (t := when("at", e)) is not None and now - t <= timedelta(days=3)
        for e in state["meetings"].values()
    ):
        out.append("Wispr Flow: a meeting transcript was over the size limit and was left out.")
    return out
