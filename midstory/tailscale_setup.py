"""`midstory lookout tailscale`: put the Lookout on the person's own tailnet in one step.

It finds the Tailscale command, reads the Mac's `.ts.net` name, runs `tailscale serve --bg <port>` (tailnet only) and adds the
name to `allowed_hosts` under `[lookout]` in `config.toml`. It never runs `funnel` (that would publish the Lookout on the open
internet) and never changes a serve setup that is not the Lookout's own. Every call to Tailscale goes through one injectable
runner with a timeout, so tests use a fake and never touch the real command or the network.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from midstory import config as config_mod
from midstory.errors import MidstoryError
from midstory.storage.fsio import write_atomic

MAC_TAILSCALE = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
STATUS_TIMEOUT = 10.0
SERVE_TIMEOUT = 30.0
ENABLE_HOST = "login.tailscale.com"
_ALLOWED_SUBCOMMANDS = ("status", "serve")  # nothing else is ever built; `funnel` in particular is not

STATUSES = ("ok", "funnel_on", "not_installed", "not_signed_in", "no_name", "port_in_use", "needs_enabling", "failed", "config_failed")


@dataclass
class Run:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


Runner = Callable[[list, float], Run]


def real_runner(argv: list, timeout: float) -> Run:
    """Run a command with a timeout. On a timeout the process is killed and what it printed so far is kept."""
    def text(value) -> str:
        return value.decode("utf-8", "replace") if isinstance(value, bytes) else (value or "")
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        return Run(-1, text(e.stdout), text(e.stderr), timed_out=True)
    except OSError as e:
        return Run(-1, "", str(e))
    return Run(p.returncode, text(p.stdout), text(p.stderr))


@dataclass
class Result:
    status: str
    message: str
    host: str = ""
    base: str = ""
    link: str = ""
    would: list = field(default_factory=list)  # --dry-run: what it would run and change

    def as_json(self) -> dict:
        out: dict = {"status": self.status, "message": self.message}
        for key in ("host", "base", "link"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        if self.would:
            out["would"] = self.would
        return out


def find_tailscale(which=shutil.which, exists=lambda p: Path(p).is_file(), platform: str = sys.platform) -> Optional[str]:
    found = which("tailscale")
    if found:
        return found
    if platform == "darwin" and exists(MAC_TAILSCALE):
        return MAC_TAILSCALE
    return None


def build_command(tool: str, *args: str) -> list:
    """The only way a Tailscale command is made here. Only `status` and `serve` are allowed, and `funnel` is refused anywhere."""
    if not args or args[0] not in _ALLOWED_SUBCOMMANDS or any("funnel" in a.lower() for a in args):
        raise MidstoryError("Midstory only reads Tailscale's status and sets up Tailscale serve; it never makes anything public.")
    return [tool, *args]


def enable_link(output: str) -> str:
    """The `https://login.tailscale.com/...` link in Tailscale's output, or "" (no other address is ever returned)."""
    for match in re.findall(r"https://[^\s\"'<>]+", output):
        url = match.rstrip(".,;)")
        if not all(" " < c <= "~" for c in url):  # printable ASCII only: no control characters
            continue
        try:
            parts = urlparse(url)
            plain = parts.scheme == "https" and parts.hostname == ENABLE_HOST and parts.username is None and parts.port is None
        except ValueError:  # an address urlparse can't read (a bad port, a broken bracket): not a link
            continue
        if plain:
            return url
    return ""


def _json(run: Run):
    try:
        return json.loads(run.stdout)
    except ValueError:
        return None


def _name(status: dict) -> str:
    me = status.get("Self") if isinstance(status, dict) else None
    dns = me.get("DNSName", "") if isinstance(me, dict) else ""
    return dns.rstrip(".") if isinstance(dns, str) else ""


def _is_tailnet_name(name: str) -> bool:
    return name.endswith(".ts.net") and len(name) > len(".ts.net") and not any(c.isspace() or c in "/:@" for c in name)


FUNNEL_MESSAGE = ("Tailscale Funnel is on for this Mac, which puts it on the public internet. Midstory won't add the Lookout "
                  "while Funnel is on and changed nothing. Turn Funnel off in Tailscale, then try again.")


def _valid_site_key(key: object) -> bool:
    """A `Web` key is `host:port` with a port from 1 to 65535."""
    if not isinstance(key, str) or ":" not in key:
        return False
    host, _, port = key.rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return bool(host) and "[" not in host and "]" not in host and port.isdigit() and port.isascii() and 0 < int(port) < 65536


