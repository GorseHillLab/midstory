"""A guard on the Mac app's log calls: no `AppLog.log(...)` line interpolates a value that can be a secret (a token, a pairing code,
a link, a cookie, a command's output). The redaction function is the second line of defence; this is the first."""

import re
from pathlib import Path

import pytest

MAC = Path(__file__).resolve().parent.parent / "apps" / "apple" / "Mac"
FORBIDDEN = re.compile(r"\\\((?:[^()]|\([^()]*\))*(token|\.code|\bcode\b|stdout|payload|cookie|\.url\b|\blink\b|\.text\b|secret)", re.I)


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
