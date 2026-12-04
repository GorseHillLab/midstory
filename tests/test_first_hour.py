"""One test that walks `docs/first-hour.md` from the first command to the offer after a clean week.

It drives `midstory.cli.main` the way a person would, in temporary folders, with a fake `claude` on PATH that replays the demo's
recorded answers as stream-json (so the real ClaudeAdapter path runs), no network and no real timers. Invented data only.
"""

import http.client
import io
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from midstory import homegit
from midstory.agents import CLAUDE_FLAGS, ClaudeAdapter
from midstory.cli import background, main
from midstory.cli import setup as setup_cli
from midstory.cli.common import open_home
from midstory.lookout import server as lookout_server
from midstory.runner import run_job

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"

# The first words of each job's prompt, and the job whose recorded answer it gets.
RECORDED = {
    "turn each meeting transcript": "meeting-notes.daily",
    "write today's short brief": "morning-brief.daily",
    "keep one list of commitments": "commitments.daily",
    "once a week, tell the person": "commitments.weekly",
}

pytestmark = pytest.mark.skipif(homegit.git_path() is None, reason="git is not installed")


def write_fake_claude(bindir: Path) -> None:
    """`--version`, `--help` with every flag, and `-p` runs that replay demo/recorded/<job>.json as a successful stream."""
    help_text = "Usage: claude [options]\n" + "\n".join(f"  {f}  something" for f in CLAUDE_FLAGS)
    files = {k: str(DEMO / "recorded" / (v + ".json")) for k, v in RECORDED.items()}
    script = bindir / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if '--version' in sys.argv: print('9.9.9 (Fake)'); sys.exit(0)\n"
        f"if '--help' in sys.argv: print({help_text!r}); sys.exit(0)\n"
        "prompt = sys.stdin.read()\n"
        f"recorded = {files!r}\n"
        "for marker, path in recorded.items():\n"
        "    if marker in prompt:\n"
        "        answer = json.load(open(path))\n"
        "        break\n"
        "else:\n"
        "    sys.exit(3)\n"
        "print(json.dumps({'type': 'system', 'subtype': 'init'}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'structured_output': answer,"
        " 'total_cost_usd': 0.01}))\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def snapshot(notes: Path) -> dict:
    return {p.relative_to(notes).as_posix(): (None if p.is_dir() else p.read_bytes())
            for p in sorted(notes.rglob("*")) if p.name != ".midstory-writer"}


class Browser:
    """A very small browser on 127.0.0.1 that keeps one cookie."""

    def __init__(self, port: int):
        self.port, self.cookie = port, None

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        data = None
        if body is not None:
            data = urllib.parse.urlencode(body)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = f"http://127.0.0.1:{self.port}"
        conn.request(method, path, body=data, headers=headers)
        r = conn.getresponse()
        out = (r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"))
        conn.close()
        return out

    def card(self, title_start: str) -> str:
        """The card on the Waiting page whose title starts with `title_start` (the page shows one at a time)."""
        n, total = 1, 1
        while n <= total:
            _, _, page = self.request("GET", f"/?n={n}")
            for card in re.findall(r'<div class="wmain">.*?</main>', page, re.S):
                if f"<h2>{title_start}" in card:
                    return card
            found = re.search(r"Waiting on you, \d+ of (\d+)", page)
            total = int(found.group(1)) if found else 0
            n += 1
        raise AssertionError(f"no card starting {title_start!r}")

    def answer(self, title_start: str, option: str) -> str:
        """Press `option` on that card, as a person would. Returns the card as it was."""
        card = self.card(title_start)
        ask_id = re.search(r'action="/asks/([0-9a-z-]+)/answer"', card).group(1)
        fields = dict(re.findall(r'name="(token|nonce)" value="([^"]*)"', card))
        assert f'name="option" value="{option}"' in card
        status, _, _ = self.request("POST", f"/asks/{ask_id}/answer", body={**fields, "option": option})
        assert status == 303
        return card


@pytest.fixture
def world(tmp_path, monkeypatch):
    user = tmp_path / "user-home"
    user.mkdir()
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "git").symlink_to(homegit.git_path())
    write_fake_claude(bindir)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    midhome = tmp_path / "midstory-home"
    for k, v in (("HOME", user), ("MIDSTORY_HOME", midhome), ("GIT_CONFIG_GLOBAL", gitconfig), ("GIT_CONFIG_NOSYSTEM", "1"),
                 ("PATH", bindir), ("TZ", "UTC")):
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    notes = tmp_path / "Notes"
    shutil.copytree(DEMO / "notes", notes)
    return type("World", (), {"tmp": tmp_path, "home": midhome, "notes": notes, "bin": bindir})


