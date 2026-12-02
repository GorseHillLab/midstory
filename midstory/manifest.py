"""Module manifests: load and check a module folder, answer questions about it (CONTRACTS.md sections 3 and 4).

This module only loads, checks and answers questions. It runs nothing. A module is `module.toml` plus the prompt files it names.
It covers: the manifest checks, typed settings, data kinds and trust (which come from a job's inputs, never from the module),
the plain-words list of what an install or update widens, and which jobs had their prompt changed.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import midstory
from midstory.config import DEFAULT_MODELS, VOICE_FOLDERS, VOICE_KIND, Config
from midstory.errors import ConfigError
from midstory.names import fold
from midstory.policy import OPS, WritePolicy

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

SCHEMA = "midstory.module/1"
TIER_ORDER = ("small", "medium", "large")
SETTING_TYPES = ("string", "int", "float", "bool", "list")
UNTRUSTED_INPUTS = ("calendar", "transcripts")

RESERVED_IDS = ("you", "kernel", "person")  # never a module's id: person changes are recorded as "you"
_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_JOB_ID = re.compile(r"^[a-z0-9-]{1,40}$")
_SETTING_NAME = re.compile(r"^[a-z0-9_]+$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_CLAUSE = re.compile(r"^(>=|<=|==|>|<)\s*(\d+\.\d+(?:\.\d+)?)$")
_SCHEDULE = re.compile(r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|hourly|weekly (?:mon|tue|wed|thu|fri|sat|sun) (?:[01]\d|2[0-3]):[0-5]\d)$")


@dataclass(frozen=True)
class Setting:
    name: str
    type: str
    default: Any
    help: str


@dataclass(frozen=True)
class Job:
    module: str
    id: str
    full_id: str
    schedule: str
    prompt: str
    prompt_sha256: str
    inputs: tuple[str, ...]
    model: str
    max_minutes: int
    max_usd: float


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    version: str
    kernel: str
    summary: str
    writes: WritePolicy
    jobs: tuple[Job, ...]
    settings: dict[str, Setting]
    folder: Path


# ---------------------------------------------------------------- loading


def _table(v: Any, who: str, where: str) -> dict[str, Any]:
    if not isinstance(v, dict):
        raise ConfigError(f"{who}: {where} must be a table; fix it in module.toml.")
    return v


def _keys(t: dict[str, Any], required: set[str], who: str, where: str, optional: Iterable[str] = ()) -> None:
    for k in t:
        if k not in required and k not in set(optional):
            raise ConfigError(f'{who}: {where} has an unknown key "{k}"; check the spelling or remove it.')
    for k in sorted(required):
        if k not in t:
            raise ConfigError(f'{who}: {where} is missing "{k}"; add it to module.toml.')


def _str(t: dict[str, Any], key: str, who: str, where: str) -> str:
    v = t[key]
    if not isinstance(v, str) or not v.strip():
        raise ConfigError(f"{who}: {key} in {where} must be non-empty text; fix it in module.toml.")
    return v


def _version_tuple(text: str) -> tuple[int, int, int]:
    parts = [int(p) for p in text.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return parts[0], parts[1], parts[2]


def _kernel_matches(spec: str, kernel_version: str, who: str) -> bool:
    clauses = [c.strip() for c in spec.split(",")]
    if not spec.strip() or not all(_CLAUSE.match(c) for c in clauses):
        raise ConfigError(f'{who}: kernel must look like ">=0.1,<0.2" (clauses of >=, >, <=, <, == and a version); fix it.')
    m = re.match(r"\d+\.\d+(?:\.\d+)?", kernel_version)
    if not m:
        raise ConfigError(f"{who}: this Midstory's own version {kernel_version!r} could not be read.")
    have = _version_tuple(m.group(0))
    for c in clauses:
        op, ver = _CLAUSE.match(c).groups()  # type: ignore[union-attr]
        want = _version_tuple(ver)
        ok = {">=": have >= want, ">": have > want, "<=": have <= want, "<": have < want, "==": have == want}[op]
        if not ok:
            return False
    return True


def folder_problem(folder: Any) -> str | None:
    """Why a notes folder name is not acceptable (relative, `/`-separated, not the root, no dot segments), or None."""
    if not isinstance(folder, str) or folder in ("", ".", "/"):
        return "must name a folder inside the notes folder, not the notes folder itself"
    if "\\" in folder or folder.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in folder):
        return "must be a relative folder name separated by /"
    for seg in folder.split("/"):
        if seg in ("", ".", ".."):
            return "must not have empty, . or .. parts"
        if seg.startswith("."):
            return "must not have a part starting with a dot"
    return None


def _folder_key(folder: str) -> tuple[str, ...]:
    return tuple(fold(s) for s in folder.split("/"))


def _read_prompt(folder: Path, rel: Any, who: str, where: str) -> bytes:
    fix = "use a relative path to a .md file inside the module folder"
    if not isinstance(rel, str) or not rel.endswith(".md") or rel.startswith("/") or "\\" in rel:
        raise ConfigError(f"{who}: prompt in {where} {fix}.")
    segs = rel.split("/")
    if any(s in ("", ".", "..") for s in segs):
        raise ConfigError(f"{who}: prompt in {where} {fix} (no .. or empty parts).")
    cur = folder
    for i, seg in enumerate(segs):
        cur = cur / seg
        try:
            st = os.lstat(cur)
        except OSError:
            raise ConfigError(f"{who}: the prompt file named in {where} does not exist; add it or fix the name.") from None
        if stat.S_ISLNK(st.st_mode):
            raise ConfigError(f"{who}: the prompt named in {where} goes through a symbolic link; use a real file.")
        last = i == len(segs) - 1
        if last and not stat.S_ISREG(st.st_mode):
            raise ConfigError(f"{who}: the prompt named in {where} is not a regular file; use a real .md file.")
        if not last and not stat.S_ISDIR(st.st_mode):
            raise ConfigError(f"{who}: the prompt named in {where} is not inside a folder; fix the path.")
    try:
        return cur.read_bytes()
    except OSError:
        raise ConfigError(f"{who}: the prompt file named in {where} could not be read; check that it is readable.") from None


def _check_input(inp: Any, who: str, where: str) -> str:
    if inp in ("calendar", "transcripts", "own_answers", "requests"):
        return inp
    if isinstance(inp, str) and inp.startswith("notes:"):
        problem = folder_problem(inp[len("notes:"):])
        if problem is None:
            return inp
        raise ConfigError(f'{who}: the input "{inp}" in {where} {problem}.')
    raise ConfigError(
        f'{who}: inputs in {where} may only be calendar, transcripts, own_answers, requests or notes:<folder>; "{inp}" is not one.'
    )


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _check_value(setting_type: str, value: Any) -> Any:
    """The value in its final type, or raises ValueError. An int is accepted for a float."""
    if setting_type == "string" and isinstance(value, str):
        return value
    if setting_type == "int" and _is_int(value):
        return value
    if setting_type == "float" and (_is_int(value) or isinstance(value, float)):
        return float(value)
    if setting_type == "bool" and isinstance(value, bool):
        return value
    if setting_type == "list" and isinstance(value, list):
        return list(value)
    raise ValueError(setting_type)


def load_module(folder: Path, kernel_version: str = midstory.__version__) -> Module:
    """Read and check the module in `folder`. Refuses anything wrong with one plain sentence."""
    folder = Path(folder)
    who = f'Module "{folder.name}"'
    try:
        raw = (folder / "module.toml").read_bytes()
    except OSError:
        raise ConfigError(f"{who}: module.toml is missing or unreadable; every module folder needs one.") from None
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        raise ConfigError(f"{who}: module.toml is not valid TOML; fix the line that is wrong.") from None

    if data.get("schema") != SCHEMA:
        raise ConfigError(f'{who}: module.toml must start with schema = "{SCHEMA}".')
    for k in data:
        if k not in ("schema", "module", "writes", "jobs", "settings"):
            raise ConfigError(f'{who}: module.toml has an unknown section "{k}"; check the spelling or remove it.')
    head = _table(data.get("module"), who, "[module]")
    _keys(head, {"id", "name", "version", "kernel", "summary"}, who, "[module]")
    mid = head["id"]
    if not isinstance(mid, str) or not _ID.match(mid):
        raise ConfigError(f'{who}: id in [module] must be 1-40 characters of a-z, 0-9 and -, starting with a letter.')
    if mid in RESERVED_IDS:
        raise ConfigError(
            f'{who}: "{mid}" is a name Midstory keeps for itself (it is used for changes you make by hand, and for the kernel); '
            "give the module another id."
        )
    who = f'Module "{mid}"'
    name = _str(head, "name", who, "[module]")
    summary = _str(head, "summary", who, "[module]")
    version = head["version"]
    if not isinstance(version, str) or not _VERSION.match(version):
        raise ConfigError(f'{who}: version in [module] must look like "0.1.0".')
    kernel = head["kernel"]
    if not isinstance(kernel, str):
        raise ConfigError(f'{who}: kernel in [module] must be text like ">=0.1,<0.2".')
    if not _kernel_matches(kernel, kernel_version, who):
        raise ConfigError(f'{who}: it needs Midstory {kernel}, but this is {kernel_version}; update one of them.')

    writes = _table(data.get("writes", {}), who, "[writes]")
    policy = WritePolicy.from_writes(mid, writes)

    jobs: list[Job] = []
    seen: set[str] = set()
    raw_jobs = data.get("jobs", [])
    if not isinstance(raw_jobs, list):
        raise ConfigError(f"{who}: jobs must be written as [[jobs]] tables.")
    for i, rj in enumerate(raw_jobs, 1):
        where = f"job {i}"
        rj = _table(rj, who, where)
        _keys(rj, {"id", "schedule", "prompt", "inputs", "model", "max_minutes", "max_usd"}, who, where)
        jid = rj["id"]
        if not isinstance(jid, str) or not _JOB_ID.match(jid):
            raise ConfigError(f"{who}: id of {where} must be 1-40 characters of a-z, 0-9 and -.")
        where = f'job "{jid}"'
        if jid in seen:
            raise ConfigError(f'{who}: two jobs are called "{jid}"; give each job its own id.')
        seen.add(jid)
        schedule = rj["schedule"]
        if not isinstance(schedule, str) or not _SCHEDULE.match(schedule):
            raise ConfigError(f'{who}: schedule of {where} must be "07:15", "hourly" or "weekly mon 08:00".')
        inputs = rj["inputs"]
        if not isinstance(inputs, list) or not inputs:
            raise ConfigError(f"{who}: inputs of {where} must be a list with at least one input.")
        checked = tuple(_check_input(x, who, where) for x in inputs)
        model = rj["model"]
        if model not in TIER_ORDER:
            raise ConfigError(f'{who}: model of {where} must be "small", "medium" or "large".')
        mm = rj["max_minutes"]
        if not _is_int(mm) or not 1 <= mm <= 240:
            raise ConfigError(f"{who}: max_minutes of {where} must be a whole number from 1 to 240.")
        mu = rj["max_usd"]
        if isinstance(mu, bool) or not isinstance(mu, (int, float)) or math.isnan(mu) or not 0 < mu <= 25:
            raise ConfigError(f"{who}: max_usd of {where} must be a number above 0 and at most 25.")
        prompt = rj["prompt"]
        digest = hashlib.sha256(_read_prompt(folder, prompt, who, where)).hexdigest()
        jobs.append(Job(mid, jid, f"{mid}.{jid}", schedule, prompt, digest, checked, model, mm, float(mu)))

    settings: dict[str, Setting] = {}
    for sname, rs in _table(data.get("settings", {}), who, "[settings]").items():
        where = f'setting "{sname}"'
        if not _SETTING_NAME.match(sname):
            raise ConfigError(f"{who}: the name of {where} must use a-z, 0-9 and _.")
        rs = _table(rs, who, where)
        _keys(rs, {"type", "default", "help"}, who, where)
        stype = rs["type"]
        if stype not in SETTING_TYPES:
            raise ConfigError(f"{who}: type of {where} must be string, int, float, bool or list.")
        try:
            default = _check_value(stype, rs["default"])
        except ValueError:
            raise ConfigError(f"{who}: the default of {where} is not a {stype}; fix the value or the type.") from None
        settings[sname] = Setting(sname, stype, default, _str(rs, "help", who, where))

    return Module(mid, name, version, kernel, summary, policy, tuple(jobs), settings, folder)


def load_modules(folders: Iterable[Path], kernel_version: str = midstory.__version__) -> dict[str, Module]:
    """Load every module folder; two modules with the same id refuse."""
    out: dict[str, Module] = {}
    for f in folders:
        m = load_module(Path(f), kernel_version)
        if m.id in out:
            raise ConfigError(f'Two modules have the id "{m.id}"; remove one of them.')
        out[m.id] = m
    return out


def resolve_settings(module: Module, config: Config) -> dict[str, Any]:
    """The module's defaults overlaid with the user's values; a wrong type or an undeclared name refuses."""
    out = {n: s.default for n, s in module.settings.items()}
    for name, value in config.module_settings(module.id).items():
        s = module.settings.get(name)
        if s is None:
            raise ConfigError(f'In config.toml, the module "{module.id}" has no setting "{name}"; check the spelling or remove it.')
        try:
            out[name] = _check_value(s.type, value)
        except ValueError:
            raise ConfigError(
                f'In config.toml, the setting "{name}" of the module "{module.id}" must be a {s.type}; fix the value.'
            ) from None
    return out


# ---------------------------------------------------------------- data kinds and trust


def _overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def _job_kind_map(modules: dict[str, Module], config: Config) -> dict[str, frozenset[str]]:
    """Kinds of every job, as a fixed point: a notes input carries the kinds of every job of every module that may write there."""
    tags = [(_folder_key(f), set(k)) for f, k in folder_tags(config).items() if folder_problem(f) is None]
    writers = [(key, job.full_id) for m in modules.values() for key, _f, _ops in m.writes.folders for job in m.jobs]
    jobs = [j for m in modules.values() for j in m.jobs]
    kinds: dict[str, set[str]] = {j.full_id: set() for j in jobs}
    changed = True
    while changed:
        changed = False
        for j in jobs:
            acc: set[str] = set()
            for inp in j.inputs:
                if inp.startswith("notes:"):
                    key = _folder_key(inp[len("notes:"):])
                    acc.add("notes")
                    for tkey, tk in tags:
                        if _overlap(key, tkey):
                            acc |= tk
                    for wkey, wjob in writers:
                        if _overlap(key, wkey):
                            acc |= kinds[wjob]
                else:
                    acc |= _plain_kinds(inp, config)
            if not acc <= kinds[j.full_id]:
                kinds[j.full_id] |= acc
                changed = True
    return {k: frozenset(v) for k, v in kinds.items()}


def folder_tags(config: Config) -> dict[str, tuple[str, ...]]:
    """The data-kind tags on notes folders: the ones in config.toml, plus `voice_notes` on each folder voice notes write to once
    voice notes are on (and after: turning them off leaves the tag, because the text is still in the notes). With voice never
    on, nothing is added, so no existing job's kinds change."""
    tags = dict(config.folder_kinds)
    if config.voice_tagged:
        for folder in VOICE_FOLDERS:
            have = tags.get(folder, ())
            if VOICE_KIND not in have:
                tags[folder] = (*have, VOICE_KIND)
    return tags


