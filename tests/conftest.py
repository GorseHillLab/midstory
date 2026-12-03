"""Test options shared by every test file."""

import json
from pathlib import Path

import pytest

GOLDEN = Path(__file__).resolve().parent / "fixtures"

# The XDG folder settings point at the real home's folders on some machines (GitHub's Linux runners set XDG_CONFIG_HOME, for
# one). The code follows them, so a test that only moves HOME would still reach the real folders. Every test starts without
# them; a test that wants one sets it itself.
XDG_FOLDERS = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")


@pytest.fixture(autouse=True)
def _no_real_xdg_folders(monkeypatch):
    for name in XDG_FOLDERS:
        monkeypatch.delenv(name, raising=False)


def pytest_addoption(parser):
    parser.addoption(
        "--update-golden", action="store_true", default=False,
        help="rewrite the golden files in tests/fixtures/ from what the code produces now (review the diff before committing)",
    )


@pytest.fixture
def golden(request):
    """`golden("api/asks.json", data)`: compare `data` with the file, and fail on any difference. The file is rewritten only
    when pytest is run with --update-golden."""

    def check(name: str, data) -> None:
        path = GOLDEN / name
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if request.config.getoption("--update-golden"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            return
        assert path.is_file(), f"{name} is missing; run pytest --update-golden once and review the new file"
        assert path.read_text(encoding="utf-8") == text, f"{name} differs from what the code produces; if that is intended, run pytest --update-golden"

    return check