def test_the_first_hour(world, capsys, monkeypatch):
    def run(*argv, stdin=None):
        if stdin is not None:
            monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = main([str(a) for a in argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    original = snapshot(world.notes)

    # ---- 1. Install and make your home
    code, out, err = run("init", world.home, "--vault", world.notes)
    assert code == 0 and err == ""
    assert "midstory doctor" in out and "midstory demo" in out and "midstory schedule install" in out
    assert "may leave" in out
    assert snapshot(world.notes) == original  # "Nothing in ~/Notes changes"

    # ---- 2. doctor: with only notes (no timers yet) it exits 0
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: ["The ticker for this home is not loaded; run `midstory schedule install` to fix it."])
    code, out, err = run("doctor")
    assert code == 0, out + err
    assert "PROBLEM:" not in out and re.search(r"ok: Claude Code .*is installed", out)
    assert "note: The timers aren't installed yet" in out and "note: The Meeting notes module is waiting for you" in out

    # ---- 3. the demo (recorded answers, no model call)
    code, out, err = run("demo", "--yes")
    assert code == 0, out + err
    assert "back exactly as they were" in out
    assert snapshot(world.notes) == original

    # ---- 4. allow the modules
    code, out, err = run("ask")
    assert code == 0
    shorts = re.findall(r"\[([0-9a-z]{6})\] .*?\(question\)", out)
    assert shorts, out
    for short in shorts:
        block = out.split(f"[{short}]")[1].split("\n   answer with")[0]
        assert "- allow:" in block, block
        code, out2, err = run("ask", "answer", short, "allow")
        assert code == 0 and "Answered" in out2, err
    code, out, err = run("ask")
    assert "Nothing is waiting on you." in out

    # ---- 5. calendar
    link = "https://calendar.example.com/private/abc123secret/basic.ics"
    code, out, err = run("calendar", "add", stdin=link + "\n")
    assert code == 0 and "Saved. You now have 1 calendar link" in out and "abc123secret" not in out
    assert (world.home / "secrets" / "calendar.urls").stat().st_mode & 0o077 == 0
    # `calendar refresh` fetches https links only and a test never uses the network, so put the demo's day file where the
    # refresh would have written it, and stop the timer's refresh from fetching.
    shutil.copytree(DEMO / "feeds" / "calendar", world.home / "feeds" / "calendar", dirs_exist_ok=True)
    monkeypatch.setattr(background.calendar_feed, "refresh", lambda home, now=None, **k: [])

    # ---- 6. transcripts
    code, out, err = run("transcripts", "folder", DEMO / "feeds" / "transcripts")
    assert code == 0 and "transcripts folder is set" in out
    code, out, err = run("transcripts", "sync")
    assert code == 0 and "2 new" in out, out

    # ---- 7. timers (the operating system is faked)
    installed = []
    monkeypatch.setattr(background.scheduler, "resolve_backend", lambda *a, **k: "launchd")
    monkeypatch.setattr(background.scheduler, "install", lambda backend, **k: installed.append(backend) or ["timer-file"])
    code, out, err = run("schedule", "install")
    assert code == 0 and "runs `midstory tick` every minute" in out and len(installed) == 1
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: [])
    code, out, err = run("doctor")
    assert code == 0 and "ok: The timers (launchd) are installed and current." in out
    code, out, err = run("schedule", "show")
    assert code == 0
    assert "meeting-notes.daily: 07:15; next" in out and "morning-brief.daily" in out
    code, out, err = run("status")
    assert code == 0

    # ---- 8. the Lookout: start it on port 0, pair through the link and the button
    started = []
    real_make = lookout_server.make_server
    monkeypatch.setattr(lookout_server, "make_server", lambda *a, **k: started.append(real_make(*a, **k)) or started[-1])
    thread = threading.Thread(target=lambda: main(["lookout", "--port", "0"]), daemon=True)
    thread.start()
    for _ in range(100):
        if started:
            break
        time.sleep(0.05)
    assert started
    server = started[0]
    try:
        out = ""
        for _ in range(100):
            out += capsys.readouterr().out
            if "/pair/" in out:
                break
            time.sleep(0.05)
        assert "Only paired devices can use it." in out
        pair_path = "/pair/" + out.split("/pair/")[1].split()[0]
        browser = Browser(server.server_port)
        assert browser.request("GET", "/")[0] == 401  # not paired yet
        status, _, page = browser.request("GET", pair_path)
        assert status == 200 and "Pair this device" in page
        status, headers, _ = browser.request("POST", pair_path, body={})
        assert status == 303
        browser.cookie = headers["Set-Cookie"].split(";")[0]
        status, _, page = browser.request("GET", "/")
        assert status == 200 and "Waiting" in page

        # ---- 9. let meeting notes act (live), and run it
        code, out, err = run("ask", "live", "meeting-notes.daily")
        assert code == 0 and "A question is waiting" in out
        browser.answer("Move Meeting notes daily to live?", "yes")
        before = snapshot(world.notes)
        code, out, err = run("run", "meeting-notes.daily")
        assert code == 0, out + err
        assert "The changes were made. Undo them with: midstory undo" in out
        after = snapshot(world.notes)
        assert after != before and "Meetings/2026-12-01 Budget review.md" in after

        # ---- 10. undo puts everything back exactly
        code, out, err = run("undo")
        assert code == 0 and "Undone:" in out
        assert snapshot(world.notes) == before

        # ---- 11. a clean week in shadow, then the offer
        code, out, err = run("ask", "shadow", "meeting-notes.daily")
        assert code == 0
        browser.answer("Move Meeting notes daily to shadow?", "yes")
        t0 = datetime.now(timezone.utc).replace(hour=8, minute=0, second=0, microsecond=0)
        adapter = ClaudeAdapter(notes_root=world.notes, home=world.home)
        home = open_home(world.home)
        for full_id in ("meeting-notes.daily", "morning-brief.daily"):
            for day in range(1, 7):
                rec = run_job(world.home, full_id, modules=home.modules, adapter=adapter, now=t0 + timedelta(days=day))
                assert rec.status == "ok", (full_id, day, rec.reason)
        assert snapshot(world.notes) == before  # shadow changed nothing

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                when = t0 + timedelta(days=8)
                return when.astimezone(tz) if tz else when

        monkeypatch.setattr(background, "datetime", Later)
        code, out, err = run("tick")
        assert code == 0
        monkeypatch.setattr(background, "datetime", datetime)  # the clock is real again for everything else
        code, out, err = run("ask")
        assert "has run cleanly for a week. Let it file its changes?" in out, out
        assert "Meeting notes has run cleanly for a week" in out and "Morning brief has run cleanly for a week" in out
        assert re.search(r"It would have made \d+ changes? to your notes\.", out)

        # ---- 9 again. Answer the offer "ask me before each change": now each proposal becomes a question on the Lookout
        card = browser.card("Meeting notes has run cleanly")
        assert "Nothing was changed, because new jobs only propose at first." in card
        browser.answer("Meeting notes has run cleanly", "ask")
        code, out, err = run("run", "meeting-notes.daily")
        assert code == 0, out + err
        assert "State: ask. Proposed 7 changes." in out and "A question is waiting for you" in out
        assert snapshot(world.notes) == before  # nothing is applied until you say yes
        card = browser.card("File 7 changes from Meeting notes?")
        assert "See the changes (7)" in card and "Budget review" in card
        browser.answer("File 7 changes from Meeting notes?", "yes")
        after = snapshot(world.notes)
        assert after != before and "Meetings/2026-12-01 Budget review.md" in after
        assert "Changes" in browser.request("GET", "/changes")[2]

        # ---- 10 again. Undo from the command line puts them back exactly
        code, out, err = run("undo")
        assert code == 0 and "Undone:" in out
        assert snapshot(world.notes) == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
