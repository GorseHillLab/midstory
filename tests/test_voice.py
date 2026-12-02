"""Voice notes (docs/design/native-apps.md, section 5), with a fake speech engine. Invented data only; the only network is
127.0.0.1 on an ephemeral port; every home and notes folder is temporary."""

import json
from pathlib import Path

from midstory import config as config_mod
from midstory import manifest, privacy
from midstory.cli import common


def write_config(tmp_path, extra=""):
    home, notes = tmp_path / "home", tmp_path / "notes"
    home.mkdir(parents=True, exist_ok=True)
    notes.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(f"schema = 'midstory.config/1'\n[notes]\nroot = '{notes}'\n{extra}\n")
    return home


def modules():
    return manifest.load_modules(common.module_folders(Path("/nonexistent-home")))


def kinds_of(home, module, job):
    cfg = config_mod.load(home)
    mods = modules()
    return manifest.job_kinds(next(j for j in mods[module].jobs if j.id == job), mods, cfg)


# ------------------------------------------------------------------ kinds and privacy


def test_with_voice_off_no_jobs_kinds_change(tmp_path):
    home = write_config(tmp_path)
    mods, cfg = modules(), config_mod.load(home)
    for m in mods.values():
        for j in m.jobs:
            assert "voice_notes" not in manifest.job_kinds(j, mods, cfg), j.full_id
    assert cfg.voice_enabled is False and cfg.voice_tagged is False


def test_with_voice_on_commitments_and_daily_are_tagged_and_the_jobs_that_read_them_are_blocked_until_allowed(tmp_path):
    home = write_config(tmp_path, "[voice]\nenabled = true\n")
    cfg, mods = config_mod.load(home), modules()
    assert manifest.input_kinds("notes:Commitments", mods, cfg) >= {"notes", "voice_notes"}
    assert manifest.input_kinds("notes:Daily", mods, cfg) >= {"notes", "voice_notes"}
    assert "voice_notes" not in manifest.input_kinds("notes:Meetings", {}, cfg)
    job = next(j for j in mods["commitments"].jobs if j.id == "daily")
    assert "voice_notes" in manifest.job_kinds(job, mods, cfg)
    problems = privacy.check_job(job, mods, cfg)  # the kind is listed nowhere, so it fails closed
    assert any("voice notes" in p for p in problems)
    everything = "notes = ['claude']\ntranscripts = ['claude']\ncalendar = ['claude']\nown_answers = ['claude']\n"
    cfg2 = config_mod.load(write_config(tmp_path, f"[voice]\nenabled = true\n[privacy]\n{everything}"))
    assert any("voice notes" in p for p in privacy.check_job(job, mods, cfg2))  # still blocked: voice_notes is not listed
    cfg3 = config_mod.load(write_config(tmp_path, f"[voice]\nenabled = true\n[privacy]\nvoice_notes = ['claude']\n{everything}"))
    assert privacy.check_job(job, mods, cfg3) == []


def test_turning_voice_off_leaves_the_tag(tmp_path):
    from midstory import voice

    home = write_config(tmp_path, "[voice]\nenabled = true\n")
    voice.ensure_tag(home)  # what the first use of voice notes does
    write_config(tmp_path, "[voice]\nenabled = false\n")
    cfg = config_mod.load(home)
    assert cfg.voice_enabled is False and cfg.voice_tagged is True
    assert "voice_notes" in kinds_of(home, "commitments", "daily")


def _spoken_request(home, source="voice"):
    folder = home / "requests" / "commitments"
    folder.mkdir(parents=True, exist_ok=True)
    rid = "a" * 26
    (folder / f"{rid}.json").write_text(json.dumps({
        "schema": "midstory.request/1", "id": rid, "module": "commitments", "path": "Commitments/Open.md", "digest": "0" * 8,
        "line": "- [ ] x", "text": "y", "created": "2026-12-02T09:00:00+00:00", "source": source,
    }))


def only_requests_job():
    job = next(j for j in modules()["commitments"].jobs if j.id == "daily")
    return manifest.Job(**{**job.__dict__, "inputs": ("requests",)})


def test_the_requests_kind_gains_voice_notes_while_voice_is_on_or_a_spoken_request_is_open(tmp_path):
    off = write_config(tmp_path / "a")
    assert manifest.input_kinds("requests", {}, config_mod.load(off)) == {"own_answers"}
    on = write_config(tmp_path / "b", "[voice]\nenabled = true\n")
    assert manifest.input_kinds("requests", {}, config_mod.load(on)) == {"own_answers", "voice_notes"}
    spoken = write_config(tmp_path / "c")
    _spoken_request(spoken)  # voice switched off with a spoken request still open
    assert manifest.input_kinds("requests", {}, config_mod.load(spoken)) == {"own_answers", "voice_notes"}
    typed = write_config(tmp_path / "d")
    _spoken_request(typed, source="typed")
    assert manifest.input_kinds("requests", {}, config_mod.load(typed)) == {"own_answers"}


def test_a_job_that_reads_only_requests_is_untrusted_when_the_row_carries_voice_notes(tmp_path):
    job = only_requests_job()
    assert manifest.job_untrusted(job) is False  # no config: the old answer
    assert manifest.job_untrusted(job, config_mod.load(write_config(tmp_path / "a"))) is False
    on = config_mod.load(write_config(tmp_path / "b", "[voice]\nenabled = true\n"))
    assert manifest.job_untrusted(job, on) is True
    spoken = write_config(tmp_path / "c")
    _spoken_request(spoken)
    assert manifest.job_untrusted(job, config_mod.load(spoken)) is True