def _plain_kinds(inp: str, config: Config | None = None) -> frozenset[str]:
    """The data kinds of an input that is not a notes folder. `requests` are the person's own words, so they are `own_answers`,
    and also `voice_notes` while voice notes are on or any open request was spoken (CONTRACTS.md section 3)."""
    if inp == "own_answers" and config is not None and config.voice_answer_present:
        return frozenset({"own_answers", VOICE_KIND})  # a sent spoken reply is among the answers
    if inp != "requests":
        return frozenset({inp})
    if config is not None and (config.voice_enabled or config.voice_request_open):
        return frozenset({"own_answers", VOICE_KIND})
    return frozenset({"own_answers"})


def _input_kinds(inp: str, jobmap: dict[str, frozenset[str]], modules: dict[str, Module], config: Config) -> frozenset[str]:
    if inp in ("calendar", "transcripts", "own_answers", "requests"):
        return _plain_kinds(inp, config)
    if not inp.startswith("notes:"):
        raise ConfigError(f'"{inp}" is not an input Midstory knows.')
    folder = inp[len("notes:"):]
    problem = folder_problem(folder)
    if problem is not None:
        raise ConfigError(f'The input "{inp}" {problem}.')
    key = _folder_key(folder)
    kinds = {"notes"}
    for f, tagged in folder_tags(config).items():
        if folder_problem(f) is None and _overlap(key, _folder_key(f)):
            kinds |= set(tagged)
    for m in modules.values():
        for wkey, _f, _ops in m.writes.folders:
            if _overlap(key, wkey):
                for job in m.jobs:
                    kinds |= jobmap[job.full_id]
    return frozenset(kinds)


