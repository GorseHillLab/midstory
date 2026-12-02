"""Request framing: a Content-Length that isn't plain digits is a 400 (never a 500), and a client that stops sending can't hold a
thread. Raw sockets, because the standard client refuses to send these. Invented data; only the test's own loopback server."""

import json
import socket
import threading
import time

import pytest
from apply_env import NOON, make_env

from midstory.lookout import firstrun, pairing
from midstory.lookout import server as srv
from midstory.lookout.server import LookoutContext, make_server

# (" 5" is not here: the header parser strips the space, so the server sees a plain 5)
BAD_LENGTHS = ["²", "+5", "-1", "99999999", "5.0", "0x5", "", "١٢"]


@pytest.fixture
def lookout(tmp_path):
    _notes, home, _ = make_env(tmp_path)
    ctx = LookoutContext(handlers=lambda: {}, jobs=lambda: {}, writer=lambda: None, now=lambda: NOON)
    server = make_server(home, ctx, port=0)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield type("L", (), {"home": home, "server": server, "port": server.server_port})
    server.shutdown()
    server.server_close()


def raw(port, head_lines, body=b"", timeout=5):
    """Send a request with exactly these header lines; return (status, body bytes)."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(("\r\n".join(head_lines) + "\r\n\r\n").encode("utf-8") + body)
        chunks = []
        while True:
            try:
                data = s.recv(65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
    blob = b"".join(chunks)
    status = int(blob.split(b" ", 2)[1]) if blob else 0
    return status, blob.partition(b"\r\n\r\n")[2]


def post(port, path, length, extra=(), body=b""):
    return raw(
        port,
        [f"POST {path} HTTP/1.1", f"Host: 127.0.0.1:{port}", f"Content-Length: {length}", *extra],
        body,
    )


@pytest.mark.parametrize("length", BAD_LENGTHS)
def test_the_api_answers_a_bad_content_length_with_a_json_400(lookout, length):
    status, body = post(lookout.port, "/api/v1/pair", length, ["Content-Type: application/json"], b"{}")
    assert status in (400, 411) and "error" in json.loads(body)
    if length not in ("",):
        assert status == 400


@pytest.mark.parametrize("length", BAD_LENGTHS[:-2] + ["١٢"])
def test_the_pairing_page_answers_a_bad_content_length_with_a_400(lookout, length):
    status, _ = post(lookout.port, "/pair/" + "a" * 20, length)
    assert status == 400


@pytest.mark.parametrize("length", BAD_LENGTHS[:-2])
def test_a_paired_page_post_answers_a_bad_content_length_with_a_400(lookout, length):
    code = pairing.new_code(lookout.home, NOON)
    token = pairing.use_code(lookout.home, code, "Example phone", NOON)
    status, _ = post(lookout.port, "/answer", length, [f"Cookie: {pairing.COOKIE}={token}", "Content-Type: application/x-www-form-urlencoded"])
    assert status == 400


@pytest.mark.parametrize("length", BAD_LENGTHS[:-2])
def test_the_first_run_server_answers_a_bad_content_length_with_a_400(tmp_path, length):
    server = firstrun.make_setup_server(tmp_path / "home", now=lambda: NOON)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        port = server.server_address[1]
        code = server.new_code()
        status, _ = post(port, "/setup/" + code, length, [f"Origin: http://127.0.0.1:{port}"])
        assert status == 400
        assert server.code_is_open(code)  # the bad request spent nothing
    finally:
        server.shutdown()
        server.server_close()


def test_a_plain_length_still_works(lookout):
    status, body = post(lookout.port, "/api/v1/pair", 2, ["Content-Type: application/json"], b"{}")
    assert status == 400 and "error" in json.loads(body)  # a real request, refused for the missing code, not for its framing


def test_a_client_that_sends_part_of_a_body_and_stops_is_dropped(lookout, monkeypatch):
    monkeypatch.setattr(srv._Handler, "timeout", 0.5)
    assert srv._Handler.timeout == 0.5
    stalled = socket.create_connection(("127.0.0.1", lookout.port), timeout=5)
    try:
        stalled.sendall(
            f"POST /api/v1/pair HTTP/1.1\r\nHost: 127.0.0.1:{lookout.port}\r\nContent-Type: application/json\r\n"
            "Content-Length: 100\r\n\r\n{}".encode()
        )
        # the server keeps answering other clients while the stalled one waits
        status, _ = post(lookout.port, "/api/v1/pair", 2, ["Content-Type: application/json"], b"{}")
        assert status == 400
        started = time.monotonic()
        data = b"x"
        while data:  # the server gives up on it and closes the connection
            try:
                data = stalled.recv(65536)
            except OSError:
                break
        assert time.monotonic() - started < 4
    finally:
        stalled.close()
    assert post(lookout.port, "/api/v1/pair", 2, ["Content-Type: application/json"], b"{}")[0] == 400


def test_the_handlers_have_a_real_timeout():
    assert srv._Handler.timeout == 30 and firstrun._SetupHandler.timeout == 30
