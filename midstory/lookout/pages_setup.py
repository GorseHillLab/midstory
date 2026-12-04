"""The Lookout's setup pages (Setup, Sources, Privacy, Jobs) and the actions their buttons run.

Every action here calls the same function the command line calls (`midstory.setup_actions`, `overrides`, `collect_doctor`).
Every change is local-only: the server runs an action only for a request from this computer (see `server._is_local`); from
a phone the pages are read-only. Calendar links and the ntfy
topic are write-only: nothing here ever puts one on a page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from midstory import asks, devlog, jobstate, notify, overrides, scheduler, setup_actions, status
from midstory import config as config_mod
from midstory import privacy as privacy_mod
from midstory.errors import MidstoryError, Refused
from midstory.feeds import audio as audio_feed
from midstory.feeds import lokalbot as lokalbot_feed
from midstory.feeds import secrets as feed_secrets
from midstory.lookout import theme as theme_mod
from midstory.lookout.render import esc, flash_html, layout, _token
from midstory.manifest import job_kinds

log = logging.getLogger("midstory.lookout")

READ_ONLY = "Change this on your computer."
LOKALBOT_CHOICE = "LokalBot, recommended (free, open source and private)"
_KIND_SAFE = set("abcdefghijklmnopqrstuvwxyz0123456789_")
JOB_STATES = (("ask", "Ask before each change"), ("live", "Let it file changes"), ("shadow", "Back to shadow"))


@dataclass
class Env:
    """What a page or an action needs: the home, the clock, and a way to open the home (config and modules) fresh."""

    home: Path
    now: datetime
    open_home: Callable[[], object]
    token: str
    local: bool
    port: int = 0


# ------------------------------------------------------------------------------------------------ helpers


def _form(env: Env, action: str, inner: str) -> str:
    """A form that posts to `action`. From a phone no form is drawn at all."""
    if not env.local:
        return ""
    return f'<form method="post" action="{esc(action)}">{_token(env.token)}{inner}</form>'


def _button(label: str, *, name: str = "", value: str = "", cls: str = "", disabled: bool = False) -> str:
    attrs = f' name="{esc(name)}" value="{esc(value)}"' if name else ""
    attrs += f' class="{cls}"' if cls else ""
    if disabled:
        return f'<button type="button" disabled>{esc(label)}</button>'
    return f'<button type="submit"{attrs}>{esc(label)}</button>'


def _readonly(env: Env) -> str:
    return "" if env.local else f'<div class="notice">{esc(READ_ONLY)} Setup is read-only from a phone, except the theme.</div>'


def _local_time(env: Env, when: datetime | None, zone: str) -> str:
    if when is None:
        return "never"
    try:
        return when.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return when.strftime("%Y-%m-%d %H:%M")


_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _clock(t) -> str:
    return f"{t.hour}:{t.minute:02d}"


def schedule_words(schedule: str, nxt: datetime | None, now: datetime, zone_note: str = "") -> tuple[str, str]:
    """A schedule the way a person says it: ("every day at 7:45", "tomorrow at 7:45"). `nxt` and `now` are in the home's zone.
    A schedule this does not recognise comes back as written; no next time comes back as "unknown". `zone_note` (the zone's
    name, when it differs from the computer's) is added once, in brackets, after the next time."""
    try:
        spec = scheduler.parse_spec(schedule)
    except Exception:  # noqa: BLE001 - shown as it is
        spec = None
    if spec is None:
        said = schedule
    elif spec.kind == "hourly":
        said = "every hour"
    elif spec.kind == "daily":
        said = f"every day at {_clock(spec.at)}"
    else:
        said = f"{_DAY_NAMES[spec.weekday]}s at {_clock(spec.at)}"
    if nxt is None:
        return said, "unknown"
    days = (nxt.date() - now.date()).days
    if days == 0:
        day = "today"
    elif days == 1:
        day = "tomorrow"
    else:
        day = f"{_DAY_NAMES[nxt.weekday()]} {nxt.day} {nxt:%B}"
    text = f"{day} at {_clock(nxt)}"
    return said, f"{text} ({zone_note})" if zone_note else text


def _problem(text: str) -> str:
    devlog.ui("banner", f"error {text}")
    return f'<div class="notice error">{esc(text)}</div>'


def _opened(env: Env):
    """The home, opened fresh (config and modules), or (None, the sentence that says why not)."""
    try:
        return env.open_home(), None
    except MidstoryError as exc:
        return None, str(exc)


# ------------------------------------------------------------------------------------------------ setup


_FIX_TEXT = {
    "modules": ("Allow it in Waiting", None),
    "timers": ("Install the timers and the Lookout service", "/setup/timers/install"),
    "lookout": ("Install the timers and the Lookout service", "/setup/timers/install"),
}


def _swatch(name: str) -> str:
    """A small picture of a theme's screen, ink and strip. Its own data-theme colours it; "Match the system" shows two, Classic and Night."""
    one = '<span class="swatch" data-theme="{}" aria-hidden="true"><i class="sw-ink"></i><i class="sw-strip"></i></span>'
    if name == "system":
        return f'<span class="swatch pair" aria-hidden="true">{one.format("classic")}{one.format("night")}</span>'
    return one.format(name)


def _theme_section(env: Env) -> str:
    """The theme picker. The theme is a display preference, so (unlike the rest of Setup) the form is drawn from a phone too. One
    radio per theme; each swatch carries its own data-theme so that theme's own variables colour it (no style attributes)."""
    try:
        current = theme_mod.load(env.home)
    except Exception:  # noqa: BLE001 - a page is never lost over its colours
        current = theme_mod.DEFAULT
    choices = "".join(
        f'<label class="pick"><input type="radio" name="theme" value="{name}"{" checked" if name == current else ""}>'
        f"{_swatch(name)}"
        f"<span>{esc(theme_mod.LABELS[name])}</span></label>"
        for name in theme_mod.THEMES
    )
    return (
        "<h2>Theme</h2>"
        '<form class="card themes" method="post" action="/theme">'
        f'{_token(env.token)}<div class="picks">{choices}</div>'
        '<button type="submit">Save</button></form>'
    )


def setup_page(env: Env, flash) -> str:
    from midstory.cli import setup as cli_setup

    parts = [flash_html(flash), _readonly(env), _theme_section(env)]
    try:
        lines = cli_setup.collect_doctor(env.home, live=False, cached=True, paths=False)
    except Exception:
        log.exception("Doctor failed unexpectedly")
        lines = [(False, "The checks could not run; check the Midstory log.", None)]
    parts.append("<h2>What Midstory found</h2>")
    missing = {fix for ok, _t, fix in lines if ok is None and fix in ("timers", "lookout")}
    for ok, text, fix in lines:
        cls = {True: "ok", False: "error", None: ""}[ok]
        label = {True: "ok", False: "problem", None: "note"}[ok]
        extra = ""
        if fix == "modules":
            extra = '<p><a href="/">Allow it in Waiting</a></p>'
        # the install button is in "Timers and the Lookout service" below; the notes here keep only their sentence
        parts.append(f'<section class="card line {cls}"><p><strong>{esc(label)}:</strong> {esc(text)}</p>{extra}</section>')

    parts.append("<h2>Timers and the Lookout service</h2>")
    parts.append(
        '<div class="card"><p>The timer runs what is due every minute. The Lookout service keeps this page running in the '
        "background and starts it again after a restart.</p>"
        + _form(env, "/setup/timers/install", _button("Install the timers and the Lookout service", cls="recommended"))
        + ("" if missing == {"timers", "lookout"} else _form(env, "/setup/timers/remove", _button("Remove the timers and the Lookout service")))
        + "</div>"
    )

    parts.append("<h2>Connect your data</h2>")
    n = _safe(lambda: setup_actions.calendar_count(env.home)) or 0
    folder = setup_actions.transcripts_folder(env.home)
    cal = f"{n} link{'' if n == 1 else 's'} saved" if n else "no link saved yet"
    parts.append(
        '<div class="card">'
        f"<p>Calendar: {esc(cal)}.</p>"
        f"<p>Transcripts: {'a folder is set' if folder else 'no folder set yet'}.</p>"
        '<p><a href="/sources">Go to Sources</a></p></div>'
    )

    parts.append("<h2>Try it</h2>")
    parts.append(
        '<div class="card"><p>The demo runs Midstory on invented notes in a temporary folder. No model call, no network, nothing of yours is touched.</p>'
        + _form(env, "/setup/demo", _button("Try the demo"))
        + "</div>"
        '<div class="card"><p>Check the Claude sign-in. This makes one tiny real call to Claude (one word, no tools) '
        "and runs only when you press the button.</p>"
        + _form(env, "/setup/claude-check", _button("Check the Claude sign-in (makes one call)"))
        + "</div>"
    )
    return layout("Setup", "/setup", "".join(parts))


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def act_timers_install(env: Env, form: dict) -> tuple[str, str, str]:
    home, problem = _opened(env)
    if home is None:
        return "/setup", "error", problem
    if not setup_actions.schedule_check(home):  # already installed and current: reinstalling would restart this very Lookout
        return "/setup", "ok", "The timers and the Lookout service are already installed and current."
    backend, written = setup_actions.schedule_install(home, True, defer_lookout=True)
    where = ""
    if home.config.lookout_port != env.port:
        where = (f" The service listens at http://127.0.0.1:{home.config.lookout_port}/ ; this window is on a different address, "
                 "so reopen the Lookout there with `midstory lookout open` before you close the terminal that started it.")
    if backend == "cron":
        return "/setup", "ok", "The timer is installed. cron can't keep the Lookout running, so start it yourself with `midstory lookout`."
    return "/setup", "ok", f"The timers are installed ({len(written)} file{'' if len(written) == 1 else 's'} written) and the Lookout now runs in the background.{where}"


def act_timers_remove(env: Env, form: dict) -> tuple[str, str, str]:
    home, problem = _opened(env)
    if home is None:
        return "/setup", "error", problem
    setup_actions.schedule_uninstall(home, defer_lookout=True)
    return "/setup", "ok", "The timers and the Lookout service are removed. If this page stops answering, start it with `midstory lookout open`."


def act_demo(env: Env, form: dict) -> tuple[str, str, str]:
    from midstory.cli import setup as cli_setup

    return "/setup", "text", cli_setup.run_demo_text()


def act_claude_check(env: Env, form: dict) -> tuple[str, str, str]:
    from midstory.cli import setup as cli_setup

    lines = cli_setup._check_claude(True)
    ok = all(status_ok for status_ok, _ in lines)
    return "/setup", "ok" if ok else "error", " ".join(text for _, text in lines)


# ------------------------------------------------------------------------------------------------ sources


def sources_page(env: Env, flash) -> str:
    home, problem = _opened(env)
    parts = [flash_html(flash), _readonly(env)]
    if home is None:
        parts.append(_problem(problem))
        return layout("Sources", "/sources", "".join(parts))
    zone = home.config.zone

    # calendar: write-only. Only a count and the last refresh are ever shown.
    try:
        n = setup_actions.calendar_count(home.path)
        count_text = f"{n} calendar link{'' if n == 1 else 's'} saved" if n else "No calendar link saved yet"
    except MidstoryError as exc:
        n, count_text = 0, str(exc)
    last = setup_actions.feeds_time(home.path, "calendar_refreshed")
    parts.append("<h2>Calendar</h2>")
    parts.append(
        f'<div class="card"><p>{esc(count_text)}' + (f", last refreshed {esc(_local_time(env, last, zone))}" if n and last else "") + ".</p>"
        '<p class="muted">A calendar link is private. Once saved it is never shown again.</p>'
        + _form(
            env, "/sources/calendar/add",
            '<label for="cal-link">Paste a private calendar link (https:// or webcal://)</label>'
            '<input id="cal-link" type="password" name="link" autocomplete="off" autocapitalize="off" spellcheck="false" required>'
            + _button("Save the link", cls="recommended"),
        )
        + (_form(env, "/sources/calendar/refresh", _button("Refresh now")) if n else "")
        + (_form(env, "/sources/calendar/remove", _button("Remove all")) if n else "")
        + "</div>"
    )

    # transcripts
    folder = setup_actions.transcripts_folder(home.path)
    app = setup_actions.transcripts_app(home.path)
    app_label = "LokalBot" if app == lokalbot_feed.APP else "Any app (plain files)"
    parts.append("<h2>Meeting transcripts</h2>")
    parts.append(
        '<div class="card">'
        + (f"<p>Folder: <code>{esc(folder)}</code> ({esc(app_label)})</p>" if folder else "<p>No transcripts folder is set yet.</p>")
        + _form(
            env, "/sources/transcripts/set",
            '<label for="tr-path">The folder where your transcripts are</label>'
            f'<input id="tr-path" type="text" name="path" value="{esc(folder) if folder else ""}" autocomplete="off" required>'
            '<label for="tr-app">Which app wrote them</label>'
            '<select id="tr-app" name="app">'
            # LokalBot, the app the guides recommend, comes first; the saved choice (plain files unless set) stays selected
            f'<option value="lokalbot"{" selected" if app == lokalbot_feed.APP else ""}>'
            f'{esc(LOKALBOT_CHOICE)}</option>'
            f'<option value="generic"{" selected" if app != lokalbot_feed.APP else ""}>Any app (plain files)</option></select>'
            + _button("Save the folder", cls="recommended"),
        )
        + (_form(env, "/sources/transcripts/sync", _button("Sync now")) if folder else "")
        + "</div>"
    )

    # audio
    audio = audio_feed.audio_folder(home.path)
    parts.append("<h2>Audio recordings</h2>")
    engine_line = ""
    try:
        engine, why = audio_feed.find_engine(audio_feed.read_settings(home.path))
        if why == audio_feed.NEEDS_MODEL:  # the command line keeps the exact sentence; the page says it plainly
            why = "The speech-to-text program is installed, but it has no speech model yet. The Sources guide says how to add one."
        engine_line = f"<p>Speech-to-text found: {esc(engine.name)}.</p>" if engine else f'<p class="muted">{esc(why)}</p>'
    except MidstoryError as exc:
        engine_line = f'<p class="muted">{esc(str(exc))}</p>'
    parts.append(
        '<div class="card"><p class="muted">Recordings you drop in this folder are turned into text on this computer. They are never sent anywhere and never changed.</p>'
        + (f"<p>Folder: <code>{esc(audio)}</code></p>" if audio else "<p>No audio folder is set yet.</p>")
        + engine_line
        + _form(
            env, "/sources/audio/set",
            '<label for="au-path">The folder where you drop recordings</label>'
            f'<input id="au-path" type="text" name="path" value="{esc(audio) if audio else ""}" autocomplete="off" required>'
            + _button("Save the folder", cls="recommended"),
        )
        + (_form(env, "/sources/audio/run", _button("Transcribe now")) if audio else "")
        + "</div>"
    )

    # voice notes: one switch. It changes `[voice] enabled` and nothing else; the privacy answer is the person's own, on Privacy.
    voice_on = home.config.voice_enabled
    parts.append("<h2>Voice notes</h2>")
    parts.append(
        '<div class="card">'
        + ("<p>Voice notes are on.</p>" if voice_on else "<p>Voice notes are off.</p>")
        + "<p class=\"muted\">Turning them on lets the Midstory app add what you say to your Commitments note and today's daily note. "
        "Jobs that read those notes wait until you allow voice notes on the Privacy page. "
        "Turning voice notes off later doesn't undo that, because what you said stays in your notes.</p>"
        + _form(
            env, "/sources/voice/set",
            f'<input type="hidden" name="enabled" value="{"0" if voice_on else "1"}">'
            + _button("Turn voice notes off" if voice_on else "Turn voice notes on", cls="" if voice_on else "recommended"),
        )
        + "</div>"
    )

    # ntfy: write-only
    try:
        topic_set = setup_actions.notify_is_set(home.path)
    except Exception:
        topic_set = False
    parts.append("<h2>Phone alerts (ntfy)</h2>")
    parts.append(
        '<div class="card">'
        + ("<p>A topic is saved.</p>" if topic_set else "<p>No topic saved yet.</p>")
        + '<p class="muted">ntfy is a free app that shows Midstory\'s alerts on your phone; the Sources guide has the steps.</p>'
        + '<p class="muted">The topic address is private. Once saved it is never shown again.</p>'
        + _form(
            env, "/sources/notify/set",
            '<label for="nt-topic">Your ntfy topic address (https://)</label>'
            '<input id="nt-topic" type="password" name="topic" autocomplete="off" autocapitalize="off" spellcheck="false" required>'
            + _button("Save the topic", cls="recommended"),
        )
        + (_form(env, "/sources/notify/remove", _button("Remove the topic")) if topic_set else "")
        + "</div>"
    )
    return layout("Sources", "/sources", "".join(parts))


def _field(form: dict, name: str) -> str:
    return (form.get(name) or [""])[0]


def act_calendar_add(env: Env, form: dict) -> tuple[str, str, str]:
    n = setup_actions.calendar_add(env.home, _field(form, "link"))
    return "/sources", "ok", f"Saved. You now have {n} calendar link{'' if n == 1 else 's'}."


def act_calendar_refresh(env: Env, form: dict) -> tuple[str, str, str]:
    problems = setup_actions.calendar_refresh(env.home, env.now)
    if not problems:
        return "/sources", "ok", "The calendar is up to date."
    return "/sources", "error", " ".join(problems)


def act_calendar_remove(env: Env, form: dict) -> tuple[str, str, str]:
    removed = setup_actions.calendar_remove_all(env.home)
    return "/sources", "ok", "Every saved calendar link is removed." if removed else "No calendar link was saved."


def act_transcripts_set(env: Env, form: dict) -> tuple[str, str, str]:
    app = _field(form, "app") or "generic"
    setup_actions.transcripts_set_folder(env.home, _field(form, "path"), app)
    return "/sources", "ok", "The transcripts folder is set. Press Sync now to copy them in."


def act_transcripts_sync(env: Env, form: dict) -> tuple[str, str, str]:
    home, problem = _opened(env)
    if home is None:
        return "/sources", "error", problem
    r = setup_actions.transcripts_sync(home)
    text = f"Transcripts: {len(r.new)} new, {len(r.changed)} changed, {len(r.unchanged)} unchanged, {len(r.skipped)} skipped."
    return "/sources", "ok", text


def act_audio_set(env: Env, form: dict) -> tuple[str, str, str]:
    setup_actions.audio_set_folder(env.home, _field(form, "path"))
    return "/sources", "ok", "The audio folder is set. Recordings in it are transcribed on this computer."


def act_audio_run(env: Env, form: dict) -> tuple[str, str, str]:
    lines, notes, ok = setup_actions.audio_run(env.home)
    text = " ".join(lines + notes) or "No audio files are waiting."
    return "/sources", "ok" if ok else "error", text


def act_voice_set(env: Env, form: dict) -> tuple[str, str, str]:
    on = _field(form, "enabled") == "1"
    setup_actions.voice_set(env.home, on, env.now)
    if on:
        return "/sources", "ok", "Voice notes are on. A job that reads those two folders waits until you allow it on the Privacy page."
    return "/sources", "ok", "Voice notes are off."


def act_notify_set(env: Env, form: dict) -> tuple[str, str, str]:
    setup_actions.notify_set(env.home, _field(form, "topic"))
    return "/sources", "ok", "Saved. Midstory will send alerts to that topic."


def act_notify_remove(env: Env, form: dict) -> tuple[str, str, str]:
    removed = setup_actions.notify_remove(env.home)
    return "/sources", "ok", "The topic is removed." if removed else "No topic was saved."


# ------------------------------------------------------------------------------------------------ privacy


def _known_kinds(home) -> list[str]:
    kinds = set(home.config.privacy) | set(privacy_mod.KIND_NAMES)
    for m in home.modules.values():
        for j in m.jobs:
            kinds |= set(job_kinds(j, home.modules, home.config))
    return sorted(k for k in kinds if k and set(k) <= _KIND_SAFE)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def privacy_page(env: Env, flash) -> str:
    home, problem = _opened(env)
    parts = [flash_html(flash), _readonly(env)]
    if home is None:
        parts.append(_problem(problem))
        return layout("Privacy", "/privacy", "".join(parts))
    cfg = home.config
    parts.append(f"<h2>What each job reads</h2><pre>{esc(privacy_mod.report(home.modules, cfg))}</pre>")
    parts.append("<h2>Where each kind of data may go</h2>")
    parts.append(
        '<p class="muted">Claude means Claude Code, which sends the data to Anthropic to be read by the model. '
        "If you edit config.toml after changing a setting here, the file wins.</p>"
    )
    for kind in _known_kinds(home):
        dests = cfg.allowed_destinations(kind)
        in_file = cfg.privacy_file.get(kind)
        key = f"privacy.{kind}"
        if key in cfg.privacy_dropped:
            where = "config.toml was edited after a change here, so the file applies."
        elif key in cfg.overridden:
            where = "Changed by you (the file says " + ("nothing" if in_file is None else (", ".join(in_file) or "nowhere")) + ")."
        else:
            where = "As config.toml says." if in_file is not None else "Not listed in config.toml, so it goes nowhere."
        boxes = "".join(
            f'<label class="check"><input type="checkbox" name="dest" value="{d}"{" checked" if d in dests else ""}> '
            f"{esc(privacy_mod.DESTINATION_NAMES[d])}</label>"
            for d in ("claude", "local")
        )
        parts.append(
            f'<section class="card"><h3>{esc(_cap(privacy_mod.kind_name(kind)))}</h3><p class="muted">{esc(where)}</p>'
            + _form(env, "/privacy/save", f'<input type="hidden" name="kind" value="{esc(kind)}">{boxes}' + _button("Save"))
            + "</section>"
        )
    if cfg.privacy_dropped:
        parts.append(f'<div class="notice">{esc(privacy_mod.privacy_note(cfg))}</div>')
    return layout("Privacy", "/privacy", "".join(parts))


def act_privacy_save(env: Env, form: dict) -> tuple[str, str, str]:
    home, problem = _opened(env)
    if home is None:
        return "/privacy", "error", problem
    kind = _field(form, "kind")
    if kind not in _known_kinds(home):
        raise Refused("That is not a kind of data Midstory knows about, so nothing was changed.")
    chosen = [d for d in ("claude", "local") if d in form.get("dest", [])]
    setup_actions.request_privacy(home, kind, chosen, env.now)
    return "/", "ok", "A question is waiting below. Answer it to change where this data may go; until then nothing has changed."


# ------------------------------------------------------------------------------------------------ jobs


def jobs_page(env: Env, flash) -> str:
    home, problem = _opened(env)
    parts = [flash_html(flash), _readonly(env)]
    if home is None:
        parts.append(_problem(problem))
        return layout("Jobs", "/jobs", "".join(parts))
    zone = home.config.zone
    jobs = [(m, j) for m in home.modules.values() for j in m.jobs]
    states = {j.full_id: jobstate.get_state(home.path, j.full_id) for _, j in jobs}
    try:
        health = {h.job: h for h in status.job_health(home.path, states, env.now)}
    except Exception:
        health = {}
    specs: dict = {}
    sched_problem = None
    try:
        specs = scheduler.load_schedule(home.path, {j.full_id: j.schedule for _, j in jobs})
    except MidstoryError as exc:
        sched_problem = str(exc)
    if sched_problem:
        parts.append(_problem(sched_problem))
    if not jobs:
        parts.append('<p class="muted">No module has a job yet.</p>')
    for m, j in jobs:
        state = states[j.full_id]
        spec = specs.get(j.full_id)
        nxt_at = None
        if sched_problem:
            when, nxt = "unknown", "unknown"
        elif spec is None:
            when, nxt = "switched off", "never"
        else:
            from midstory.cli import background

            when = background._read_override(home.path, j.full_id) or j.schedule
            try:
                nxt_at = scheduler.next_slot(spec, env.now, zone).astimezone(ZoneInfo(zone))
                now_home = env.now.astimezone(ZoneInfo(zone))
                differs = env.now.astimezone().utcoffset() != now_home.utcoffset()
                when, nxt = schedule_words(when, nxt_at, now_home, zone if differs else "")
            except Exception:
                nxt = "unknown"
        h = health.get(j.full_id)
        last = "not yet" if h is None or h.never_run else f"{h.last_status or '-'} ({_local_time(env, h.last_run, zone)})"
        buttons = "".join(
            _form(env, "/jobs/state", f'<input type="hidden" name="job" value="{esc(j.full_id)}">'
                  + _button(label, name="state", value=value, cls="recommended" if value == "ask" else ""))
            for value, label in JOB_STATES
            if value != state  # the "State:" line says where the job is; no button for it
        )
        parts.append(
            f'<section class="card"><h3>{esc(m.name)}, {esc(j.id)}</h3>'
            f"<p>State: <strong>{esc(_state_words(state))}</strong></p>"
            f'<p class="muted">Runs {esc(when)}. Next: {esc(nxt)}. Last result: {esc(last)}.</p>'
            f'<div class="btns state-btns">{buttons}</div></section>'
        )
    parts.append('<p class="muted">A state button raises a question. Nothing changes until you answer it on the Waiting page.</p>')
    return layout("Jobs", "/jobs", "".join(parts))


def _state_words(state: str) -> str:
    return {"shadow": "shadow (it proposes, changes nothing)", "ask": "asks before each change", "live": "files its changes"}.get(state, state)


def act_job_state(env: Env, form: dict) -> tuple[str, str, str]:
    state = _field(form, "state")
    if state not in jobstate.STATES:
        raise Refused("A job's state must be shadow, ask or live.")
    home, problem = _opened(env)
    if home is None:
        return "/jobs", "error", problem
    setup_actions.request_job_state(home, _field(form, "job"), state, env.now)
    return "/", "ok", "A question is waiting below. Answer it to move the job; until then nothing has changed."


ACTIONS: dict[str, Callable[[Env, dict], tuple[str, str, str]]] = {
    "/setup/timers/install": act_timers_install,
    "/setup/timers/remove": act_timers_remove,
    "/setup/demo": act_demo,
    "/setup/claude-check": act_claude_check,
    "/sources/calendar/add": act_calendar_add,
    "/sources/calendar/refresh": act_calendar_refresh,
    "/sources/calendar/remove": act_calendar_remove,
    "/sources/transcripts/set": act_transcripts_set,
    "/sources/transcripts/sync": act_transcripts_sync,
    "/sources/audio/set": act_audio_set,
    "/sources/audio/run": act_audio_run,
    "/sources/voice/set": act_voice_set,
    "/sources/notify/set": act_notify_set,
    "/sources/notify/remove": act_notify_remove,
    "/privacy/save": act_privacy_save,
    "/jobs/state": act_job_state,
}

PAGES: dict[str, Callable[[Env, object], str]] = {
    "/setup": setup_page,
    "/sources": sources_page,
    "/privacy": privacy_page,
    "/jobs": jobs_page,
}


def secrets_in_play(home: Path) -> list[str]:
    """Every private link Midstory holds, so a message about one can be scrubbed before it reaches a page."""
    found: list[str] = []
    try:
        found += feed_secrets.read_calendar_urls(home)
    except Exception:
        pass
    try:
        url = notify.read_topic_url(home)
        if url:
            found.append(url)
    except Exception:
        pass
    return found


def scrub(text: str, secrets_list: list[str]) -> str:
    """Remove any private link (and its address without the scheme) from a message."""
    for s in sorted({x for x in secrets_list if x}, key=len, reverse=True):
        for form in {s, s.split("://", 1)[-1], s.replace("webcal://", "https://", 1)}:
            if len(form) >= 6:
                text = text.replace(form, "[private link]")
    return text
