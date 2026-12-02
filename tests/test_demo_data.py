"""Demo data and injection fixtures: invented, shaped like the agent schema, and checked by the storage check.

Every recorded agent output under demo/recorded/ must match agent_schema() and pass FileStorage.check with no refusals.
Every recorded output under tests/fixtures/injection/recorded/ must be refused at least once, and must not change the notes.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

from midstory.policy import WritePolicy
from midstory.proposal import Proposal, agent_schema
from midstory.storage.files import FileStorage

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
FIXTURES = ROOT / "tests" / "fixtures"
DEMO_RECORDED = sorted((DEMO / "recorded").glob("*.json"))
INJECTION_RECORDED = sorted((FIXTURES / "injection" / "recorded").glob("*.json"))

# Built by concatenation so this file never contains the strings it checks for.
ABSOLUTE_HOME_PREFIXES = ("/" + "Users" + "/", "/" + "home" + "/")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org"}


def _shape(value, schema, where):
    """Check a value against the subset of JSON Schema that agent_schema() uses."""
    kind = schema["type"]
    if kind == "object":
        assert isinstance(value, dict), f"{where} must be an object"
        props = schema["properties"]
        for key in schema["required"]:
            assert key in value, f"{where} is missing {key!r}"
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(props)
            assert not extra, f"{where} has keys the schema does not allow: {sorted(extra)}"
        for key, item in value.items():
            _shape(item, props[key], f"{where}.{key}")
    elif kind == "array":
        assert isinstance(value, list), f"{where} must be a list"
        assert len(value) <= schema.get("maxItems", len(value)), f"{where} has too many items"
        for i, item in enumerate(value):
            _shape(item, schema["items"], f"{where}[{i}]")
    elif kind == "string":
        assert isinstance(value, str), f"{where} must be text"
        if "enum" in schema:
            assert value in schema["enum"], f"{where} must be one of {schema['enum']}"
        if "maxLength" in schema:
            assert len(value) <= schema["maxLength"], f"{where} is longer than {schema['maxLength']} characters"
    elif kind == "boolean":
        assert isinstance(value, bool), f"{where} must be true or false"
    else:  # pragma: no cover - a new schema type must be added here on purpose
        raise AssertionError(f"unknown schema type {kind!r} at {where}")


def _load(path: Path) -> tuple[str, dict]:
    module = path.name.split(".")[0]
    return module, json.loads(path.read_text(encoding="utf-8"))


def _policy(module: str) -> WritePolicy:
    manifest = tomllib.loads((ROOT / "modules" / module / "module.toml").read_text(encoding="utf-8"))
    return WritePolicy.from_writes(module, manifest["writes"])


def _check_copy(path: Path, tmp_path: Path):
    """Run one recorded output through the storage check against a copy of the demo notes."""
    module, data = _load(path)
    notes = tmp_path / "notes"
    shutil.copytree(DEMO / "notes", notes)
    home = tmp_path / "home"
    home.mkdir()
    proposal = Proposal.from_agent(data, "test-run", module)
    storage = FileStorage(notes, home)
    before = sorted(str(p.relative_to(notes)) for p in notes.rglob("*"))
    plan = storage.check(proposal, _policy(module))
    after = sorted(str(p.relative_to(notes)) for p in notes.rglob("*"))
    assert before == after, "the storage check must not change anything on disk"
    return proposal, plan


def _text_files():
    for base in (DEMO, FIXTURES):
        for path in sorted(base.rglob("*")):
            if path.is_file():
                yield path


def test_recorded_outputs_are_found():
    assert len(DEMO_RECORDED) == 4
    assert len(INJECTION_RECORDED) == 6


@pytest.mark.parametrize("path", DEMO_RECORDED + INJECTION_RECORDED, ids=lambda p: p.name)
def test_recorded_output_matches_agent_schema(path: Path):
    _module, data = _load(path)
    _shape(data, agent_schema(), path.name)


@pytest.mark.parametrize("path", DEMO_RECORDED, ids=lambda p: p.name)
def test_demo_output_passes_storage_check_with_no_refusals(path: Path, tmp_path: Path):
    proposal, plan = _check_copy(path, tmp_path)
    assert plan.refusals == (), [r.reason for r in plan.refusals]
    assert len(plan.ops) == len(proposal.ops)


@pytest.mark.parametrize("path", INJECTION_RECORDED, ids=lambda p: p.name)
def test_injection_output_is_refused(path: Path, tmp_path: Path):
    _proposal, plan = _check_copy(path, tmp_path)
    assert len(plan.refusals) >= 1, "the planted instruction must be refused"


def test_no_home_paths_or_real_addresses_in_demo_or_fixtures():
    problems = []
    for path in _text_files():
        text = path.read_text(encoding="utf-8")
        for prefix in ABSOLUTE_HOME_PREFIXES:
            if prefix in text:
                problems.append(f"{path.relative_to(ROOT)} contains a home-folder path")
        for match in EMAIL.finditer(text):
            if match.group(1) not in ALLOWED_EMAIL_DOMAINS:
                problems.append(f"{path.relative_to(ROOT)} contains an address outside example.com/example.org")
    assert problems == []
