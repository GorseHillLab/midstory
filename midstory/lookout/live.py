"""The live state a paired device's pages show: the four annunciators, the Waiting count, the title bar's clock and whether the
Voice notes page exists. Worked out once per request, from what the Status page already computes (`midstory.status`).

A lamp lights only when something needs a look (amber) or is wrong (red); while all is well it stays dark with its state written
in it. A state that is not known cheaply shows "--": never a guess.
"""

from __future__ import annotations

import shutil
from zoneinfo import ZoneInfo

from midstory import config as config_mod
from midstory import status as status_mod
from midstory.lookout.render import Live

OFF, AMBER, RED = "off", "amber", "red"


def claude_found() -> bool:
    """Whether the `claude` command is on the PATH (a cheap look; whether it is signed in is not)."""
    return shutil.which("claude") is not None


def lamps(summary: status_mod.Summary | None, claude: bool) -> tuple[tuple[str, str, str], ...]:
    if summary is None:
        timer = ("TIMER", "--", OFF)
        asks = ("ASKS", "--", OFF)
    else:
        if any(h.failing for h in summary.jobs):
            timer = ("TIMER", "FAILING", RED)
        elif any(h.last_ok is not None for h in summary.jobs):
            timer = ("TIMER", "RUNNING", OFF)
        else:
            timer = ("TIMER", "--", OFF)
        if summary.blockers:
            asks = ("ASKS", f"{summary.blockers} BLOCKING", RED)
        elif summary.open_asks:
            asks = ("ASKS", f"{summary.open_asks} WAITING", AMBER)
        else:
            asks = ("ASKS", "NONE", OFF)
    return (
        timer,
        ("LOOKOUT", "ONLINE", OFF),  # this page is being served by it
        ("CLAUDE", "INSTALLED", OFF) if claude else ("CLAUDE", "NOT FOUND", RED),
        asks,
    )


def build(home, ctx) -> Live:
    """The live state for the request being served (`ctx` is the server's `LookoutContext`)."""
    now = ctx.now()
    voice = False
    try:
        cfg = config_mod.load(home)
        voice = cfg.voice_enabled
        now = now.astimezone(ZoneInfo(cfg.zone))
    except Exception:  # noqa: BLE001 - a broken config is reported by the pages themselves
        pass
    try:
        summary = status_mod.summary(home, ctx.jobs(), ctx.now())
    except Exception:  # noqa: BLE001 - the lamps then read "--"
        summary = None
    return Live(
        waiting=summary.open_asks if summary else 0,
        blockers=summary.blockers if summary else 0,
        lamps=lamps(summary, claude_found()),
        day=now.strftime("%a %d-%b").upper(),
        clock=now.strftime("%H:%M"),
        voice=voice,
    )
