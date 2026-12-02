"""Privacy check: each data kind must allow the job's destination in the user's `[privacy]` config, before any model call.

Named in CONTRACTS.md section 3, step 1 (a mismatch refuses the run and raises one ask; nothing is sent anywhere).
A kind not listed in `[privacy]` is allowed nowhere. This module answers questions and writes text; it sends nothing and
raises no ask (the runner does that with the sentences returned here).
"""

from __future__ import annotations

import json
from pathlib import Path

from midstory.config import DESTINATIONS, Config
from midstory.errors import ConfigError
from midstory.manifest import Job, Module, input_words, job_kinds

KIND_NAMES = {
    "calendar": "calendar events",
    "transcripts": "meeting transcripts",
    "notes": "your notes",
    "own_answers": "your own answers",
    "voice_notes": "voice notes",
}
DESTINATION_NAMES = {"claude": "Claude", "local": "a model on your own computer"}


def kind_name(kind: str) -> str:
    """A kind as a person reads it; a user-tagged kind keeps its own name."""
    return KIND_NAMES.get(kind, kind)


def _job_name(job: Job, modules: dict[str, Module]) -> str:
    m = modules.get(job.module)
    return f"{m.name if m else job.module} {job.id}"


def check_job(job: Job, modules: dict[str, Module], config: Config, destination: str = "claude") -> list[str]:
    """One plain sentence per data kind of the job that may not go to `destination`. Empty means the job may run."""
    if destination not in DESTINATIONS:
        raise ConfigError(f'"{destination}" is not a place data can go; use "claude" or "local".')
    out = []
    for kind in sorted(job_kinds(job, modules, config)):
        if destination not in config.allowed_destinations(kind):
            name = kind_name(kind)
            out.append(
                f"The {_job_name(job, modules)} job reads {name}, and your privacy settings "
                f"don't allow {name} to go to {DESTINATION_NAMES[destination]}."
            )
    return out


def _where(config: Config, kind: str) -> str:
    dests = config.allowed_destinations(kind)
    if not dests:
        return "nowhere (not allowed by your privacy settings)"
    return " and ".join(DESTINATION_NAMES[d] for d in dests)


def privacy_note(config: Config) -> str:
    """One sentence for `midstory privacy` and `doctor` when config.toml was edited after an answer, so the file wins."""
    kinds = ", ".join(kind_name(k.split(".", 1)[1]) for k in config.privacy_dropped)
    return (
        f"Your config.toml was edited after you answered a question about {kinds}, so the file applies "
        "and that answer is not in force (the stricter setting wins)."
    )


def wispr_set_up(home: Path) -> bool:
    """True when `state/sources.json` has a `wispr` entry (midstory transcripts wispr setup). Reads only; never raises."""
    try:
        data = json.loads((Path(home) / "state" / "sources.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("wispr"), dict)


def wispr_blocked(config: Config) -> bool:
    """True when meeting transcripts may not go to Claude, so no Wispr Flow run may start."""
    return "claude" not in config.allowed_destinations("transcripts")


def sources_lines(config: Config) -> list[str]:
    """The "Sources" part of the report: what the Wispr Flow source sends, and whether the privacy rule allows it."""
    status = (
        "blocked. Your privacy settings don't allow meeting transcripts to go to Claude, so nothing is fetched."
        if wispr_blocked(config)
        else "allowed."
    )
    return [
        "Sources",
        "Wispr Flow: fetches your meeting transcripts through Claude. Claude reads each transcript once while fetching it,",
        "  and once more if a job then writes notes from it.",
        f"  Meeting transcripts may go to: {_where(config, 'transcripts')}",
        f"  Status: {status}",
        "",
    ]


def report(modules: dict[str, Module], config: Config, wispr: bool = False) -> str:
    """Plain-language text for `midstory privacy`: for each job what it reads, where that data may go, allowed or blocked.

    With `wispr` (Wispr Flow is set up) a "Sources" part follows the jobs."""
    lines = ["Midstory privacy report", ""]
    jobs = [(m, j) for m in modules.values() for j in m.jobs]
    if not jobs:
        lines.append("No module has a job yet, so nothing is read or sent.")
    for m, j in jobs:
        kinds = sorted(job_kinds(j, modules, config))
        problems = check_job(j, modules, config, "claude")
        lines.append(f"{m.name}, {j.id} job")
        lines.append("  Reads: " + "; ".join(input_words(i) for i in j.inputs))
        lines.append("  Carries: " + ", ".join(kind_name(k) for k in kinds))
        if "voice_notes" in kinds:
            lines.append("  Voice notes: what you said, as text. Speech-to-text also hears other voices, so it is treated like text from other people.")
        for k in kinds:
            lines.append(f"  {kind_name(k)} may go to: {_where(config, k)}")
        if problems:
            lines.append("  Status: blocked. " + " ".join(problems))
        else:
            lines.append("  Status: allowed to run with Claude.")
        lines.append("")
    if wispr:
        lines.extend(sources_lines(config))
    if config.privacy_dropped:
        lines.append(privacy_note(config))
    return "\n".join(lines).rstrip() + "\n"
