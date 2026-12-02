"""A real headless Chrome or Chromium drives a test Lookout: open the pairing link, press Pair, answer an ask.

Chrome sends `Origin: null` on a form post when the page's referrer policy is `no-referrer`, and the server refuses `null`.
Skipped when no Chrome or Chromium is installed. The only network is the test server's own 127.0.0.1 port.
"""

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from apply_env import NOON, make_env

from midstory import asks
from midstory.lookout import pairing
from midstory.lookout.server import LookoutContext, make_server
from midstory.writer import Writer

CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome",
)


def find_chrome():
    for c in CANDIDATES:
        found = c if os.path.isabs(c) and os.access(c, os.X_OK) else shutil.which(c)
        if found:
            return found
    return None


class Cdp:
    """Just enough of the Chrome DevTools protocol over a bare websocket (no extra packages)."""

    def __init__(self, port: int, url: str):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{url}", method="PUT")
        target = json.load(urllib.request.urlopen(req, timeout=10))  # noqa: S310 - 127.0.0.1
        path = target["webSocketDebuggerUrl"].split(str(port), 1)[1]
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(1)
        assert b" 101 " in buf.split(b"\r\n", 1)[0]
        self.n = 0

    def _read(self, n):
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("closed")
            out += chunk
        return out

    def _message(self):
        data = b""
        while True:
            b1, b2 = self._read(2)
            size = b2 & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            data += self._read(size)
            if b1 & 0x80:
                return data

    def call(self, method, **params):
        self.n += 1
        payload = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        mask = os.urandom(4)
        head = bytes([0x81])
        if len(payload) < 126:
            head += bytes([0x80 | len(payload)])
        else:
            head += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        while True:
            msg = json.loads(self._message())
            if msg.get("id") == self.n:
                return msg.get("result", {})

    def js(self, expression):
        return self.call("Runtime.evaluate", expression=expression, returnByValue=True).get("result", {}).get("value")

    def wait_for(self, expression, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            value = self.js(expression)
            if value:
                return value
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for {expression}; page says: {self.js('document.body && document.body.innerText')!r}")


@pytest.fixture
def chrome(tmp_path):
    exe = find_chrome()
    if not exe:
        pytest.skip("no Chrome or Chromium installed")
    profile = tmp_path / "profile"
    args = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--disable-gpu", "about:blank"]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        args.append("--no-sandbox")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        end = time.time() + 20
        while not port_file.exists() and time.time() < end:
            time.sleep(0.1)
        if not port_file.exists():
            pytest.skip("this Chrome would not start headless here")
        time.sleep(0.2)
        yield int(port_file.read_text().split()[0])
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_chrome_can_pair_and_answer_an_ask(tmp_path, chrome):
    notes, home, _ = make_env(tmp_path)
    calls = []
    writer = Writer(home, lock_timeout=0.5, clock=lambda: NOON)
    ctx = LookoutContext(handlers=lambda: {"set_setting": lambda ask, action: calls.append(ask.id)},
                         jobs=lambda: {"notes.daily": "shadow"}, writer=lambda: writer, now=lambda: NOON)
    server = make_server(home, ctx, port=0)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        ask = asks.raise_ask(home, module="demo", title="Move the files?", body="Body text.",
                             options=[asks.Option("yes", "Do it", True), asks.Option("no", "Not now")],
                             action=asks.Action(on="yes", do="set_setting", params={"key": "a", "value": "b"}),
                             dedupe_key="k1", now=NOON)
        base = f"http://127.0.0.1:{server.server_port}"
        code = pairing.new_code(home, NOON)
        page = Cdp(chrome, f"{base}/pair/{code}")
        page.wait_for("document.querySelector('form button') !== null")
        page.js("document.querySelector('form button').click()")
        page.wait_for("location.pathname === '/' && document.body.innerText.includes('Move the files?')")
        page.js("[...document.querySelectorAll('form button')].find(b => /do it/i.test(b.innerText)).click()")
        end = time.time() + 10
        while not calls and time.time() < end:
            time.sleep(0.1)
        assert calls == [ask.id]
    finally:
        server.shutdown()
        server.server_close()
