"""The live state a paired device's pages show: the status line (Timer, Lookout, Claude), the Waiting count, whether a job is
blocked on an ask, the title tab's clock and whether the Voice notes page exists. Worked out once per request, from what the
Status page already computes (`midstory.status`).

Quiet while all is well: an item shows only its name. The one that needs a look becomes a block that says what is wrong. A state
that is not known cheaply shows "--": never a guess.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from midstory import config as config_mod
from midstory import status as status_mod
from midstory.lookout.render import Live, Status

OK, BAD, UNKNOWN = "ok", "bad", "unknown"


def claude_found() -> bool:
    """Whether the `claude` command is on the PATH (a cheap look; whether it is signed in is not)."""
    return shutil.which("claude") is not None


# A job failing for one of these reasons is Claude's problem, not the timer's: the line names Claude instead.
CLAUDE_WORDS = {"not_found": "Claude not found", "not_signed_in": "Claude signed out", "usage_limit": "Claude at its limit"}


def status_items(summary: status_mod.Summary | None, claude: bool) -> tuple[Status, ...]:
    failing = [h for h in summary.jobs if h.failing] if summary is not None else []
    causes = {status_mod.recognised_cause(h) for h in failing}
    claude_words = next((w for c, w in CLAUDE_WORDS.items() if c in causes), None)
    if not claude:
        claude_words = CLAUDE_WORDS["not_found"]
    if summary is None:
        timer = Status("Timer", UNKNOWN, "--")
    elif failing and None not in causes:
        timer = Status("Timer")  # every failing job failed for a reason of Claude's; the timer did its part
    elif failing:
        timer = Status("Timer", BAD, "Timer failing")
    elif any(h.last_ok is not None for h in summary.jobs):
        timer = Status("Timer")
    else:
        timer = Status("Timer", UNKNOWN, "--")  # nothing has run yet, so there is nothing to say
    return (
        timer,
        Status("Lookout"),  # this page is being served by it
        Status("Claude", BAD, claude_words) if claude_words else Status("Claude"),
    )


def build(home, ctx) -> Live:
    """The live state for the request being served (`ctx` is the server's `LookoutContext`)."""
    now = ctx.now()
    # The page script keeps the clock current only when it shows the real time; a demo or a test runs on its own fixed time.
    try:
        ticking = abs((now - datetime.now(timezone.utc)).total_seconds()) <= 120
    except TypeError:  # a time without a zone
        ticking = False
    voice, zone = False, ""
    try:
        cfg = config_mod.load(home)
        voice = cfg.voice_enabled
        now = now.astimezone(ZoneInfo(cfg.zone))
        zone = cfg.zone
    except Exception:  # noqa: BLE001 - a broken config is reported by the pages themselves
        pass
    try:
        summary = status_mod.summary(home, ctx.jobs(), ctx.now())
    except Exception:  # noqa: BLE001 - the Timer then reads "--"
        summary = None
    return Live(
        waiting=summary.open_asks if summary else 0,
        blockers=summary.blockers if summary else 0,
        status=status_items(summary, claude_found()),
        day=f"{now:%a} {now.day} {now:%b}",
        clock=f"{now.hour}:{now.minute:02d}",
        voice=voice,
        zone=zone,
        ticking=ticking,
    )
