"""Scheduler: decides which jobs are due and installs the one-minute ticker that asks.

Named in CONTRACTS.md section 3 (the `schedule` field: "07:15", "hourly", "weekly mon 08:00", in the user's configured zone).

One ticker, not one OS timer per job: the OS runs `midstory tick --home <home>` once a minute (launchd, a systemd user timer,
or a crontab line). `tick` works out in Python which jobs are due from the schedule and the last slot each job ran, so catch-up
after sleep and clock changes are plain code. A job missed many times runs once; a local time skipped by a clock change runs
once; a local time that happens twice runs on its first occurrence only.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time as _time
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Union
from zoneinfo import ZoneInfo

try:  # tomllib is 3.11+; tomli is the declared dependency on 3.10
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

from midstory import config as _config
from midstory.errors import MidstoryError

UTC = timezone.utc
SCHEDULE_SCHEMA = "midstory.schedule/1"
STATE_SCHEMA = "midstory.scheduler-state/1"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FORMS = (
    'a schedule is one of: "HH:MM" (every day at that time, 24-hour), "hourly" (every hour on the hour), '
    'or "weekly <mon|tue|wed|thu|fri|sat|sun> HH:MM"'
)


class SchedulerError(MidstoryError):
    """A schedule, schedule file, state file or unit is wrong; the message is a plain sentence."""


# ---------------------------------------------------------------- specs and slots


@dataclass(frozen=True)
class Spec:
    kind: str  # "daily" | "hourly" | "weekly"
    at: Optional[time] = None
    weekday: Optional[int] = None  # 0 = Monday


def _parse_hhmm(text: str, whole: str) -> time:
    parts = text.split(":")
    ok = (
        len(parts) == 2
        and all(p.isascii() and p.isdigit() for p in parts)
        and len(parts[0]) in (1, 2)
        and len(parts[1]) == 2
        and int(parts[0]) < 24
        and int(parts[1]) < 60
    )
    if not ok:
        raise SchedulerError(f'"{whole}" is not a schedule: {FORMS}.')
    return time(int(parts[0]), int(parts[1]))


def parse_spec(text: str) -> Spec:
    if not isinstance(text, str):
        raise SchedulerError(f"A schedule must be text: {FORMS}.")
    words = text.strip().split()
    if len(words) == 1 and words[0] == "hourly":
        return Spec("hourly")
    if len(words) == 1 and ":" in words[0]:
        return Spec("daily", at=_parse_hhmm(words[0], text))
    if len(words) == 3 and words[0] == "weekly" and words[1] in DAYS:
        return Spec("weekly", at=_parse_hhmm(words[2], text), weekday=DAYS.index(words[1]))
    raise SchedulerError(f'"{text}" is not a schedule: {FORMS}.')


def _zone(zone: Union[str, ZoneInfo]) -> ZoneInfo:
    if isinstance(zone, ZoneInfo):
        return zone
    try:
        return ZoneInfo(zone)
    except Exception as exc:
        raise SchedulerError(f'"{zone}" is not a time zone this machine knows (try a name like "Europe/Berlin").') from exc


def _local_to_utc(day, at: time, zone: ZoneInfo) -> datetime:
    """The UTC moment of a local wall time. A time in a spring-forward gap maps to the first moment after the gap; a time
    that happens twice maps to its first occurrence."""
    naive = datetime.combine(day, at)
    first = naive.replace(tzinfo=zone, fold=0)
    as_utc = first.astimezone(UTC)
    if as_utc.astimezone(zone).replace(tzinfo=None) == naive:
        return as_utc  # exists (fold=0 is the first occurrence when it happens twice)
    # In a gap: fold=0 uses the offset from before the change, fold=1 the one after; the change lies between.
    after = naive.replace(tzinfo=zone, fold=1).utcoffset()
    lo = naive.replace(tzinfo=zone, fold=1).astimezone(UTC) - timedelta(minutes=1)
    hi = as_utc
    while hi - lo > timedelta(minutes=1):
        mid = (lo + (hi - lo) // 2).replace(second=0, microsecond=0)
        if mid.astimezone(zone).utcoffset() == after:
            hi = mid
        else:
            lo = mid
    return hi


def latest_slot(spec: Spec, now: datetime, zone: Union[str, ZoneInfo]) -> datetime:
    """The most recent scheduled moment at or before `now`, aware, in UTC."""
    zone = _zone(zone)
    if now.tzinfo is None:
        raise SchedulerError("`now` must carry a UTC offset.")
    now = now.astimezone(UTC)
    local = now.astimezone(zone)
    if spec.kind == "hourly":
        off = int((local.utcoffset() or timedelta(0)).total_seconds())
        ts = (int(now.timestamp()) + off) // 3600 * 3600 - off
        return datetime.fromtimestamp(ts, UTC)
    day = local.date()
    for back in range(0, 16):
        d = day - timedelta(days=back)
        if spec.kind == "weekly" and d.weekday() != spec.weekday:
            continue
        slot = _local_to_utc(d, spec.at, zone)
        if slot <= now:
            return slot
    raise SchedulerError("Could not find a schedule slot.")  # pragma: no cover


def next_slot(spec: Spec, after: datetime, zone: Union[str, ZoneInfo]) -> datetime:
    """The first scheduled moment strictly after `after`, aware, in UTC. Gaps and repeated hours work as in `latest_slot`."""
    zone = _zone(zone)
    if after.tzinfo is None:
        raise SchedulerError("`after` must carry a UTC offset.")
    after = after.astimezone(UTC)
    if spec.kind == "hourly":
        return latest_slot(spec, after, zone) + timedelta(hours=1)
    day = after.astimezone(zone).date()
    for ahead in range(0, 16):
        d = day + timedelta(days=ahead)
        if spec.kind == "weekly" and d.weekday() != spec.weekday:
            continue
        slot = _local_to_utc(d, spec.at, zone)
        if slot > after:
            return slot
    raise SchedulerError("Could not find the next time for this schedule.")  # pragma: no cover


def due(
    jobs: dict[str, Spec], state: dict[str, datetime], now: datetime, zone: Union[str, ZoneInfo]
) -> list[str]:
    """Jobs whose latest slot is later than the last slot they ran. Several missed slots give one run. A job not in `state`
    is never due (see `first_seen`). Sorted by slot, then id."""
    out = []
    for job, spec in jobs.items():
        if job not in state:
            continue
        slot = latest_slot(spec, now, zone)
        if slot > state[job]:
            out.append((slot, job))
    return [job for _, job in sorted(out)]


def first_seen(
    jobs: dict[str, Spec], state: dict[str, datetime], now: datetime, zone: Union[str, ZoneInfo]
) -> dict[str, datetime]:
    """For jobs never seen before: their latest slot, to be recorded as done so enabling a schedule starts no burst."""
    return {job: latest_slot(spec, now, zone) for job, spec in jobs.items() if job not in state}


# ---------------------------------------------------------------- schedule file


def load_schedule(home: Union[str, Path], defaults: dict[str, str]) -> dict[str, Spec]:
    """`defaults` maps full job ids to manifest schedules. `schedule.toml` in the home may override or disable per job."""
    jobs = {job: parse_spec(text) for job, text in defaults.items()}
    path = Path(home) / "schedule.toml"
    if not path.exists():
        return jobs
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise SchedulerError(f"schedule.toml is not valid TOML: {exc}.") from exc
    if data.get("schema") != SCHEDULE_SCHEMA:
        raise SchedulerError(f'schedule.toml must start with schema = "{SCHEDULE_SCHEMA}".')
    extra = set(data) - {"schema", "jobs"}
    if extra:
        raise SchedulerError(f"schedule.toml has an unknown key: {sorted(extra)[0]}.")
    table = data.get("jobs", {})
    if not isinstance(table, dict):
        raise SchedulerError("schedule.toml: [jobs] must be a table of jobs.")
    for job, entry in table.items():
        if job not in defaults:
            raise SchedulerError(f'schedule.toml names a job that does not exist: "{job}".')
        if not isinstance(entry, dict):
            raise SchedulerError(f'schedule.toml: job "{job}" must be a table.')
        bad = set(entry) - {"schedule", "enabled"}
        if bad:
            raise SchedulerError(f'schedule.toml: job "{job}" has an unknown key: {sorted(bad)[0]} (use schedule or enabled).')
        if "enabled" in entry:
            if not isinstance(entry["enabled"], bool):
                raise SchedulerError(f'schedule.toml: job "{job}": enabled must be true or false.')
            if not entry["enabled"]:
                jobs.pop(job, None)
                continue
        if "schedule" in entry:
            jobs[job] = parse_spec(entry["schedule"])
    return jobs


# ---------------------------------------------------------------- state


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def state_path(home: Union[str, Path]) -> Path:
    return Path(home) / "state" / "scheduler.json"


def _read_records(home: Union[str, Path]) -> dict:
    path = state_path(home)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema") != STATE_SCHEMA:
            raise SchedulerError(f'state/scheduler.json has an unknown schema; this version reads "{STATE_SCHEMA}".')
        return {
            job: {
                "slot": datetime.fromisoformat(rec["slot"]).astimezone(UTC),
                "started": datetime.fromisoformat(rec["started"]).astimezone(UTC),
            }
            for job, rec in data["jobs"].items()
        }
    except SchedulerError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SchedulerError("state/scheduler.json is damaged; move it aside and the scheduler will start fresh.") from exc


def read_state(home: Union[str, Path]) -> dict[str, datetime]:
    """Job id -> the last slot it ran (aware UTC)."""
    return {job: rec["slot"] for job, rec in _read_records(home).items()}


def write_state(home: Union[str, Path], slots: dict[str, datetime], started: dict[str, datetime]) -> None:
    """Atomic: temporary file in the same folder, fsync, os.replace."""
    path = state_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs = {job: {"slot": _iso(slot), "started": _iso(started.get(job, slot))} for job, slot in sorted(slots.items())}
    body = json.dumps({"schema": STATE_SCHEMA, "jobs": jobs}, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".scheduler-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- tick


def _home_zone(home: Path) -> str:
    """`[time] zone` from the home's config; UTC when the home has no config yet. A broken config stops the tick (it is logged)
    rather than running jobs at the wrong hour."""
    if not (home / "config.toml").exists():
        return "UTC"
    try:
        return _config.load(home).zone
    except MidstoryError as exc:
        raise SchedulerError(f"The home's config can't be read, so no job was started: {exc}") from None


def _log(home: Path, now: datetime, message: str) -> None:
    logs = home / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    line = " ".join(message.split())
    with open(logs / "scheduler.log", "a", encoding="utf-8") as fh:
        fh.write(f"{_iso(now)} {line}\n")


def tick(
    home: Union[str, Path],
    *,
    defaults: dict[str, str],
    run_job: Callable[[str], object],
    now: Optional[datetime] = None,
    zone: Union[str, ZoneInfo, None] = None,
) -> list[str]:
    """Start every due job once and return their ids. `zone` defaults to `[time] zone` in the home's config.toml, else UTC."""
    home = Path(home)
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if (home / "STOP").exists():
        return []
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "scheduler.lock", "a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return []  # another tick is running; never pile up
        try:
            try:
                zone = _zone(zone if zone is not None else _home_zone(home))
                jobs = load_schedule(home, defaults)
                records = _read_records(home)
            except SchedulerError as exc:
                _log(home, now, f"scheduler: {exc}")
                return []
            slots = {j: r["slot"] for j, r in records.items()}
            started = {j: r["started"] for j, r in records.items()}
            new = first_seen(jobs, slots, now, zone)
            if new:
                slots.update(new)
                started.update({j: now for j in new})
                write_state(home, slots, started)
            ran = []
            for job in due(jobs, slots, now, zone):
                slots[job] = latest_slot(jobs[job], now, zone)
                started[job] = now
                write_state(home, slots, started)  # before running, so a crash never loops
                ran.append(job)
                try:
                    run_job(job)
                except Exception as exc:
                    _log(home, now, f"job {job} failed: {type(exc).__name__}: {exc}")
            return ran
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