def input_kinds(inp: str, modules: dict[str, Module], config: Config) -> frozenset[str]:
    """The data kinds one input carries (CONTRACTS.md section 3)."""
    return _input_kinds(inp, _job_kind_map(modules, config), modules, config)


def job_kinds(job: Job, modules: dict[str, Module], config: Config) -> frozenset[str]:
    """Every data kind a job reads: the union over its inputs."""
    jobmap = _job_kind_map(modules, config)
    out: set[str] = set()
    for inp in job.inputs:
        out |= _input_kinds(inp, jobmap, modules, config)
    return frozenset(out)


def job_untrusted(job: Job, config: Config | None = None) -> bool:
    """True if any input is calendar, transcripts or a notes folder, or `requests` or `own_answers` while that row carries
    `voice_notes` (an untrusted kind: speech-to-text also hears other voices). Without a config the row is the person's own words.

    Nothing in the runner calls this: `Storage.check` validates every proposal as untrusted text whatever the job reads, so this
    answer can't loosen a check. It is for tests and for any future place that might relax one (and must call it first)."""
    if any(i in UNTRUSTED_INPUTS or i.startswith("notes:") for i in job.inputs):
        return True
    return config is not None and any(i in ("requests", "own_answers") and VOICE_KIND in _plain_kinds(i, config) for i in job.inputs)


