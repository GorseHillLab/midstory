"""Config loading: required schema, typo refusal, quiet hours, module switches."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from midstory import config
from midstory.errors import ConfigError, MidstoryError

BASE = 'schema = "midstory.config/1"\n[notes]\nroot = "{root}"\n'


def write(tmp_path, body):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(body.replace("{root}", str(tmp_path / "notes")))
    return home


def test_minimal_valid(tmp_path):
    cfg = config.load(write(tmp_path, BASE))
    assert cfg.notes_root == tmp_path / "notes"
    assert cfg.writer_enabled and cfg.keep_days == 30 and cfg.zone == "UTC"
    assert cfg.quiet_hours is None and cfg.modules == {} and cfg.folder_kinds == {}


def test_full_file_and_extra_tables_kept(tmp_path):
    body = BASE + """
[writer]
enabled = false
quiet_hours = "22:00-07:00"
keep_days = 7
[time]
zone = "Europe/London"
[modules.meeting-notes]
enabled = false
[folders."Meetings"]
kinds = ["transcripts"]
[privacy]
transcripts = ["claude"]
[mystery]
x = 1
"""
    cfg = config.load(write(tmp_path, body))
    assert not cfg.writer_enabled and cfg.keep_days == 7 and cfg.zone == "Europe/London"
    assert cfg.folder_kinds == {"Meetings": ("transcripts",)}
    assert cfg.allowed_destinations("transcripts") == ("claude",)
    assert cfg.extra == {"mystery": {"x": 1}}


@pytest.mark.parametrize("schema", ['schema = "midstory.config/2"\n', "schema = 1\n", ""])
def test_bad_schema(tmp_path, schema):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, schema + '[notes]\nroot = "{root}"\n'))


def test_missing_file_and_bad_toml(tmp_path):
    with pytest.raises(ConfigError):
        config.load(tmp_path)
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, "this is = = not toml"))


@pytest.mark.parametrize(
    "extra",
    [
        "[writer]\nenabeld = true\n",
        "[notes]\nfoo = 1\n",
        "[time]\nzon = 'UTC'\n",
        "[modules.a]\nenable = true\n",
        "[writer]\nkeep_days = 0\n",
        "[writer]\nkeep_days = true\n",
        "[writer]\nquiet_hours = '25:00-07:00'\n",
        "[writer]\nquiet_hours = '07:00-07:00'\n",
        "[time]\nzone = 'Nowhere/Land'\n",
    ],
)
def test_refused(tmp_path, extra):
    body = 'schema = "midstory.config/1"\n' + ("" if extra.startswith("[notes]") else '[notes]\nroot = "{root}"\n') + extra
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, body))


def test_root_required_and_absolute(tmp_path):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, 'schema = "midstory.config/1"\n'))
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, 'schema = "midstory.config/1"\n[notes]\nroot = "relative/notes"\n'))
    cfg = config.load(write(tmp_path, 'schema = "midstory.config/1"\n[notes]\nroot = "~/Notes"\n'))
    assert cfg.notes_root.is_absolute() and cfg.notes_root.name == "Notes"


def test_errors_are_midstory_errors():
    assert issubclass(ConfigError, MidstoryError)


def test_quiet_hours_cross_midnight_in_zone(tmp_path):
    cfg = config.load(write(tmp_path, BASE + '[writer]\nquiet_hours = "22:00-07:00"\n[time]\nzone = "America/New_York"\n'))
    ny = ZoneInfo("America/New_York")
    assert cfg.in_quiet_hours(datetime(2026, 12, 1, 23, 0, tzinfo=ny))
    assert cfg.in_quiet_hours(datetime(2026, 12, 2, 6, 59, tzinfo=ny))
    assert not cfg.in_quiet_hours(datetime(2026, 12, 2, 7, 0, tzinfo=ny))
    assert not cfg.in_quiet_hours(datetime(2026, 12, 1, 12, 0, tzinfo=ny))
    # 03:30 UTC is 22:30 in New York (winter): inside. 13:00 UTC is 08:00: outside.
    assert cfg.in_quiet_hours(datetime(2026, 12, 2, 3, 30, tzinfo=timezone.utc))
    assert not cfg.in_quiet_hours(datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc))
    assert cfg.in_quiet_hours(datetime(2026, 12, 1, 23, 30))  # naive: taken as zone time


def test_quiet_hours_same_day_and_none(tmp_path):
    cfg = config.load(write(tmp_path, BASE + '[writer]\nquiet_hours = "01:00-05:00"\n'))
    assert cfg.in_quiet_hours(datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc))
    assert not cfg.in_quiet_hours(datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc))
    assert not config.load(write(tmp_path, BASE)).in_quiet_hours(datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc))


def test_module_enabled(tmp_path):
    cfg = config.load(write(tmp_path, BASE + "[modules.a]\nenabled = false\n[modules.b]\nenabled = true\n"))
    assert not cfg.module_enabled("a") and cfg.module_enabled("b") and cfg.module_enabled("unlisted")


def test_models_default_and_override(tmp_path):
    cfg = config.load(write(tmp_path, BASE))
    assert [cfg.model_for(t) for t in ("small", "medium", "large")] == ["haiku", "sonnet", "opus"]
    cfg = config.load(write(tmp_path, BASE + '[models]\nmedium = "sonnet-x"\n'))
    assert cfg.model_for("medium") == "sonnet-x" and cfg.model_for("small") == "haiku"
    with pytest.raises(ConfigError):
        cfg.model_for("huge")


@pytest.mark.parametrize("body", ['[models]\nhuge = "x"\n', "[models]\nsmall = 3\n", '[models]\nsmall = " "\n'])
def test_models_refused(tmp_path, body):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, BASE + body))


def test_privacy_parsing_and_fail_closed(tmp_path):
    cfg = config.load(write(tmp_path, BASE + '[privacy]\ntranscripts = ["claude", "local", "claude"]\nhealth = []\n'))
    assert cfg.allowed_destinations("transcripts") == ("claude", "local")
    assert cfg.allowed_destinations("health") == ()
    assert cfg.allowed_destinations("calendar") == ()


@pytest.mark.parametrize(
    "body",
    ['[privacy]\nx = ["cloud"]\n', '[privacy]\nx = "claude"\n', '[privacy]\n"Bad Kind" = []\n', "[privacy]\nx = [1]\n"],
)
def test_privacy_refused(tmp_path, body):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, BASE + body))


def test_module_settings_parsing(tmp_path):
    body = BASE + '[modules.meeting-notes]\nenabled = true\n[modules.meeting-notes.settings]\npeople_folder = "People"\nn = 3\n'
    cfg = config.load(write(tmp_path, body))
    assert cfg.module_settings("meeting-notes") == {"people_folder": "People", "n": 3}
    assert cfg.module_settings("other") == {}
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, BASE + "[modules.a]\nsettings = 3\n"))
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, BASE + "[modules.a]\nbogus = 3\n"))


def test_overridden_is_empty_without_overrides_and_lists_keys_with_them(tmp_path):
    from midstory import overrides

    home = write(tmp_path, BASE)
    assert config.load(home).overridden == ()
    overrides.set_override(home, "privacy.transcripts", ["claude"], file_value=None)
    cfg = config.load(home)
    assert cfg.overridden == ("privacy.transcripts",)
    assert cfg.allowed_destinations("transcripts") == ("claude",)


def test_damaged_overrides_file_is_a_config_error(tmp_path):
    home = write(tmp_path, BASE)
    (home / "state").mkdir()
    (home / "state" / "overrides.json").write_text("{")
    with pytest.raises(ConfigError, match="state/overrides.json"):
        config.load(home)


def test_notify_private_defaults_to_off_and_reads_the_key(tmp_path):
    assert config.load(write(tmp_path, BASE)).notify_private is False  # an existing home keeps today's behaviour
    assert config.load(write(tmp_path, BASE + "[notify]\nprivate = true\n")).notify_private is True
    assert config.load(write(tmp_path, BASE + "[notify]\nprivate = false\n")).notify_private is False
    with pytest.raises(ConfigError, match="private in .notify."):
        config.load(write(tmp_path, BASE + '[notify]\nprivate = "yes"\n'))
    with pytest.raises(ConfigError, match="notify"):
        config.load(write(tmp_path, BASE + "[notify]\nprivte = true\n"))


def test_the_config_init_writes_is_private_for_notifications(tmp_path):
    from midstory import setup_actions

    text = setup_actions.CONFIG_TEMPLATE.format(schema=config.SCHEMA, root='"/tmp/notes"', zone='"UTC"')
    assert "[notify]\nprivate = true" in text
    assert config.load(write(tmp_path, text)).notify_private is True
