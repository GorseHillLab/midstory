"""Shared setup for the voice-note tests: a fake speech engine on a temporary PATH, an upload helper, and a paired Lookout with
voice turned on. Invented data only; the only network is 127.0.0.1 on an ephemeral port; the process start is always faked."""

import base64
import hashlib
import http.client
import io
import json
import sys
from pathlib import Path

import pytest
from apply_env import NOON, put
from test_lookout import env  # noqa: F401
from test_lookout_api import app, call  # noqa: F401

from midstory import itemnotes, voice
from midstory.ids import new_id

OPEN = "Commitments/Open.md"
DAILY = "Daily/2026-12-02.md"
PAT = "- [ ] [[Pat Example]]: send the Q3 numbers (due 2026-12-04)"
SAM = "- Send the agenda to Sam Sample"
OPEN_TEXT = f"# Open\n\n{PAT}\n- [ ] [[Sam Sample]]: review the badge design (due 2026-12-05)\n"
DAILY_TEXT = f"# 2026-12-02\n\n## Brief\n\n{SAM}\n"
AUDIO = b"fake-audio-bytes-one"
DEVICE = {"id": "a1b2c3d4", "platform": "iphone"}

ENGINE_SCRIPT = """#!{python}
import pathlib, sys
here = pathlib.Path(__file__).resolve().parent
args = sys.argv[1:]
audio, out = pathlib.Path(args[0]), pathlib.Path(args[args.index("--output-dir") + 1])
with open(here / "calls.txt", "a") as fh:
    fh.write(audio.name + "\\n")
mode = (here / "mode.txt").read_text() if (here / "mode.txt").exists() else "ok"
if mode == "fail":
    sys.exit(3)
(out / (audio.stem + ".txt")).write_bytes((here / "transcript.bin").read_bytes())
"""


class Engine:
    """A stand-in for parakeet-mlx (the first engine the audio feed looks for), found through a PATH of its own."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / "parakeet-mlx"
        script.write_text(ENGINE_SCRIPT.format(python=sys.executable))
        script.chmod(0o755)
        self.say("Pat says the numbers come Monday because finance is behind.")

    def say(self, text: str) -> None:
        (self.folder / "transcript.bin").write_bytes(text.encode("utf-8"))

    def fail(self, on: bool = True) -> None:
        (self.folder / "mode.txt").write_text("fail" if on else "ok")

    @property
    def calls(self) -> int:
        path = self.folder / "calls.txt"
        return len(path.read_text().splitlines()) if path.exists() else 0


def header_for(meta: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(meta).encode()).decode().rstrip("=")


def meta_for(note_id, target, intent="detail", audio=AUDIO, **over):
    body = {"type": "audio/mp4", "bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest(), "seconds": 3.5}
    meta = {
        "schema": "midstory.voice-note/1", "id": note_id, "made": "2026-12-02T12:00:00+00:00", "target": target,
        "intent": intent, "body": body,
    }
    meta.update(over)
    return meta


def line_target(path, line):
    return {"kind": "line", "item": itemnotes.item_id(path, line)}


def put_note(e, note_id, target, intent="detail", audio=AUDIO, *, meta=None, token="default", ctype="audio/mp4", headers=None):
    """PUT one voice note the way the app does. Returns (status, headers, JSON)."""
    meta = meta if meta is not None else meta_for(note_id, target, intent, audio)
    h = {"X-Midstory-Note": header_for(meta), **(headers or {})}
    return call(e, "PUT", f"/api/v1/voice-notes/{note_id}", raw=audio, ctype=ctype, token=e.app_token if token == "default" else token, headers=h)


def get_note(e, note_id):
    return call(e, "GET", f"/api/v1/voice-notes/{note_id}", token=e.app_token)


def spool(home, target, intent="detail", audio=AUDIO, now=NOON, device=DEVICE, note_id=None):
    """Spool a note in-process (no HTTP), as the route does. Returns its id."""
    note_id = note_id or new_id()
    voice.intake(
        home, device, note_id, header=header_for(meta_for(note_id, target, intent, audio)), content_type="audio/mp4",
        length_text=str(len(audio)), chunked=False, rfile=io.BytesIO(audio), now=now,
    )
    return note_id


def headers_only(e, method, path, headers):
    """Send only headers (a large Content-Length and no body) and read the answer: what a refusal before reading looks like."""
    conn = http.client.HTTPConnection("127.0.0.1", e.port, timeout=5)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", f"127.0.0.1:{e.port}")
    for k, v in headers.items():
        conn.putheader(k, v)
    conn.endheaders()
    r = conn.getresponse()
    text = r.read().decode()
    conn.close()
    return r.status, json.loads(text)


def set_config(e, extra: str) -> None:
    path = e.home / "config.toml"
    path.write_text(path.read_text() + "\n" + extra + "\n")


@pytest.fixture
def vo(app, tmp_path, monkeypatch):  # noqa: F811
    """A paired Lookout with voice on, the two notes in place, a fake engine on PATH and the process start faked."""
    set_config(app, "[voice]\nenabled = true")
    put(app.notes, OPEN, OPEN_TEXT)
    put(app.notes, DAILY, DAILY_TEXT)
    app.engine = Engine(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(app.engine.folder))
    app.spawned = []
    monkeypatch.setattr(voice, "_spawn", lambda argv, log_path, cwd=None: app.spawned.append(list(argv)))
    return app


def run_voice(e, now=NOON):
    return voice.process(e.home, e.writer, now)


def read(e, rel):
    return (e.notes / rel).read_text()


def tree(e):
    return {p.relative_to(e.notes).as_posix(): p.read_bytes() for p in sorted(e.notes.rglob("*")) if p.is_file() and p.name != ".midstory-writer"}