# ---------------------------------------------------------------- widening and prompt changes

_OP_WORDS = {"create": "add new notes", "append": "add text to existing notes", "replace": "replace the whole text of notes"}
_INPUT_WORDS = {
    "calendar": "your calendar",
    "transcripts": "your meeting transcripts",
    "own_answers": "your answers to its own questions",
    "requests": "your requests to reword one line",
}
def model_words(tier: str, models: dict[str, str] | None = None) -> str:
    """The model behind a tier as the person's config maps it, by its name: "Claude Haiku", not "the small model"."""
    name = (models or {}).get(tier) or DEFAULT_MODELS[tier]
    for family in ("haiku", "sonnet", "opus"):
        if family in name.lower():
            return f"Claude {family.capitalize()}"
    return f"the model {name}"


def shown_folder(folder: str) -> str:
    """A folder name for a person: nested folders read as "A > B", never as a path."""
    return f'"{folder.replace("/", " > ")}"'


def _ops_text(ops: Iterable[str]) -> str:
    words = [_OP_WORDS[o] for o in OPS if o in set(ops)]
    return " and ".join(words) if len(words) < 3 else ", ".join(words[:-1]) + " and " + words[-1]


def input_words(inp: str) -> str:
    if inp.startswith("notes:"):
        return f"your notes in {shown_folder(inp[len('notes:'):])}"
    return _INPUT_WORDS[inp]