# ---------------------------------------------------------------- installing the ticker

BACKENDS = ("launchd", "systemd", "cron")


def resolve_home(home: Union[str, Path]) -> Path:
    """The one spelling of a home path: `~` expanded and symlinks followed (`/tmp` is `/private/tmp` on a Mac). A folder that
    does not exist yet is resolved through its nearest existing parent, with the rest appended."""
    return Path(home).expanduser().resolve()


def unit_hash(home: Union[str, Path]) -> str:
    return hashlib.sha256(os.path.realpath(home).encode("utf-8")).hexdigest()[:8]


def label(home: Union[str, Path]) -> str:
    return f"midstory.tick.{unit_hash(home)}"


def lookout_label(home: Union[str, Path]) -> str:
    return f"midstory.lookout.{unit_hash(home)}"


def lookout_service(home: Union[str, Path]) -> str:
    """The systemd service name of this home's Lookout."""
    return f"midstory-lookout-{unit_hash(home)}.service"


def _systemd_quote(arg: str) -> str:
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _names(home) -> tuple[str, str, str, str]:
    h = unit_hash(home)
    return f"midstory.tick.{h}.plist", f"midstory-tick-{h}.service", f"midstory-tick-{h}.timer", f"midstory-tick-{h}"


DEV_ENV = "MIDSTORY_DEV"  # dev mode (midstory/devlog.py): a unit carries it only when it was installed while dev mode was on
SERVICE_FLAG = "--service"  # on the rendered `tick` and `lookout` commands: only a process a service started watches the version stamp


