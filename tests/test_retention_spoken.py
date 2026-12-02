"""The spoken-word step: fixed 30 days, open apply asks keep their run, and a marker file replaces the scan of closed asks.
Invented data only."""

import os
from datetime import datetime, timedelta, timezone

from midstory import asks, retention
from midstory import config as config_mod

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
RUN_A, RUN_B = "20261202T090000Z-aaaaaaaa", "20261202T090100Z-bbbbbbbb"


def home_with_runs(tmp_path, keep_days=3):
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    (home / "config.toml").write_text(
        f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n[writer]\nkeep_days = {keep_days}\n'
    )
    for run in (RUN_A, RUN_B):
        (home / "runs" / run).mkdir()
        for f in retention.RUN_FILES:
            (home / "runs" / run / f).write_text("x")
    return home


def test_the_spoken_word_step_ignores_keep_days(tmp_path):
    home = home_with_runs(tmp_path, keep_days=3)
    retention.prune_text(home, NOW + timedelta(days=10))  # keep_days = 3 would have deleted the proposals
    assert (home / "runs" / RUN_A / "proposal.json").exists()
    retention.prune_text(home, NOW + timedelta(days=31))
    assert not (home / "runs" / RUN_A / "proposal.json").exists()


def test_a_run_whose_apply_ask_is_still_open_keeps_its_proposal_and_plan(tmp_path):
    home = home_with_runs(tmp_path)
    asks.raise_ask(
        home, module="demo", title="Apply?", body="Body.", options=[asks.Option("yes", "Yes", True), asks.Option("no", "No")],
        dedupe_key="k", now=NOW, action=asks.Action(on="yes", do="apply_proposal", params={"run_id": RUN_A, "plan_sha256": "0" * 64}),
    )
    retention.prune_runs(home, NOW + timedelta(days=1), NOW + timedelta(days=2))  # cutoff past both runs; the ask is unexpired
    assert (home / "runs" / RUN_A / "proposal.json").exists() and (home / "runs" / RUN_A / "plan.json").exists()
    assert not (home / "runs" / RUN_B / "proposal.json").exists()


def test_a_marker_is_written_when_a_spoken_reply_is_stored_and_removed_when_none_is_left(tmp_path):
    home = home_with_runs(tmp_path)
    marker = home / config_mod.VOICE_REPLY_FILE
    opts = [asks.Option("a", "A"), asks.Option("b", "B", True)]
    typed = asks.raise_ask(home, module="demo", title="Typed?", body="Body.", options=opts, dedupe_key="t", now=NOW)
    asks.answer(home, typed.id, text="typed", nonce=typed.nonce, via="lookout", handlers={}, now=NOW)
    assert not marker.exists() and not config_mod.load(home).voice_answer_present
    spoken = asks.raise_ask(home, module="demo", title="Spoken?", body="Body.", options=opts, dedupe_key="s", now=NOW)
    asks.answer(home, spoken.id, text="spoken", nonce=spoken.nonce, via="app-iphone+voice", handlers={}, now=NOW)
    assert marker.is_file() and config_mod.load(home).voice_answer_present
    retention.prune_text(home, NOW + timedelta(days=5))  # the text is only 5 days old: kept, and so is the marker
    assert marker.is_file()
    retention.prune_text(home, NOW + timedelta(days=31))
    assert asks.get(home, spoken.id).answer.text is None
    assert not marker.exists() and not config_mod.load(home).voice_answer_present


def test_loading_the_config_does_not_read_the_closed_asks(tmp_path, monkeypatch):
    home = home_with_runs(tmp_path)
    real = os.listdir
    seen = []
    monkeypatch.setattr(os, "listdir", lambda p=".": (seen.append(str(p)), real(p))[1])
    config_mod.load(home)
    assert not any(str(p).endswith("asks/done") for p in seen)
