"""A request Python cannot read (a bad request line, an over-long one) gets the plain 400-class page, in every mode, and leaves
nothing on stderr. Invented data; the only network is the test's own 127.0.0.1 server."""

import socket

import pytest
from test_lookout_setup import lk  # noqa: F401 - a fixture


def raw(e, data: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", e.port), timeout=10) as s:
        s.sendall(data)
        out = b""
        while True:
            try:
                chunk = s.recv(65536)
            except (ConnectionResetError, socket.timeout):
                break
            if not chunk:
                break
            out += chunk
    return out


@pytest.mark.parametrize("dev", [False, True])
@pytest.mark.parametrize("line", [b"GET / HTTP/x", b"GET /" + b"a" * 70000 + b" HTTP/1.1", b"NONSENSE"])
def test_an_unreadable_request_line_gets_an_answer_and_no_traceback(lk, monkeypatch, capsys, dev, line):
    if dev:
        monkeypatch.setenv("MIDSTORY_DEV", "1")
    else:
        monkeypatch.delenv("MIDSTORY_DEV", raising=False)
    capsys.readouterr()
    answer = raw(lk, line + b"\r\nHost: 127.0.0.1\r\n\r\n")
    # (a line Python reads as HTTP/0.9 gets the page without a status line; either way the client is answered)
    assert b"is not something the Lookout can do" in answer, answer[:80]
    assert b"Traceback" not in answer
    err = capsys.readouterr().err
    assert err == "", err
