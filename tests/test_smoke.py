"""Smoke tests for the skeleton: the package imports, and every command is a stub that returns 2."""

import subprocess
import sys

import pytest

import midstory
from midstory import cli

COMMANDS = list(cli.PLANNED)


def test_version():
    assert midstory.__version__ == "0.1.5"


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "0.1.5" in capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
def test_every_planned_command_has_help(command, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([command, "--help"])
    assert exc.value.code == 0
    assert command in capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
def test_unbuilt_command_is_a_stub(command, capsys):
    if not cli.is_stub(command):
        pytest.skip("built")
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
