"""The live state a paired device's pages show: the status line (Timer, Lookout, Claude), the Waiting count, whether a job is
blocked on an ask, the title tab's clock and whether the Voice notes page exists. Worked out once per request, from what the
Status page already computes (`midstory.status`).

Quiet while all is well: an item shows only its name. The one that needs a look becomes a block that says what is wrong. A state
that is not known cheaply shows "--": never a guess.
"""

from __future__ import annotations

import shutil
from zoneinfo import ZoneInfo

from midstory import config as config_mod
from midstory import status as status_mod
from midstory.lookout.render import Live, Status

OK, BAD, UNKNOWN = "ok", "bad", "unknown"


def claude_found() -> bool:
    """Whether the `claude` command is on the PATH (a cheap look; whether it is signed in is not)."""
    return shutil.which("claude") is not None


def status_items(summary: status_mod.Summary | None, claude: bool) -> tuple[Status, ...]:
    if summary is None:
        timer = Status("Timer", UNKNOWN, "--")
    elif any(h.failing for h in summary.jobs):
        timer = Status("Timer", BAD, "Timer failing")
    elif any(h.last_ok is not None for h in summary.jobs):
        timer = Status("Timer")
    else:
        timer = Status("Timer", UNKNOWN, "--")  # nothing has run yet, so there is nothing to say
    return (
        timer,
        Status("Lookout"),  # this page is being served by it
        Status("Claude") if claude else Status("Claude", BAD, "Claude not found"),
    )


def build(home, ctx) -> Live:
    """The live state for the request being served (`ctx` is the server's `LookoutContext`)."""
    now = ctx.now()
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
    )
