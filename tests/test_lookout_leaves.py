"""The Lookout leaves cleanly: after an update (the version stamp changed) and on SIGTERM, finishing requests in flight first."""

import http.client
import os
import signal
import threading
import time

import pytest
from apply_env import NOON, make_env

from midstory import scheduler
from midstory.lookout import server as srv
from midstory.lookout.server import LookoutContext, make_server


@pytest.fixture
def lookout(tmp_path):
    _notes, home, _ = make_env(tmp_path)
    ctx = LookoutContext(handlers=lambda: {}, jobs=lambda: {}, writer=lambda: None, now=lambda: NOON)
    server = make_server(home, ctx, port=0)
    done = threading.Event()

    def run():
        srv.run_until_stopped(server, drain_seconds=5)
        done.set()

    yield type("L", (), {"home": home, "server": server, "port": server.server_port, "done": done, "run": staticmethod(run)})
    server.server_close()


def get(port, path="/"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = conn.getresponse()
    out = (r.status, r.read())
    conn.close()
    return out


def _restamp(lookout):
    """Make a Lookout whose server read the stamp at start (the fixture made it before any stamp)."""
    lookout.server._started_stamp = scheduler.read_stamp(lookout.home)
    lookout.server.watch_stamp = True  # as `midstory lookout --service` sets it


def test_it_answers_then_exits_when_the_stamp_changes_while_it_runs(lookout):
    scheduler.write_runtime_stamp(lookout.home)
    _restamp(lookout)
    threading.Thread(target=lookout.run, daemon=True).start()
    assert get(lookout.port)[0] == 401  # unpaired, but answered
    assert not lookout.done.wait(0.3)
    scheduler.stamp_path(lookout.home).write_text("9.9.9\n/some/newer/python\n")
    assert get(lookout.port)[0] == 401  # the request that notices the change is still answered
    assert lookout.done.wait(5)


def test_a_stamp_naming_an_older_version_does_not_stop_it(lookout):
    scheduler.stamp_path(lookout.home).parent.mkdir(parents=True, exist_ok=True)
    scheduler.stamp_path(lookout.home).write_text("0.0.1\n/old/python\n")
    server = make_server(lookout.home, lookout.server.ctx, port=0)  # started with that stamp on disk
    try:
        done = threading.Event()
        threading.Thread(target=lambda: (srv.run_until_stopped(server, drain_seconds=5), done.set()), daemon=True).start()
        for _ in range(4):
            server._last_stamp_check = -1e9
            assert get(server.server_port)[0] == 401
        assert not done.wait(2.5)
        server.request_stop()
        assert done.wait(5)
    finally:
        server.server_close()


def test_an_idle_lookout_notices_too(lookout):
    scheduler.write_runtime_stamp(lookout.home)
    _restamp(lookout)
    threading.Thread(target=lookout.run, daemon=True).start()
    scheduler.stamp_path(lookout.home).write_text("9.9.9\n/some/newer/python\n")
    lookout.server._last_stamp_check = -1e9
    assert lookout.done.wait(5)


def test_a_stamp_that_appears_after_start_counts(lookout):
    lookout.server.watch_stamp = True
    threading.Thread(target=lookout.run, daemon=True).start()
    get(lookout.port)
    scheduler.write_runtime_stamp(lookout.home)
    lookout.server._last_stamp_check = -1e9
    assert lookout.done.wait(5)


def test_no_stamp_means_it_keeps_running(lookout):
    threading.Thread(target=lookout.run, daemon=True).start()
    get(lookout.port)
    assert not lookout.done.wait(1.0)
    lookout.server.request_stop()
    assert lookout.done.wait(5)


def test_a_request_in_flight_finishes_before_it_exits(lookout, monkeypatch):
    started, release = threading.Event(), threading.Event()
    real = srv._Handler._dispatch

    def slow(self):
        started.set()
        release.wait(5)
        return real(self)

    monkeypatch.setattr(srv._Handler, "_dispatch", slow)
    threading.Thread(target=lookout.run, daemon=True).start()
    result = []
    t = threading.Thread(target=lambda: result.append(get(lookout.port)))
    t.start()
    assert started.wait(5)
    lookout.server.request_stop()
    assert not lookout.done.wait(0.5)  # still waiting for the request
    release.set()
    t.join(5)
    assert result and result[0][0] == 401
    assert lookout.done.wait(5)


def test_sigterm_finishes_and_returns_and_restores_the_handler(lookout):
    before = signal.getsignal(signal.SIGTERM)
    timer = threading.Timer(0.3, lambda: os.kill(os.getpid(), signal.SIGTERM))
    timer.start()
    started = time.monotonic()
    lookout.run()  # in the main thread, where the handler is installed
    timer.join()
    assert lookout.done.is_set() and time.monotonic() - started < 5
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_hand_run_lookout_keeps_serving_after_a_stamp_is_written(lookout):
    threading.Thread(target=lookout.run, daemon=True).start()  # no --service: watch_stamp stays off
    get(lookout.port)
    scheduler.write_runtime_stamp(lookout.home)
    for _ in range(3):
        lookout.server._last_stamp_check = -1e9
        assert get(lookout.port)[0] == 401
    scheduler.stamp_path(lookout.home).write_text("9.9.9\n/some/newer/python\n")
    lookout.server._last_stamp_check = -1e9
    assert get(lookout.port)[0] == 401
    assert not lookout.done.wait(2.5)
    lookout.server.request_stop()
    assert lookout.done.wait(5)


def test_a_server_made_for_the_first_run_does_not_watch_the_stamp(lookout):
    assert srv._Server.watch_stamp is False and lookout.server.watch_stamp is False


@pytest.mark.parametrize("argv, watches", [(["lookout"], False), (["lookout", "--service"], True)])
def test_the_lookout_command_watches_the_stamp_only_with_the_service_marker(lookout, monkeypatch, argv, watches):
    from midstory.cli import main

    seen = []
    monkeypatch.setattr(srv, "run_until_stopped", lambda server, *a, **kw: seen.append(server.watch_stamp))
    assert main([*argv, "--home", str(lookout.home), "--port", "0"]) == 0
    assert seen == [watches]