def serve_state(serve: object, name: str, port: int) -> str:
    """"empty" (nothing on HTTPS 443), "ours" (443 already proxies to the Lookout's port), "other", "funnel_on" (Funnel is on for
    anything) or "failed" (a shape that can't be read)."""
    if not isinstance(serve, dict):
        return "failed"
    funnel = serve.get("AllowFunnel")
    if funnel:  # first, before anything else: Funnel on means the open internet
        if not isinstance(funnel, dict):
            return "failed"
        if any(funnel.values()):
            return "funnel_on"
    tcp, web, fg = serve.get("TCP"), serve.get("Web"), serve.get("Foreground")
    if (tcp is not None and not isinstance(tcp, dict)) or (web is not None and not isinstance(web, dict)):
        return "failed"
    tcp, web = tcp or {}, web or {}
    if fg:  # a `tailscale serve` running in a terminal: can't tell what it holds, so it counts as someone else's
        return "other"
    if any(not _valid_site_key(k) for k in web):
        return "failed"
    on_443 = ("443" in tcp) or any(k.endswith(":443") for k in web)
    if not on_443:
        return "empty"
    entry = tcp.get("443")
    if "443" in tcp and not isinstance(entry, dict):
        return "failed"
    wanted = {f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port}/", f"http://localhost:{port}", f"http://localhost:{port}/"}
    site = web.get(f"{name}:443")
    handlers = site.get("Handlers") if isinstance(site, dict) else None
    if (isinstance(entry, dict) and entry.get("HTTPS") and len([k for k in web if k.endswith(":443")]) == 1
            and isinstance(handlers, dict) and list(handlers) == ["/"]
            and isinstance(handlers["/"], dict) and handlers["/"].get("Proxy") in wanted):
        return "ours"
    return "other"


def _read_serve_status(run: Run) -> object:
    """The parsed `serve status --json` text: {} for blank, `null` or `{}`; None when it isn't JSON."""
    text = run.stdout.strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return {} if data is None else data


def _add_host_text(raw: str, name: str) -> str:
    """`config.toml` text with `name` in `allowed_hosts` under `[lookout]`; everything else byte for byte."""
    lines = raw.splitlines(keepends=True)
    quoted = json.dumps(name)
    header = re.compile(r"^[ \t]*\[lookout\][ \t]*(#.*)?$")
    any_table = re.compile(r"^[ \t]*\[")
    start = next((i for i, l in enumerate(lines) if header.match(l.rstrip("\r\n"))), None)
    if start is None:
        sep = "" if not raw or raw.endswith("\n") else "\n"
        gap = "\n" if raw.strip() else ""
        return raw + sep + gap + f"[lookout]\nallowed_hosts = [{quoted}]\n"
    end = next((i for i in range(start + 1, len(lines)) if any_table.match(lines[i])), len(lines))
    for i in range(start + 1, end):
        m = re.match(r"^([ \t]*allowed_hosts[ \t]*=[ \t]*)\[", lines[i])
        if not m:
            continue
        # The new name goes first: pairing uses the first entry (a renamed Mac keeps its old name in the list).
        line, rest = lines[i], lines[i][m.end():]
        if "]" in rest:  # the whole list is on this line
            close = line.index("]", m.end())  # a host name never holds "]"
            inner = line[m.end():close].strip()
            lines[i] = line[:m.end()] + quoted + (", " if inner else "") + line[m.end():].lstrip(" \t")
            return "".join(lines)
        if any(lines[j].strip().startswith("]") for j in range(i + 1, end)):  # a list over several lines
            if rest.strip() and not rest.strip().startswith("#"):  # an entry on the opening line
                lines[i] = line[:m.end()] + quoted + ", " + rest.lstrip(" \t")
            else:
                eol = "\r\n" if line.endswith("\r\n") else "\n"
                lines.insert(i + 1, f"  {quoted},{eol}")
            return "".join(lines)
        raise MidstoryError("allowed_hosts in config.toml has a shape Midstory can't edit safely.")
    eol = "\r\n" if lines[start].endswith("\r\n") else "\n"
    if not lines[start].endswith("\n"):
        lines[start] += "\n"
    lines.insert(start + 1, f"allowed_hosts = [{quoted}]{eol}")
    return "".join(lines)


def prepare_allowed_host(home: Path, name: str) -> Optional[str]:
    """The new `config.toml` text with `name` in `allowed_hosts` under `[lookout]`, or None when it is already there. The text is
    parsed by the real config loader first; if it doesn't hold the name, this raises and nothing is to be written."""
    path = Path(home) / "config.toml"
    try:
        raw = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        raw = ""
    if name in config_mod.load(Path(home)).lookout_allowed_hosts:
        return None
    new = _add_host_text(raw, name)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:  # check the result in a scratch copy first
        (Path(tmp) / "config.toml").write_bytes(new.encode("utf-8"))
        try:
            hosts = list(config_mod.load(Path(tmp)).lookout_allowed_hosts)
            ok = bool(hosts) and hosts[0] == name
        except MidstoryError:
            ok = False
    if not ok:
        raise MidstoryError(f'Midstory could not edit config.toml safely. Add "{name}" to allowed_hosts under [lookout] yourself.')
    return new


def write_allowed_host(home: Path, new: str) -> None:
    path = Path(home) / "config.toml"
    write_atomic(path, new.encode("utf-8"), 0o600 if not path.exists() else (path.stat().st_mode & 0o777))


def add_allowed_host(home: Path, name: str) -> bool:
    """Put `name` in `allowed_hosts` under `[lookout]` in the home's `config.toml`. True when the file changed."""
    new = prepare_allowed_host(home, name)
    if new is None:
        return False
    write_allowed_host(home, new)
    return True


