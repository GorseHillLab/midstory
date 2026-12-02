"""Write policy: whole-segment recursive matching, the deepest folder decides, bad declarations refused."""

import pytest

from midstory.errors import ConfigError
from midstory.policy import WritePolicy


def policy(**writes):
    return WritePolicy.from_writes("meeting-notes", writes)


def test_whole_segments_recursive():
    p = WritePolicy.from_writes("m", {"Meetings": ["create"]})
    assert p.allows("Meetings/a.md", "create")
    assert p.allows("Meetings/2026/12/a.md", "create")
    assert not p.allows("Meetings-old/a.md", "create")
    assert not p.allows("Meetings.md", "create")  # a file, not the folder
    assert not p.allows("Other/Meetings/a.md", "create")
    assert not p.allows("Meetings/a.md", "append")
    assert not p.allows("a.md", "create")


def test_nested_folder_key():
    p = WritePolicy.from_writes("m", {"Work/Meetings": ["create"]})
    assert p.allows("Work/Meetings/a.md", "create")
    assert not p.allows("Work/a.md", "create")


@pytest.mark.parametrize("key", ["", ".", "/", "..", "a/../b", "/abs", "a//b", "a/", ".hidden", "a/.b", "a\\b", "a/./b"])
def test_bad_folder_keys(key):
    with pytest.raises(ConfigError):
        WritePolicy.from_writes("m", {key: ["create"]})


@pytest.mark.parametrize("ops", [[], ["delete"], ["create", "move"], "create", [1]])
def test_bad_ops(ops):
    with pytest.raises(ConfigError):
        WritePolicy.from_writes("m", {"Meetings": ops})


def test_deepest_folder_decides():
    p = WritePolicy.from_writes("m", {"Daily": ["create", "append"], "Daily/Private": ["append"]})
    assert p.allows("Daily/a.md", "create")
    assert p.allows("Daily/Private/a.md", "append")
    assert not p.allows("Daily/Private/a.md", "create")  # the shallower folder does not add create back
    assert not p.allows("Daily/Private/x/a.md", "create")


def test_nfc_and_case_variants_of_folder_names():
    p = WritePolicy.from_writes("m", {"Café": ["create"]})
    assert p.allows("Café/a.md", "create")
    assert p.allows("CAFÉ/a.md", "create")
    assert p.allows("café/Sub/a.md", "create")
    with pytest.raises(ConfigError):
        WritePolicy.from_writes("m", {"Meetings": ["create"], "meetings": ["append"]})


def test_empty_policy_allows_nothing():
    assert not WritePolicy.from_writes("m", {}).allows("a/b.md", "create")


def test_deepest_is_public():
    p = WritePolicy.from_writes("m", {"Daily": ["create", "append"], "Daily/Private": ["append"]})
    assert p.deepest("Daily/Private/a.md") == frozenset({"append"})
    assert p.deepest("Daily/a.md") == frozenset({"create", "append"})
    assert p.deepest("Other/a.md") is None
