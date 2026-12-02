"""A privacy answer never outlives a hand edit of config.toml: the stricter setting wins. Invented data only."""

import json
from datetime import datetime, timezone

import pytest

from midstory import asks, config, overrides
from midstory.actions import handlers
from midstory.errors import Refused

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


def make_home(tmp_path, privacy_text=""):
    home = tmp_path / "home"
    home.mkdir()
    write_config(home, tmp_path, privacy_text)
    return home


def write_config(home, tmp_path, privacy_text):
    (home / "config.toml").write_text(f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n' + privacy_text)


def stored(home):
    return json.loads((home / "state" / "overrides.json").read_text())["overrides"]


def test_an_answer_stored_without_the_file_value_is_dropped_when_the_file_lists_the_kind(tmp_path):
    home = make_home(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    (home / "state").mkdir()
    entry = {"value": ["claude", "local"], "set_at": "2026-03-04T09:00:00+00:00"}
    (home / "state" / "overrides.json").write_text(json.dumps({"schema": "midstory.overrides/1", "overrides": {"privacy.transcripts": entry}}))
    c = config.load(home)
    assert "claude" not in c.allowed_destinations("transcripts")
    assert c.privacy_dropped == ("privacy.transcripts",)
    assert "privacy.transcripts" not in stored(home)  # deleted, not just skipped


def test_an_answer_does_not_come_back_when_the_file_is_edited_back(tmp_path):
    home = make_home(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    overrides.set_override(home, "privacy.transcripts", ["claude", "local"], now=NOW, file_value=["local"])
    assert "claude" in config.load(home).allowed_destinations("transcripts")
    write_config(home, tmp_path, "[privacy]\ntranscripts = []\n")
    assert config.load(home).allowed_destinations("transcripts") == ()
    write_config(home, tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    assert "claude" not in config.load(home).allowed_destinations("transcripts")  # the old answer is gone for good
    assert "privacy.transcripts" not in stored(home)


def ask_params(file_value):
    return asks.Action("allow", "set_setting", {"setting": "privacy", "kinds": ["transcripts"], "destination": "claude", "file": {"transcripts": file_value}})


def test_a_question_answered_after_the_file_changed_is_refused(tmp_path):
    home = make_home(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    write_config(home, tmp_path, "[privacy]\ntranscripts = []\n")  # the person tightened it after the question was raised
    with pytest.raises(Refused, match="changed"):
        handlers(home, {})["set_setting"](None, ask_params(["local"]))
    assert overrides.list_overrides(home) == {}
    assert config.load(home).allowed_destinations("transcripts") == ()


def test_a_question_answered_while_the_file_is_unchanged_works(tmp_path):
    home = make_home(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    handlers(home, {})["set_setting"](None, ask_params(["local"]))
    assert "claude" in config.load(home).allowed_destinations("transcripts")
    assert stored(home)["privacy.transcripts"]["file"] == ["local"]


def test_a_question_about_a_kind_the_file_does_not_list_is_checked_too(tmp_path):
    home = make_home(tmp_path)
    handlers(home, {})["set_setting"](None, ask_params(None))
    write_config(home, tmp_path, "[privacy]\ntranscripts = []\n")
    with pytest.raises(Refused, match="changed"):
        handlers(home, {})["set_setting"](None, ask_params(None))


def test_the_generic_setting_path_refuses_privacy_keys(tmp_path):
    home = make_home(tmp_path)
    with pytest.raises(Refused):
        overrides.set_setting(home, {"key": "privacy.transcripts", "value": ["claude"]})
    assert overrides.list_overrides(home) == {}
