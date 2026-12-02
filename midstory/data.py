"""Where the package's own modules and demo data live: inside the installed package (`midstory/_data/<name>`, put there by
the wheel build), or at the top of a source checkout (`modules/`, `demo/`)."""

from __future__ import annotations

from pathlib import Path

_PKG = Path(__file__).resolve().parent


def data_dir(name: str) -> Path:
    installed = _PKG / "_data" / name
    return installed if installed.is_dir() else _PKG.parent / name


def modules_dir() -> Path:
    """The first-party modules shipped with Midstory."""
    return data_dir("modules")


def demo_dir() -> Path:
    """The demo notes, feeds and recorded agent outputs."""
    return data_dir("demo")