def _cron_line(home: str, command: list[str], marker: bool = True, dev: bool = False) -> str:
    args = " ".join(shlex.quote(a) for a in [*(["env", f"{DEV_ENV}=1"] if dev else []), *command, "tick", "--home", home, *([SERVICE_FLAG] if marker else [])])
    log = shlex.quote(str(Path(home) / "logs" / "tick.log"))
    body = f"* * * * * {args} >> {log} 2>&1".replace("%", "\\%")  # a bare % means a newline in crontab
    return f"{body} # {_names(home)[3]}"


def render(
    backend: str, *, home: Union[str, Path], command: list[str], path_env: str, lookout: bool = False, marker: bool = True,
    dev: bool = False,
) -> dict[str, str]:
    """File name -> content. No file I/O (the home path is only resolved to name the unit). With `lookout`, also the unit
    that keeps the Lookout running (none for cron: a crontab cannot keep a server alive). `marker` adds `--service` to the
    commands (only `check` turns it off, to recognise units an older Midstory wrote). With `dev`, every unit also carries
    `MIDSTORY_DEV=1`; without it the output is exactly what it always was."""
    home = str(resolve_home(home))
    flag = [SERVICE_FLAG] if marker else []
    dev_env = {DEV_ENV: "1"} if dev else {}
    plist_name, service, timer, _tag = _names(home)
    if backend == "launchd":
        log = str(Path(home) / "logs" / "tick.log")
        data = {
            "Label": label(home),
            "ProgramArguments": [*command, "tick", "--home", home, *flag],
            "StartInterval": 60,
            "RunAtLoad": False,
            "EnvironmentVariables": {"PATH": path_env, **dev_env},
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        out = {plist_name: plistlib.dumps(data).decode("utf-8")}
        if lookout:
            llog = str(Path(home) / "logs" / "lookout.log")
            ldata = {
                "Label": lookout_label(home),
                "ProgramArguments": [*command, "lookout", "--home", home, *flag],
                "RunAtLoad": True,
                "KeepAlive": True,
                "EnvironmentVariables": {"PATH": path_env, **dev_env},
                "StandardOutPath": llog,
                "StandardErrorPath": llog,
            }
            out[f"{lookout_label(home)}.plist"] = plistlib.dumps(ldata).decode("utf-8")
        return out
    if backend == "systemd":
        exec_start = " ".join(_systemd_quote(a) for a in [*command, "tick", "--home", home, *flag])
        env = "PATH=" + path_env
        env_line = f"Environment={_systemd_quote(env)}" if any(c in env for c in ' \t"\'\\%$') else f"Environment={env}"
        if dev:
            env_line += f"\nEnvironment={DEV_ENV}=1"
        svc = (
            "[Unit]\nDescription=Midstory tick (decides which scheduled jobs are due)\n\n"
            f"[Service]\nType=oneshot\nExecStart={exec_start}\n{env_line}\n"
        )
        tmr = (
            "[Unit]\nDescription=Midstory tick, every minute\n\n"
            f"[Timer]\nOnCalendar=*-*-* *:*:00\nUnit={service}\n\n[Install]\nWantedBy=timers.target\n"
        )
        out = {service: svc, timer: tmr}
        if lookout:
            llog = _systemd_quote(str(Path(home) / "logs" / "lookout.log"))
            lexec = " ".join(_systemd_quote(a) for a in [*command, "lookout", "--home", home, *flag])
            out[lookout_service(home)] = (
                "[Unit]\nDescription=Midstory Lookout (the phone and desktop app)\n\n"
                f"[Service]\nExecStart={lexec}\n{env_line}\nRestart=always\nRestartSec=5\n"
                f"StandardOutput=append:{llog}\nStandardError=append:{llog}\n\n[Install]\nWantedBy=default.target\n"
            )
        return out
    if backend == "cron":
        return {"crontab": _cron_line(home, command, marker, dev) + "\n"}
    raise SchedulerError(f'Unknown scheduler backend "{backend}"; use one of: auto, launchd, systemd, cron.')


def _run(run, args, **kw):
    return run(args, capture_output=True, text=True, check=False, **kw)


def resolve_backend(backend: str, run=subprocess.run) -> str:
    if backend != "auto":
        if backend not in BACKENDS:
            raise SchedulerError(f'Unknown scheduler backend "{backend}"; use one of: auto, launchd, systemd, cron.')
        return backend
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform.startswith("linux"):
        try:
            if _run(run, ["systemctl", "--user", "show-environment"]).returncode == 0:
                return "systemd"
        except OSError:
            pass
    return "cron"


def _write_unit(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _must(result, what: str) -> None:
    if result.returncode != 0:
        detail = " ".join((getattr(result, "stderr", "") or "").split())
        raise SchedulerError(f"{what} failed{': ' + detail if detail else ''}.")


def _crontab_lines(run) -> list[str]:
    res = _run(run, ["crontab", "-l"])
    return (res.stdout or "").splitlines() if res.returncode == 0 else []


def _crontab_write(run, lines: list[str]) -> None:
    text = "".join(line + "\n" for line in lines)
    _must(_run(run, ["crontab", "-"], input=text), "Writing the crontab")


def _gui() -> str:
    return f"gui/{os.getuid()}"


_LAUNCHD_POLLS = 50  # x 0.2 s: about 10 s for launchd to finish removing a service after `bootout`
_LAUNCHD_BOOTSTRAP_TRIES = 4  # the first try and three retries, a second apart


def _launchd_reload(run, sleep, lbl: str, path: str) -> None:
    """`bootout` returns before launchd has finished removing the service, and a `bootstrap` straight after often fails with
    "5: Input/output error". So wait until `print` says the label is gone (a label that was never loaded is gone at once), then
    bootstrap, retrying a few times."""
    target = f"{_gui()}/{lbl}"
    _run(run, ["/bin/launchctl", "bootout", target])  # an old copy may not be loaded; fine
    for _ in range(_LAUNCHD_POLLS):
        if _run(run, ["/bin/launchctl", "print", target]).returncode != 0:
            break
        sleep(0.2)
    for attempt in range(_LAUNCHD_BOOTSTRAP_TRIES):
        res = _run(run, ["/bin/launchctl", "bootstrap", _gui(), path])
        if res.returncode == 0 or attempt == _LAUNCHD_BOOTSTRAP_TRIES - 1:
            _must(res, "launchctl bootstrap")
            return
        sleep(1)


def _launchd_reload_script(lbl: str, path: str) -> str:
    """The same wait-then-bootstrap as `_launchd_reload`, as shell for the detached child (`_later`)."""
    q = shlex.quote
    target = q(f"{_gui()}/{lbl}")
    return (
        f"/bin/launchctl bootout {target}; i=0; "
        f"while [ $i -lt {_LAUNCHD_POLLS} ] && /bin/launchctl print {target} >/dev/null 2>&1; do /bin/sleep 0.2; i=$((i+1)); done; "
        f"n=1; until /bin/launchctl bootstrap {q(_gui())} {q(path)}; do "
        f"[ $n -ge {_LAUNCHD_BOOTSTRAP_TRIES} ] && break; n=$((n+1)); /bin/sleep 1; done"
    )


def _later(spawn, backend: str, commands: list) -> None:
    """Run commands a couple of seconds from now in a child that outlives this process, so a request served by the very
    service being stopped or restarted can be answered first. Under systemd the child is started by `systemd-run` (a plain child
    would be killed with the service's control group)."""
    script = "/bin/sleep 2; " + "; ".join(c if isinstance(c, str) else " ".join(shlex.quote(a) for a in c) for c in commands)
    argv = ["/bin/sh", "-c", script]
    if backend == "systemd" and shutil.which("systemd-run"):
        argv = ["systemd-run", "--user", "--collect", "--quiet", *argv]
    spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def prove_command(command: list[str], run=subprocess.run, timeout: float = 30) -> None:
    """Run the exact command the units will run, with `--version`, before anything is written. Services run Python in isolated
    mode (`-I`), which can't see a `pip install --user` install; better to say so now than to install a timer that never works."""
    try:
        res = run([*command, "--version"], capture_output=True, text=True, check=False, timeout=timeout)
        ok = res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        raise SchedulerError(
            "Nothing was installed: the timers and the Lookout service run Python in isolated mode, which can't see a "
            "`pip install --user` install, and Midstory did not start that way; install it with `uv tool install midstory` "
            "or into a virtual environment, then run this again."
        )


def install(
    backend: str, *, home: Union[str, Path], command: list[str], path_env: str, unit_dir: Union[str, Path], run=subprocess.run,
    lookout: bool = False, defer_lookout: bool = False, spawn=subprocess.Popen, dev: bool = False, sleep=_time.sleep,
) -> list[str]:
    """Write the unit and load it. Safe to run twice. Returns the files written (none for cron). The Lookout service is
    (re)started last; with `defer_lookout` (called from the Lookout itself) that happens in a detached child after a short wait."""
    backend = resolve_backend(backend, run)
    home_s = str(resolve_home(home))
    (Path(home_s) / "logs").mkdir(parents=True, exist_ok=True)
    files = render(backend, home=home_s, command=command, path_env=path_env, lookout=lookout, dev=dev)
    _, _, timer, tag = _names(home_s)
    if backend == "cron":
        lines = [ln for ln in _crontab_lines(run) if not ln.rstrip().endswith("# " + tag)]
        lines.append(files["crontab"].rstrip("\n"))
        _crontab_write(run, lines)
        return []
    written = []
    for name, content in files.items():
        _write_unit(Path(unit_dir) / name, content)
        written.append(str(Path(unit_dir) / name))
    if backend == "launchd":
        later: list = []
        for name, path in sorted(zip(files, written), key=lambda p: p[0].startswith(lookout_label(home_s))):  # the Lookout last
            lbl = name[: -len(".plist")]
            if defer_lookout and lbl == lookout_label(home_s):
                later = [_launchd_reload_script(lbl, path)]
                continue
            _launchd_reload(run, sleep, lbl, path)
        if later:
            _later(spawn, backend, later)
    else:
        _must(_run(run, ["systemctl", "--user", "daemon-reload"]), "systemctl daemon-reload")
        _must(_run(run, ["systemctl", "--user", "enable", "--now", timer]), "systemctl enable")
        if lookout:
            # `restart` so a Lookout that is already running picks up a changed unit
            _must(_run(run, ["systemctl", "--user", "enable", lookout_service(home_s)]), "systemctl enable")
            if defer_lookout:
                _later(spawn, backend, [["systemctl", "--user", "restart", lookout_service(home_s)]])
            else:
                _must(_run(run, ["systemctl", "--user", "restart", lookout_service(home_s)]), "systemctl restart")
    return written


def restart(
    backend: str, *, home: Union[str, Path], unit_dir: Union[str, Path] = "", run=subprocess.run, lookout: bool = True,
    timer: bool = True, **_unused
) -> list[str]:
    """Restart the Lookout service and the timer cleanly (launchd `kickstart -k`, systemd `restart`), for after an update.
    `timer=False` restarts only the Lookout (a timer restart kills a job that is running).
    Returns the units restarted (none for cron, which has no service to restart: the next tick is already a fresh process)."""
    backend = resolve_backend(backend, run)
    home_s = str(resolve_home(home))
    if backend == "cron":
        return []
    if backend == "launchd":
        names = ([label(home_s)] if timer else []) + ([lookout_label(home_s)] if lookout else [])
        cmds = [["/bin/launchctl", "kickstart", "-k", f"{_gui()}/{n}"] for n in names]
    else:
        names = ([_names(home_s)[2]] if timer else []) + ([lookout_service(home_s)] if lookout else [])
        cmds = [["systemctl", "--user", "restart", n] for n in names]
    fix = f"run `midstory schedule install --home {shlex.quote(home_s)}` first"
    for n, cmd in zip(names, cmds):
        res = _run(run, cmd)
        if res.returncode != 0:
            detail = " ".join((getattr(res, "stderr", "") or "").split())
            raise SchedulerError(f"Restarting {n} failed{': ' + detail if detail else ''}. If it was never installed, {fix}.")
    return names


def describe_install(
    backend: str, *, home: Union[str, Path], command: list[str], path_env: str, unit_dir: Union[str, Path], run=subprocess.run,
    lookout: bool = False, dev: bool = False,
) -> tuple[str, list[tuple[str, str]], list[list[str]]]:
    """What `install` would do, with nothing done: (backend, [(where, content)], the commands in the order they would run).
    Keep it in step with `install` (a test runs both and compares the commands)."""
    backend = resolve_backend(backend, run)
    home_s = str(resolve_home(home))
    files = render(backend, home=home_s, command=command, path_env=path_env, lookout=lookout, dev=dev)
    _, _, timer, _tag = _names(home_s)
    if backend == "cron":
        return backend, [("your crontab (one line added; any older line of this home's is replaced)", files["crontab"])], \
            [["crontab", "-l"], ["crontab", "-"]]
    where = [(str(Path(unit_dir) / name), content) for name, content in files.items()]
    commands: list[list[str]] = []
    if backend == "launchd":
        for name, path in sorted(zip(files, [w for w, _ in where]), key=lambda p: p[0].startswith(lookout_label(home_s))):
            lbl = name[: -len(".plist")]
            commands.append(["/bin/launchctl", "bootout", f"{_gui()}/{lbl}"])
            # waits here until launchd has let go of the old copy (checked every 0.2 s, up to about 10 s), then loads
            commands.append(["/bin/launchctl", "print", f"{_gui()}/{lbl}"])
            commands.append(["/bin/launchctl", "bootstrap", _gui(), path])
    else:
        commands = [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", timer]]
        if lookout:
            commands += [["systemctl", "--user", "enable", lookout_service(home_s)], ["systemctl", "--user", "restart", lookout_service(home_s)]]
    return backend, where, commands


def uninstall(
    backend: str, *, home: Union[str, Path], command: list[str], path_env: str, unit_dir: Union[str, Path], run=subprocess.run,
    lookout: bool = False, defer_lookout: bool = False, spawn=subprocess.Popen, dev: bool = False,
) -> list[str]:
    """Unload and remove the unit. Returns the files removed. The files are removed first and the Lookout service is stopped
    last; with `defer_lookout` (called from the Lookout itself) that stop happens in a detached child after a short wait, so
    the request that asked for it is answered."""
    backend = resolve_backend(backend, run)
    home_s = str(resolve_home(home))
    files = render(backend, home=home_s, command=command, path_env=path_env, lookout=lookout, dev=dev)
    _, _, timer, tag = _names(home_s)
    if backend == "cron":
        lines = _crontab_lines(run)
        keep = [ln for ln in lines if not ln.rstrip().endswith("# " + tag)]
        if keep != lines:
            _crontab_write(run, keep)
        return []
    lookout_name = lookout_label(home_s) + ".plist" if backend == "launchd" else lookout_service(home_s)
    if backend == "launchd":
        for name in files:
            if name != lookout_name:
                _run(run, ["/bin/launchctl", "bootout", f"{_gui()}/{name[: -len('.plist')]}"])
    else:
        _run(run, ["systemctl", "--user", "disable", "--now", timer])
        if lookout:
            _run(run, ["systemctl", "--user", "disable", lookout_service(home_s)])  # stopped below, after the files are gone
    removed = []
    for name in files:
        p = Path(unit_dir) / name
        if p.exists():
            p.unlink()
            removed.append(str(p))
    if backend == "systemd":
        _run(run, ["systemctl", "--user", "daemon-reload"])
    if lookout:
        stop = (
            ["/bin/launchctl", "bootout", f"{_gui()}/{lookout_label(home_s)}"]
            if backend == "launchd"
            else ["systemctl", "--user", "stop", lookout_service(home_s)]
        )
        if defer_lookout:
            _later(spawn, backend, [stop])
        else:
            _run(run, stop)
    return removed


_OLDER_NOTICE = (
    "The timer and the Lookout service were set up by an older Midstory, without isolated mode (`python -I`), which keeps a "
    "stray file in your folders from shadowing Python's own modules, or without the `--service` mark that says which "
    "processes should restart after an update; {fix}."
)


def _older_renders(backend: str, home: str, command: list[str], path_env: str, lookout: bool, dev: bool = False) -> list[dict[str, str]]:
    """What earlier versions wrote for the same install: without `--service`, and also without `-I` and `-B`."""
    older = [a for a in command if a not in ("-I", "-B")]
    variants = [command] + ([older] if older != command else [])
    return [render(backend, home=home, command=c, path_env=path_env, lookout=lookout, marker=False, dev=dev) for c in variants]


def check(
    backend: str, *, home: Union[str, Path], command: list[str], path_env: str, unit_dir: Union[str, Path], run=subprocess.run,
    lookout: bool = False, verify_interpreter: bool = False, paths: bool = True, dev: bool = False,
) -> list[str]:
    """Plain sentences, one per problem, each saying what to run. An empty list means all is well. With `verify_interpreter`,
    also say so when the Python the units run no longer exists. With `paths` off (the app's window and the Lookout), a sentence
    names no file or folder, only what is wrong."""
    backend = resolve_backend(backend, run)
    home_s = str(resolve_home(home))
    files = render(backend, home=home_s, command=command, path_env=path_env, lookout=lookout, dev=dev)
    _, _, timer, tag = _names(home_s)
    if held_by_app(home_s):
        fix = (
            "open the Setup tab in the Midstory app and press Install to fix it (the app owns these, so `midstory schedule "
            "install` from a terminal would refuse)"
        )
    elif owner_of(sys.executable) == "app" and not held_by_cli(home_s):
        fix = "open the Setup tab and press Install to fix it"
    else:
        fix = f"run `midstory schedule install --home {shlex.quote(home_s)}` to fix it"
    problems = []
    if note := older_than_stamp_note(home_s):
        problems.append(note)
    gone = command[0] if verify_interpreter and command and os.path.isabs(command[0]) and not os.path.exists(command[0]) else None
    if gone:
        problems.append(
            f"The timers and the Lookout service run {gone if paths else 'a Python'}, which is no longer there (an app moved to "
            f"the Trash, or a Python that was removed), so nothing runs; {fix.replace('to fix it', 'from a Midstory that works to point them at it')}, "
            f"or `midstory schedule uninstall --home {shlex.quote(home_s)}` to remove them."
        )
    if backend == "cron":
        want = files["crontab"].rstrip("\n")
        mine = [ln for ln in _crontab_lines(run) if ln.rstrip().endswith("# " + tag)]
        if not mine:
            problems.append(f"The crontab has no line for this home; {fix}.")
        elif mine != [want]:
            older = _older_renders(backend, home_s, command, path_env, lookout, dev)
            if any(mine == [b["crontab"].rstrip("\n")] for b in older):
                problems.append(_OLDER_NOTICE.format(fix=fix))
            else:
                problems.append(f"The crontab line for this home is different from what Midstory writes now; {fix}.")
        return problems
    lookout_names = {lookout_label(home_s) + ".plist", lookout_service(home_s)}
    changed = []
    for name, content in files.items():
        p = Path(unit_dir) / name
        if paths:
            who = "The Lookout service file" if name in lookout_names else "The unit file"
        else:
            who = "The Lookout service for this home" if name in lookout_names else "The background timer for this home"
        if not p.exists():
            problems.append(f"{who} {p} is missing; {fix}." if paths else f"{who} is missing; {fix}.")
        elif p.read_text(encoding="utf-8") != content:
            changed.append((name, p, who))
    if changed:
        older = _older_renders(backend, home_s, command, path_env, lookout, dev)
        if any(all((Path(unit_dir) / n).read_text(encoding="utf-8") == before.get(n) for n, _, _ in changed) for before in older):
            problems.append(_OLDER_NOTICE.format(fix=fix))
            changed = []
    for _name, p, who in changed:
        problems.append(
            f"{who} {p} is different from what Midstory writes now; {fix}." if paths else f"{who} is out of date; {fix}."
        )
    if backend == "launchd":
        loaded = _run(run, ["/bin/launchctl", "print", f"{_gui()}/{label(home_s)}"]).returncode == 0
    else:
        loaded = _run(run, ["systemctl", "--user", "is-enabled", timer]).returncode == 0
    if not loaded:
        problems.append(f"The ticker for this home is not loaded; {fix}.")
    if lookout:
        if backend == "launchd":
            res = _run(run, ["/bin/launchctl", "print", f"{_gui()}/{lookout_label(home_s)}"])
            known = res.returncode == 0
            running = known and "state = running" in (res.stdout or "")
        else:
            known = _run(run, ["systemctl", "--user", "is-enabled", lookout_service(home_s)]).returncode == 0
            running = known and _run(run, ["systemctl", "--user", "is-active", lookout_service(home_s)]).returncode == 0
        if not known:
            problems.append(f"The Lookout service for this home is not loaded; {fix}.")
        elif not running:
            problems.append(
                f"The Lookout service for this home is installed but not running; {fix}, "
                "or read logs/lookout.log in the home to see why it stopped."
            )
    return problems


# ---------------------------------------------------------------- who installed the services, and which version runs

SERVICE_SCHEMA = "midstory.service/1"
TAKE_OVER = "--take-over"


def service_path(home: Union[str, Path]) -> Path:
    return Path(home) / "state" / "service.json"


def stamp_path(home: Union[str, Path]) -> Path:
    return Path(home) / "state" / "runtime-version"


def owner_of(interpreter: str) -> str:
    """`app` when the interpreter sits inside a `.app` bundle (the Mac app's own Python), else `cli`."""
    return "app" if any(part.lower().endswith(".app") for part in Path(interpreter).parts) else "cli"


def read_service(home: Union[str, Path]) -> Optional[dict]:
    """The record `schedule install` wrote, or None when there is none or it can't be read."""
    try:
        data = json.loads(service_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != SERVICE_SCHEMA:
        return None
    cmd = data.get("command")
    if not (isinstance(cmd, list) and cmd and all(isinstance(a, str) for a in cmd)) or not isinstance(data.get("path"), str):
        return None
    return data


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".svc-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _app_contents(interpreter: str) -> Optional[Path]:
    """`<name>.app/Contents` for an interpreter inside an app bundle (the path as written, symlinks not followed), else None."""
    parts = Path(interpreter).parts
    for i, part in enumerate(parts):
        if part.lower().endswith(".app") and i + 1 < len(parts) and parts[i + 1] == "Contents":
            return Path(*parts[: i + 2])
    return None


def build_identity(interpreter: str) -> tuple[str, str]:
    """(package hash, build number) of the app this interpreter is inside: `package_sha256` from `Contents/Resources/midstory-build.json`
    and the app's `CFBundleVersion` (from that file's `build` when it has one, else `Contents/Info.plist`). ("", "") outside an app or
    when the files can't be read: a command-line install is identified by its version alone."""
    contents = _app_contents(interpreter)
    if contents is None:
        return "", ""
    sha = build = ""
    try:
        data = json.loads((contents / "Resources" / "midstory-build.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            sha = data["package_sha256"] if isinstance(data.get("package_sha256"), str) else ""
            build = str(data["build"]) if isinstance(data.get("build"), (str, int)) else ""
    except (OSError, ValueError):
        pass
    if not build:
        try:
            import plistlib

            with open(contents / "Info.plist", "rb") as fh:
                value = plistlib.load(fh).get("CFBundleVersion")
            build = value if isinstance(value, str) else ""
        except Exception:  # noqa: BLE001 - an unreadable plist just means an unknown build number
            pass
    one_line = lambda t: "".join(t.split())  # noqa: E731 - the stamp is one value per line
    return one_line(sha), one_line(build)


def runtime_stamp(interpreter: Optional[str] = None, identity: Optional[tuple[str, str]] = None) -> str:
    """What a running process compares with the file on disk, one value per line: the package version, the interpreter path, the
    build's package hash and the app's build number (the last two empty outside an app). Older two-line stamps still parse."""
    from midstory import __version__

    interp = interpreter or sys.executable
    sha, build = identity if identity is not None else build_identity(interp)
    return f"{__version__}\n{interp}\n{sha}\n{build}\n"


def write_runtime_stamp(home: Union[str, Path], interpreter: Optional[str] = None) -> None:
    _write_private(stamp_path(home), runtime_stamp(interpreter))


def read_stamp(home: Union[str, Path]) -> str:
    """The text of `state/runtime-version`, or "" when it is missing, empty or unreadable. A process reads it once, when it starts."""
    try:
        return stamp_path(home).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def runtime_is_stale(home: Union[str, Path], started: str) -> bool:
    """True when the stamp on disk is readable, non-empty and different from `started`, what this process read when it began
    (a stamp that was missing then and has appeared since counts). Then it should finish what it is doing and exit, so the next
    process is a fresh one. A command-line upgrade that left the stamp alone changes nothing (on a Mac, the tick of the app's
    own services rewrites it: `refresh_stamp`)."""
    now = read_stamp(home)
    return bool(now.strip()) and now != started


def stamp_fields(text: str) -> tuple[str, str, str, str]:
    """(version, interpreter, package hash, build number) of a stamp; missing lines are ""."""
    lines = (text.split("\n") + ["", "", "", ""])[:4]
    return lines[0].strip(), lines[1].strip(), lines[2].strip(), lines[3].strip()


def _build_key(build: str) -> Optional[tuple[int, ...]]:
    try:
        key = tuple(int(p) for p in build.split("."))
    except ValueError:
        return None
    return key or None


def stamp_decision(current: str, recorded: str) -> str:
    """What a copy of the app should do about the stamp on disk (pure): "nothing" when the stamps are the same, "older" when
    both build numbers are known and this copy's is lower (never move the services to older code), else "rewrite" (a newer or
    rebuilt copy, or a build number that is unknown on either side: the behaviour from before build numbers were recorded)."""
    if current == recorded:
        return "nothing"
    mine, theirs = _build_key(stamp_fields(current)[3]), _build_key(stamp_fields(recorded)[3])
    if mine is not None and theirs is not None and mine < theirs:
        return "older"
    return "rewrite"


def older_than_stamp_note(home: Union[str, Path]) -> Optional[str]:
    """A sentence when this copy's build is older than the one the stamp records (so the services run newer code and are left
    there), else None. What `schedule check` and `doctor` say."""
    recorded = read_stamp(home)
    if not recorded.strip() or stamp_decision(runtime_stamp(), recorded) != "older":
        return None
    return (
        f"This copy of Midstory (build {stamp_fields(runtime_stamp())[3]}) is older than the one the background services run "
        f"(build {stamp_fields(recorded)[3]}), so it leaves them alone. Open the newer Midstory app, and move this older copy to the Trash."
    )


def refresh_stamp(home: Union[str, Path], log=None) -> str:
    """Called by the service tick, a fresh process on whatever code is on disk. When this code's stamp differs from the one
    recorded, the interpreter is the recorded one (the same app, updated in place) and the build is not older, rewrite the stamp:
    the Lookout and `voice process` then see it change, finish what they are doing and exit, and launchd starts them on the new
    code with no one opening the app. Only the app's own services are touched. Returns "rewritten", "older" or "nothing"."""
    recorded = read_stamp(home)
    if not recorded.strip() or owner_of(sys.executable) != "app" or stamp_fields(recorded)[1] != sys.executable:
        return "nothing"
    current = runtime_stamp()
    decision = stamp_decision(current, recorded)
    if decision == "rewrite":
        try:
            _write_private(stamp_path(home), current)
        except OSError as exc:
            if log:
                log(f"could not update the version stamp: {exc}")
            return "nothing"
        if log:
            log("the app was updated in place: the version stamp now names the new build, so the services restart on it")
        return "rewritten"
    if decision == "older" and log:
        marker = Path(home) / "state" / "runtime-skipped"
        try:
            if marker.read_text(encoding="utf-8") != current:
                raise OSError
        except (OSError, ValueError):
            log(f"this copy (build {stamp_fields(current)[3]}) is older than the recorded build {stamp_fields(recorded)[3]}; "
                "the services were left on the newer code")
            try:
                _write_private(marker, current)
            except OSError:
                pass
    return decision if decision == "older" else "nothing"


def write_service(home: Union[str, Path], command: list[str], path_env: str, now: Optional[datetime] = None, dev: bool = False) -> dict:
    """Record what was installed, and stamp the version. Called by `schedule install` once the units are loaded."""
    record = {
        "schema": SERVICE_SCHEMA,
        "owner": owner_of(command[0]),
        "interpreter": command[0],
        "command": list(command),
        "path": path_env,
        "claude": shutil.which("claude", path=path_env),
        "dev": bool(dev),
        "installed": (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds"),
    }
    _write_private(service_path(home), json.dumps(record, indent=2) + "\n")
    write_runtime_stamp(home, command[0])
    return record


def forget_service(home: Union[str, Path]) -> None:
    for p in (service_path(home), stamp_path(home), Path(home) / "state" / "runtime-skipped"):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def held_by_app(home: Union[str, Path]) -> bool:
    """True when the Mac app installed this home's services (its Python still exists) and the caller is not the app, so
    `schedule install` from here would refuse. What to tell the person then is: use the app's Setup tab."""
    record = read_service(home)
    if record is None or owner_of(sys.executable) == "app" or not os.path.exists(record["command"][0]):
        return False
    theirs = record.get("owner") if record.get("owner") in ("app", "cli") else owner_of(record["command"][0])
    return theirs == "app"


def held_by_cli(home: Union[str, Path]) -> bool:
    """True when the command line installed this home's services and its Python still exists: the app's Install would refuse."""
    record = read_service(home)
    if record is None or not os.path.exists(record["command"][0]):
        return False
    theirs = record.get("owner") if record.get("owner") in ("app", "cli") else owner_of(record["command"][0])
    return theirs == "cli"


def refuse_other_owner(home: Union[str, Path], command: list[str], take_over: bool = False) -> None:
    """`schedule install` by a different owner than the recorded one refuses, naming who owns it now. An owner whose interpreter
    is gone (the app was put in the Trash) no longer holds it."""
    record = read_service(home)
    if record is None or take_over:
        return
    mine = owner_of(command[0])
    theirs = record.get("owner") if record.get("owner") in ("app", "cli") else owner_of(record["command"][0])
    if mine == theirs or not os.path.exists(record["command"][0]):
        return
    who = "the Midstory app" if theirs == "app" else "the command line (`midstory schedule install`)"
    raise SchedulerError(
        f"The timers and the Lookout service for this home belong to {who}, installed with {record['command'][0]}. "
        f"Installing from here would replace them; to do that anyway, add {TAKE_OVER}."
    )
