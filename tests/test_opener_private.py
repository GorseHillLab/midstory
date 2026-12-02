"""The browser opener never gets the one-time link on its command line (other users can read the process list)."""

import html
import stat
from pathlib import Path

from midstory.cli import background as bg

URL = "http://127.0.0.1:8123/pair/Zq9-example-code"


def _capture(monkeypatch, returncode=0):
    seen = []

    def fake_run(cmd, **kw):
        page = Path(cmd[-1])
        seen.append({
            "cmd": list(cmd),
            "page": page,
            "text": page.read_text(encoding="utf-8"),
            "file_mode": stat.S_IMODE(page.stat().st_mode),
            "dir_mode": stat.S_IMODE(page.parent.stat().st_mode),
        })
        return type("R", (), {"returncode": returncode})()

    monkeypatch.setattr(bg.subprocess, "run", fake_run)
    return seen


def test_the_opener_never_gets_the_one_time_link_on_its_command_line(monkeypatch):
    seen = _capture(monkeypatch)
    assert bg._open_in_browser(URL) is True
    got = seen[0]
    assert not any("example-code" in part or "127.0.0.1" in part or "8123" in part for part in got["cmd"])
    assert html.escape(URL) in got["text"]
    assert got["file_mode"] == 0o600 and got["dir_mode"] == 0o700
    assert "example-code" not in str(got["page"])
    bg._forget_launch_pages()
    assert not got["page"].exists()


def test_the_launch_page_is_removed_when_the_opener_fails(monkeypatch):
    seen = _capture(monkeypatch, returncode=1)
    assert bg._open_in_browser(URL) is False
    assert not seen[0]["page"].exists()