def setup(
    home: Path, port: int, *, run: Runner = real_runner, find: Callable[[], Optional[str]] = find_tailscale,
    restart: Optional[Callable[[], bool]] = None, dry_run: bool = False,
) -> Result:
    """The steps, in order, stopping at the first thing that isn't right. `restart()` restarts the Lookout service if one is
    installed and says whether it did. Nothing is changed when `dry_run`."""
    tool = find()
    if not tool:
        return Result("not_installed", "Tailscale isn't installed on this Mac. Install Tailscale on this Mac and on your phone, "
                      "and sign in to the same account on both.")
    st = run(build_command(tool, "status", "--json"), STATUS_TIMEOUT)
    status = _json(st) if not st.timed_out and st.returncode == 0 else None
    if not isinstance(status, dict) or status.get("BackendState") not in (None, "Running"):
        return Result("not_signed_in", "Tailscale isn't running or isn't signed in on this Mac. Open Tailscale, sign in, "
                      "and run this again.")
    name = _name(status)
    if not _is_tailnet_name(name):
        return Result("no_name", "This Mac has no Tailscale name ending in .ts.net. Turn on MagicDNS in your Tailscale "
                      "account's DNS settings, then run this again.")
    base = f"https://{name}"
    sv = run(build_command(tool, "serve", "status", "--json"), STATUS_TIMEOUT)
    if sv.timed_out or sv.returncode != 0:
        return Result("failed", "Midstory could not read Tailscale's serve settings, so it changed nothing. Check that Tailscale "
                      "is running, then run this again.", host=name)
    served = _read_serve_status(sv)
    state = serve_state(served, name, port) if served is not None else "failed"
    if state == "funnel_on":
        return Result("funnel_on", FUNNEL_MESSAGE, host=name)
    if state == "failed":
        return Result("failed", "Midstory could not understand Tailscale's serve settings, so it changed nothing.", host=name)
    if state == "other":
        return Result("port_in_use", "Tailscale already serves something else on HTTPS port 443 on this Mac. Midstory changed "
                      "nothing. Turn the other serve off first, or set the Lookout up by hand as the phone guide describes.", host=name)
    serve_cmd = build_command(tool, "serve", "--bg", str(port))
    if dry_run:
        would = []
        if state == "empty":
            would.append("run: " + " ".join(serve_cmd))
        would.append(f"add {name} to allowed_hosts under [lookout] in config.toml (if it isn't there)")
        would.append("restart the Lookout service (if one is installed)")
        return Result("ok", "Dry run: nothing was changed.", host=name, base=base, would=would)
    try:  # build and check the new config before anything is run, so a bad edit leaves Tailscale alone
        new_config = prepare_allowed_host(home, name)
    except MidstoryError as e:
        return Result("config_failed", str(e), host=name)
    if state == "empty":
        r = run(serve_cmd, SERVE_TIMEOUT)
        link = enable_link(r.stdout + "\n" + r.stderr)
        if link and (r.timed_out or r.returncode != 0 or "enable" in (r.stdout + r.stderr).lower()):
            return Result("needs_enabling", "Tailscale needs HTTPS (or Serve) turned on for your tailnet first. Open the "
                          "link, press the button there, then run this again.", host=name, link=link)
        if r.timed_out:
            return Result("failed", "Tailscale didn't answer in time. Check that it is running, then run this again.", host=name)
        if r.returncode != 0:
            detail = " ".join((r.stderr or r.stdout).split())[:200]
            return Result("failed", "Tailscale could not set up serve" + (f": {detail}" if detail else ".") , host=name)
    try:  # read config.toml again: serve can take half a minute, and an edit made meanwhile must not be lost
        new_config = prepare_allowed_host(home, name)
        if new_config is not None:
            write_allowed_host(home, new_config)
    except (MidstoryError, OSError):
        return Result("config_failed", f"Tailscale now serves the Lookout, but Midstory could not add {name} to allowed_hosts "
                      "in config.toml. Run this again, or add it under [lookout] yourself.", host=name)
    restarted = False
    if restart is not None:
        try:
            restarted = bool(restart())
        except MidstoryError as e:
            return Result("failed", f"The name is saved, but the Lookout did not restart ({e}). Restart it with: midstory schedule restart",
                          host=name)
    message = "Your phone can now pair: open Pair a phone in the Mac app, or run `midstory lookout pair`."
    try:
        hosts = list(config_mod.load(Path(home)).lookout_allowed_hosts)
    except MidstoryError:
        hosts = [name]
    if hosts and hosts[0] != name:  # it was already in the list, but not first: pairing would use the other name
        message = (f"Tailscale serves the Lookout, but pairing uses the first name in allowed_hosts, {hosts[0]}. Move {name} "
                   "to the front of allowed_hosts under [lookout] in config.toml, then pair.")
    if not restarted:
        message += " If you started the Lookout by hand, restart it so it picks up the new name."
    return Result("ok", message, host=name, base=base)