def _list_text(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _folder_ops(m: Module) -> dict[tuple[str, ...], tuple[str, frozenset[str]]]:
    return {key: (folder, ops) for key, folder, ops in m.writes.folders}


def _job_summary(j: Job, models: dict[str, str] | None = None) -> str:
    return (
        f'the "{j.id}" job, which runs {j.schedule}, reads {_list_text([input_words(i) for i in j.inputs])}, '
        f"uses {model_words(j.model, models)} and may spend up to {j.max_minutes} minutes and ${j.max_usd:g} per run"
    )


def widening(old: Module | None, new: Module, models: dict[str, str] | None = None) -> list[str]:
    """One plain sentence per change that widens what the module can do. Narrowing changes are not listed."""
    out: list[str] = []
    name = new.name
    new_folders = _folder_ops(new)
    if old is None:
        for _key, (folder, ops) in new_folders.items():
            out.append(f'{name} may {_ops_text(ops)} in {shown_folder(folder)}.')
        for j in new.jobs:
            out.append(f"{name} has {_job_summary(j, models)}.")
        if not out:
            out.append(f"{name} asks for no write access and has no jobs.")
        return out

    # Compare what each folder may do under the deepest matching rule on both sides, for every folder either one names.
    # A dropped narrower sub-folder falls back to its parent's wider rule, which is a widening too.
    old_folders = _folder_ops(old)
    for key in [*new_folders, *(k for k in old_folders if k not in new_folders)]:
        folder = (new_folders.get(key) or old_folders[key])[0]
        before = old.writes.deepest(folder + "/x")
        after = new.writes.deepest(folder + "/x") or frozenset()
        if before is None:
            if after:
                out.append(f'{name} may now {_ops_text(after)} in {shown_folder(folder)}.')
        elif after - before:
            out.append(f'{name} may now also {_ops_text(after - before)} in {shown_folder(folder)}.')
    old_jobs = {j.id: j for j in old.jobs}
    for j in new.jobs:
        before_job = old_jobs.get(j.id)
        if before_job is None:
            out.append(f"{name} now has {_job_summary(j, models)}.")
            continue
        for inp in j.inputs:
            if inp.startswith("notes:"):
                seen_before = any(
                    i.startswith("notes:") and _folder_key(i[6:]) == _folder_key(inp[6:]) for i in before_job.inputs
                )
            else:
                seen_before = inp in before_job.inputs
            if not seen_before:
                out.append(f'The "{j.id}" job of {name} may now read {input_words(inp)}.')
        if TIER_ORDER.index(j.model) > TIER_ORDER.index(before_job.model):
            out.append(f'The "{j.id}" job of {name} now uses {model_words(j.model, models)}, which costs more.')
        if j.max_usd > before_job.max_usd:
            out.append(f'The "{j.id}" job of {name} may now spend up to ${j.max_usd:g} per run, up from ${before_job.max_usd:g}.')
        if j.max_minutes > before_job.max_minutes:
            out.append(
                f'The "{j.id}" job of {name} may now run up to {j.max_minutes} minutes, up from {before_job.max_minutes}.'
            )
    return out


def prompt_changes(old: Module | None, new: Module) -> list[str]:
    """Full ids of jobs whose prompt changed between `old` and `new`."""
    if old is None:
        return []
    before = {j.full_id: j.prompt_sha256 for j in old.jobs}
    return [j.full_id for j in new.jobs if j.full_id in before and before[j.full_id] != j.prompt_sha256]


# ---------------------------------------------------------------- snapshots (what a person approved)


def snapshot(module: Module) -> dict[str, Any]:
    """The parts of a module that decide what it can do, as plain JSON values in a fixed order."""
    return {
        "id": module.id,
        "name": module.name,
        "version": module.version,
        "writes": {f: sorted(ops, key=OPS.index) for _key, f, ops in sorted(module.writes.folders, key=lambda x: x[1])},
        "jobs": [
            {
                "id": j.id,
                "schedule": j.schedule,
                "inputs": sorted(j.inputs),
                "model": j.model,
                "max_minutes": j.max_minutes,
                "max_usd": j.max_usd,
                "prompt_sha256": j.prompt_sha256,
            }
            for j in sorted(module.jobs, key=lambda j: j.id)
        ],
    }


def fingerprint(module: Module) -> str:
    """SHA-256 of the canonical JSON of the module's snapshot."""
    text = json.dumps(snapshot(module), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def from_snapshot(data: dict[str, Any]) -> Module:
    """A Module rebuilt from `snapshot()`, good enough for `widening()` and `prompt_changes()`. Its folder is empty."""
    mid = data["id"]
    jobs = tuple(
        Job(mid, j["id"], f"{mid}.{j['id']}", j["schedule"], "", j["prompt_sha256"], tuple(j["inputs"]), j["model"],
            int(j["max_minutes"]), float(j["max_usd"]))
        for j in data["jobs"]
    )
    policy = WritePolicy.from_writes(mid, {f: list(ops) for f, ops in data["writes"].items()})
    return Module(mid, data["name"], data["version"], "", "", policy, jobs, {}, Path(""))
