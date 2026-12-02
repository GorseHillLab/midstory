"""Settings changed by an answer: allowed keys, refusals, the file, and how config.load applies them."""

import json
from datetime import datetime, timezone

import pytest

from midstory import config, overrides
from midstory.errors import ConfigError, Refused

BASE = 'schema = "midstory.config/1"\n[notes]\nroot = "{root}"\n'
NOW = datetime(2026, 3, 4, 9, 0, tzinfo=timezone.utc)


def make_home(tmp_path, extra=""):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text((BASE + extra).replace("{root}", str(tmp_path / "notes")))
    return home


@pytest.mark.parametrize(
    "key,value",
    [
        ("privacy.transcripts", ["claude"]),
        ("privacy.calendar", []),
        ("modules.meeting-notes.enabled", False),
        ("modules.meeting-notes.settings.tone", "brief"),
        ("modules.meeting-notes.settings.limit", 5),
        ("modules.meeting-notes.settings.tags", ["a", "b"]),
        ("writer.enabled", False),
    ],
)
def test_allowed_keys(tmp_path, key, value):
    home = make_home(tmp_path)
    overrides.set_override(home, key, value, now=NOW)
    assert overrides.list_overrides(home)[key] == {"value": value, "set_at": "2026-03-04T09:00:00+00:00"}


@pytest.mark.parametrize(
    "key,value",
    [
        ("notes.root", "/x"),
        ("writer.keep_days", 3),
        ("models.small", "x"),
        ("privacy", ["claude"]),
        ("modules.Bad.enabled", True),
        ("modules.a.settings", {}),
        ("modules.a.settings.Bad", 1),
        ("privacy.transcripts", ["elsewhere"]),
        ("privacy.transcripts", "claude"),
        ("modules.a.enabled", "yes"),
        ("writer.enabled", 1),
        ("modules.a.settings.x", {"a": 1}),
        ("modules.a.settings.x", [[1]]),
        ("modules.a.settings.x", float("nan")),
        (5, True),
    ],
)
def test_refused(tmp_path, key, value):
    home = make_home(tmp_path)
    with pytest.raises(ConfigError):
        overrides.set_override(home, key, value)
    assert overrides.list_overrides(home) == {}


def test_clear_override(tmp_path):
    home = make_home(tmp_path)
    overrides.set_override(home, "writer.enabled", False)
    assert overrides.clear_override(home, "writer.enabled") is True
    assert overrides.clear_override(home, "writer.enabled") is False
    assert overrides.list_overrides(home) == {}


def test_config_load_applies_and_lists(tmp_path):
    home = make_home(tmp_path, '[privacy]\ntranscripts = []\n[modules.a]\nenabled = true\n[modules.a.settings]\nx = 1\n')
    overrides.set_override(home, "privacy.transcripts", ["claude"], file_value=[])
    overrides.set_override(home, "modules.a.enabled", False)
    overrides.set_override(home, "modules.a.settings.x", 2)
    overrides.set_override(home, "modules.b.settings.y", "z")
    overrides.set_override(home, "writer.enabled", False)
    cfg = config.load(home)
    assert cfg.allowed_destinations("transcripts") == ("claude",)
    assert cfg.module_enabled("a") is False
    assert cfg.module_settings("a") == {"x": 2} and cfg.module_settings("b") == {"y": "z"}
    assert cfg.writer_enabled is False
    assert set(cfg.overridden) == {
        "privacy.transcripts", "modules.a.enabled", "modules.a.settings.x", "modules.b.settings.y", "writer.enabled",
    }


def test_config_toml_is_not_rewritten(tmp_path):
    home = make_home(tmp_path, "# my comment\n")
    before = (home / "config.toml").read_bytes()
    overrides.set_override(home, "privacy.transcripts", ["claude"], file_value=None)
    assert (home / "config.toml").read_bytes() == before
    assert config.load(home).overridden == ("privacy.transcripts",)


def test_no_overrides_means_empty(tmp_path):
    assert config.load(make_home(tmp_path)).overridden == ()


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        json.dumps({"schema": "other/1", "overrides": {}}),
        json.dumps({"schema": overrides.SCHEMA, "overrides": []}),
        json.dumps({"schema": overrides.SCHEMA, "overrides": {"notes.root": {"value": "/x", "set_at": "t"}}}),
        json.dumps({"schema": overrides.SCHEMA, "overrides": {"writer.enabled": {"value": "no", "set_at": "t"}}}),
        json.dumps({"schema": overrides.SCHEMA, "overrides": {"writer.enabled": {"value": False}}}),
    ],
)
def test_damaged_file_refuses_by_name(tmp_path, text):
    home = make_home(tmp_path)
    (home / "state").mkdir()
    (home / "state" / "overrides.json").write_text(text)
    with pytest.raises(ConfigError, match="state/overrides.json"):
        config.load(home)


def test_set_setting_refuses_privacy_keys(tmp_path):
    home = make_home(tmp_path)
    with pytest.raises(Refused, match="privacy question"):
        overrides.set_setting(home, {"key": "privacy.transcripts", "value": ["claude"]})
    assert "claude" not in config.load(home).allowed_destinations("transcripts")


def test_set_setting_refuses_the_voice_switch_so_an_answer_from_a_phone_cannot_turn_voice_on(tmp_path):
    home = make_home(tmp_path)
    with pytest.raises(Refused, match="Sources page"):
        overrides.set_setting(home, {"key": "voice.enabled", "value": True})
    assert not (home / "state" / "overrides.json").exists() or "voice" not in (home / "state" / "overrides.json").read_text()


def test_set_setting_refuses(tmp_path):
    home = make_home(tmp_path)
    with pytest.raises(Refused):
        overrides.set_setting(home, {"key": "notes.root", "value": "/x"})
    with pytest.raises(Refused):
        overrides.set_setting(home, {"key": "writer.enabled"})
    with pytest.raises(Refused):
        overrides.set_setting(home, {"key": "writer.enabled", "value": True, "extra": 1})
