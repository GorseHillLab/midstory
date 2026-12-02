"""Phone notifications through ntfy. The topic address is a secret: it lives in `secrets/ntfy.url` in the home (mode 600),
and is never printed, logged or put in an error message."""

from __future__ import annotations

import os
import stat
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import urlsplit

from midstory.errors import MidstoryError
from midstory.status import Alert

RELATIVE = "secrets/ntfy.url"


class NotifyError(MidstoryError):
    """A notification could not be set up or sent. The message never contains the topic address."""


def _file(home: Path) -> Path:
    return Path(home) / "secrets" / "ntfy.url"


def _check_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url) if url and not any(c.isspace() for c in url) else None
    if parts is None or parts.scheme != "https" or not parts.netloc:
        raise NotifyError("The ntfy topic address must be one address starting with https://.")
    return url


def read_topic_url(home: Path) -> str | None:
    """The saved topic address, or None if none is saved. A file others can read, or a link, is refused."""
    path = _file(home)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise NotifyError(f"{RELATIVE} must be a plain file, not a link or a folder; replace it with a regular file.")
    if info.st_mode & 0o077:
        raise NotifyError(f"{RELATIVE} can be read by other users; run: chmod 600 {RELATIVE} (inside your Midstory home).")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(10_000)
    except OSError:
        raise NotifyError(f"{RELATIVE} could not be opened; check that it is a plain file you own.") from None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return None
    try:
        return _check_url(lines[0])
    except NotifyError:
        raise NotifyError(f"{RELATIVE} must hold one address starting with https://.") from None


def save_topic_url(home: Path, url: str) -> None:
    """Save the topic address, creating `secrets/` (700) and the file (600). Replaces any earlier address."""
    url = _check_url(url)
    folder = Path(home) / "secrets"
    if not folder.exists():
        folder.mkdir(parents=True)
        os.chmod(folder, 0o700)
    path = _file(home)
    if os.path.lexists(path):
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise NotifyError(f"{RELATIVE} must be a plain file, not a link; replace it with a regular file.")
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(url + "\n")
        handle.flush()
        os.fsync(handle.fileno())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # never follow a redirect off the saved address
        return None


def post_url(url: str, title: str, body: str, priority: str, click: str | None = None) -> None:
    """POST one message to an ntfy topic. Raises NotifyError with a plain sentence that never holds the address."""
    headers = {
        "Title": title.encode("utf-8", "replace").decode("latin-1", "replace"),
        "Priority": priority,
        "Content-Type": "text/plain; charset=utf-8",
        "User-Agent": "midstory-notify",
    }
    if click:
        headers["Click"] = click  # what the phone opens when the push is tapped
    request = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=15) as response:
            if not 200 <= response.status < 300:
                raise NotifyError(f"The notification service answered with code {response.status}.")
    except NotifyError:
        raise
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"The notification service refused the message (code {exc.code}).") from None
    except Exception:
        raise NotifyError("The notification service could not be reached.") from None


def _oneline(text: str, limit: int) -> str:
    return " ".join(str(text).split())[:limit]


PRIVATE_TITLE = "Midstory"
LOOK = "Midstory needs a look"


def questions_text(count: int) -> str:
    return f"{max(count, 1)} question{'s' if count > 1 else ''} waiting"


def private_messages(alerts: Iterable[Alert]) -> list[tuple[str, str]]:
    """What a private push may say: (text, priority) pairs, from nothing but each alert's kind and the question count.
    Questions become "N questions waiting"; anything else "Midstory needs a look". Repeats are folded into one push."""
    alerts = list(alerts)
    out: list[tuple[str, str]] = []
    asks = [a for a in alerts if a.kind == "needs_you"]
    if asks:
        out.append((questions_text(max(a.count for a in asks)), "default"))
    rest = [a for a in alerts if a.kind != "needs_you"]
    if rest:
        out.append((LOOK, "high" if any(a.kind == "critical" for a in rest) else "default"))
    return out


APP_LINK = "midstory://"


def app_link(ask_id: str | None = None) -> str:
    """The tap target for the iPhone app: `midstory://asks/<id>`, or `midstory://` (the waiting list) with no valid id. It holds
    an ask id at most, never a host name or a secret."""
    from midstory.ids import is_id

    return f"{APP_LINK}asks/{ask_id}" if ask_id and is_id(ask_id) else APP_LINK


def send_alerts(
    home: Path,
    alerts: Iterable[Alert],
    *,
    post: Callable[..., None] = post_url,
    private: bool = False,
    click: str | None = None,
    app_links: bool = False,
    ask_id: str | None = None,
) -> list[str]:
    """Send each alert to the saved ntfy topic; `critical` goes with priority high. Returns plain sentences for failures.

    `post(url, title, body, priority)` does the sending (with `click=` as a fifth argument when `click` is given). No saved
    topic means nothing is sent and nothing is reported. A failure on one alert does not stop the others.

    When `private`, no alert's own title or text is sent: only "N questions waiting" or "Midstory needs a look", and the
    tap opens `click` (the Lookout's front page).

    `app_links` (set only when an iPhone app is paired) adds the app's own link to each message: `midstory://` in private mode,
    and otherwise `midstory://asks/<ask_id>` on a "questions waiting" alert (`midstory://` if there is no id) and `midstory://`
    on the rest. An explicit `click` wins. No link ever holds a host name.
    """
    alerts = list(alerts)
    try:
        url = read_topic_url(home)
    except NotifyError as exc:
        return [str(exc)]
    if url is None or not alerts:
        return []
    problems: list[str] = []
    def extra_for(alert: Alert | None) -> dict[str, str]:
        if click:
            return {"click": click}
        if not app_links:
            return {}
        asks_link = alert is not None and alert.kind == "needs_you" and not private
        return {"click": app_link(ask_id) if asks_link else APP_LINK}

    if private:
        for text, priority in private_messages(alerts):
            try:
                post(url, PRIVATE_TITLE, text, priority, **extra_for(None))
            except Exception as exc:
                reason = str(exc) if isinstance(exc, NotifyError) else "the notification could not be sent"
                problems.append(f"A notification (\"{text}\") was not sent: {reason.replace(url, 'the saved address').rstrip('.')}.")
        return problems
    for alert in alerts:
        priority = "high" if alert.kind == "critical" else "default"
        try:
            post(url, _oneline(alert.title, 200), str(alert.body)[:4000], priority, **extra_for(alert))
        except Exception as exc:
            reason = str(exc) if isinstance(exc, NotifyError) else "the notification could not be sent"
            reason = reason.replace(url, "the saved address")
            problems.append(f"A notification (\"{_oneline(alert.title, 60)}\") was not sent: {reason.rstrip('.')}.")
    return problems
