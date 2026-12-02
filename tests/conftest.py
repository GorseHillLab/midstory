"""Test options shared by every test file."""

import json
from pathlib import Path

import pytest

GOLDEN = Path(__file__).resolve().parent / "fixtures"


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
