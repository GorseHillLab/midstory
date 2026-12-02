"""A guard on the Mac app's log calls: no `AppLog.log(...)` line interpolates a value that can be a secret (a token, a pairing code,
a link, a cookie, a command's output). The redaction function is the second line of defence; this is the first."""

import re
from pathlib import Path

import pytest

MAC = Path(__file__).resolve().parent.parent / "apps" / "apple" / "Mac"
FORBIDDEN = re.compile(r"\\\((?:[^()]|\([^()]*\))*(token|\.code|\bcode\b|stdout|payload|cookie|\.url\b|\blink\b|\.text\b|secret|\.name\b|\bdevicesNote\b|\brow\b)", re.I)


def log_lines():
    for path in sorted(MAC.glob("*.swift")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if "AppLog.log(" in line:
                yield path.name, n, line


def test_there_are_log_calls_to_check():
    assert sum(1 for _ in log_lines()) > 40


@pytest.mark.parametrize("name,n,line", list(log_lines()))
def test_no_log_call_interpolates_a_secret(name, n, line):
    assert not FORBIDDEN.search(line), f"{name}:{n} logs something that may be a secret: {line.strip()}"


# The indirect paths: a value that reaches the log through an observer, a helper or a dialog rather than through the call itself.


def swift_lines(name=None):
    for path in sorted(MAC.glob("*.swift")):
        if name and path.name != name:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            yield path.name, n, line


def test_no_did_set_observer_logs_the_value_it_observed():
    """`didSet { ... let n = note { AppLog.log("...\\(n)") } }` copies free text (a device's name) into the log."""
    seen = 0
    for name, n, line in swift_lines("AppModel.swift"):
        if "didSet" in line and "AppLog.log(" in line:
            seen += 1
            for var in re.findall(r"let (\w+) = \w+", line):
                assert f"\\({var}" not in line, f"{name}:{n} logs the observed value: {line.strip()}"
    assert seen >= 8


def test_a_failed_state_never_logs_its_message():
    text = (MAC / "Log.swift").read_text()
    for kind in ("QRState", "DevicesState"):
        body = text.split(f"extension {kind} {{")[1].split("\nextension ")[0]
        assert "case .failed(let" not in body, f"{kind}.logText must not read the message of .failed"
        assert "\\(why)" not in body


def test_the_dialog_that_names_a_device_passes_its_own_log_text():
    body = (MAC / "AppModel.swift").read_text().split("func forget(")[1].split("\n    private func deviceIds")[0]
    assert "Dialogs.confirm(" not in body, "confirm() would log the question, which names the device"
    assert "runLogged(ask, logText:" in body
    for _name, _n, line in swift_lines("Support.swift"):
        if "func runLogged" in line:
            raise AssertionError("runLogged lives in Log.swift")


def test_the_forget_flow_logs_no_name_and_no_device_list():
    body = (MAC / "AppModel.swift").read_text().split("func forget(")[1].split("\n    private func deviceIds")[0]
    for line in body.splitlines():
        if "AppLog.log(" in line:
            assert "row" not in line and "current" not in line and "r.text" not in line, line
    assert "forgot a device" in body


def test_runner_keeps_at_most_200_characters_of_stderr():
    text = (MAC / "Runner.swift").read_text()
    assert "prefix(200)" in text and "prefix(400)" not in text
