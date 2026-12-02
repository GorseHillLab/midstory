"""Smoke tests for the skeleton: the package imports, and every command is a stub that returns 2."""

import subprocess
import sys

import pytest

import midstory
from midstory import cli

COMMANDS = ["init", "doctor", "demo", "undo", "schedule", "hub", "privacy", "status", "ask"]


def test_version():
    assert midstory.__version__ == "0.0.1"


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "0.0.1" in capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
def test_subcommand_is_a_stub(command, capsys):
    assert cli.main([command]) == 2
    assert capsys.readouterr().err == f"midstory {command}: not built yet\n"


def test_python_m_help_exits_zero():
    result = subprocess.run(
        [sys.executable, "-m", "midstory", "--help"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0
    assert "midstory" in result.stdout
