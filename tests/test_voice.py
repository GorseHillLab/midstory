"""Voice notes (docs/design/native-apps.md, section 5), with a fake speech engine. Invented data only; the only network is
127.0.0.1 on an ephemeral port; every home and notes folder is temporary."""

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from apply_env import NOON, put
from test_lookout import raise_ask
from test_lookout_api import error_of, pair_app
from voice_env import (  # noqa: F401
    AUDIO, DAILY, DAILY_TEXT, DEVICE, Engine, OPEN, OPEN_TEXT, PAT, SAM, app, call, env, get_note, header_for, headers_only, line_target, meta_for,
    put_note, read, run_voice, set_config, spool, tree, vo,
)

from midstory import asks, itemnotes, voice
from midstory import config as config_mod
from midstory import manifest, privacy
from midstory.cli import common
from midstory.errors import Refused
from midstory.lookout import pairing
from midstory.ids import new_id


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


def test_a_job_that_reads_own_answers_is_untrusted_while_a_spoken_reply_is_kept(tmp_path):
    job = manifest.Job(**{**only_requests_job().__dict__, "inputs": ("own_answers",)})
    home = write_config(tmp_path / "a")
    assert manifest.job_untrusted(job, config_mod.load(home)) is False
    (home / config_mod.VOICE_REPLY_FILE).parent.mkdir(parents=True, exist_ok=True)
    (home / config_mod.VOICE_REPLY_FILE).write_text("kept\n")
    assert manifest.job_untrusted(job, config_mod.load(home)) is True


def test_a_job_that_reads_only_requests_is_untrusted_when_the_row_carries_voice_notes(tmp_path):
    job = only_requests_job()
    assert manifest.job_untrusted(job) is False  # no config: the old answer
    assert manifest.job_untrusted(job, config_mod.load(write_config(tmp_path / "a"))) is False
    on = config_mod.load(write_config(tmp_path / "b", "[voice]\nenabled = true\n"))
    assert manifest.job_untrusted(job, on) is True
    spoken = write_config(tmp_path / "c")
    _spoken_request(spoken)
    assert manifest.job_untrusted(job, config_mod.load(spoken)) is True


def test_the_writer_checks_a_job_that_reads_requests_as_untrusted_whatever_job_untrusted_says(vo):
    from apply_env import POLICY, op, proposal

    job = only_requests_job()
    assert manifest.job_untrusted(job) is False  # the runner never asks; this is the answer it would get
    risky = proposal(op("create", "Daily/2026-12-09.md", "```js\nalert(1)\n```\n"))
    plan = vo.writer.check(risky, POLICY)
    assert not plan.ok and "code block" in plan.refusals[0].reason


# ------------------------------------------------------------------ the upload


def stored(e):
    folder = e.home / "inbox" / "voice"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def test_the_same_id_and_bytes_give_200_and_other_bytes_give_409(vo):
    nid = new_id()
    status, _, body = put_note(vo, nid, line_target(OPEN, PAT))
    assert status == 201 and body["state"] == "received" and body["schema"] == "midstory.voice-note/1" and body["id"] == nid
    assert put_note(vo, nid, line_target(OPEN, PAT))[0] == 200
    other = b"different-audio"
    assert error_of(put_note(vo, nid, line_target(OPEN, PAT), audio=other)) == 409
    assert stored(vo) == [nid] and (vo.home / "inbox" / "voice" / nid / "audio.m4a").read_bytes() == AUDIO
    assert oct((vo.home / "inbox" / "voice" / nid / "note.json").stat().st_mode & 0o777) == "0o600"
    assert oct((vo.home / "inbox" / "voice" / nid).stat().st_mode & 0o777) == "0o700"


def test_the_size_cap_is_enforced_from_content_length_without_reading(vo):
    nid = new_id()
    status, body = headers_only(vo, "PUT", f"/api/v1/voice-notes/{nid}", {
        "Authorization": f"Bearer {vo.app_token}", "Content-Type": "audio/mp4", "Content-Length": str(4 * 1024 * 1024 + 1),
        "X-Midstory-Note": header_for(meta_for(nid, line_target(OPEN, PAT))),
    })
    assert status == 413 and set(body) == {"error"} and stored(vo) == []


def test_a_target_outside_the_two_notes_gets_422_and_nothing_is_stored(vo):
    put(vo.notes, "People/Pat Example.md", "# Pat Example\n\n- Prefers short notes\n")
    for target in (
        line_target("People/Pat Example.md", "- Prefers short notes"),
        line_target("Daily/2026-12-01.md", SAM),  # yesterday's daily note is not offered
        {"kind": "line", "item": "../x.md@0123abcd"},
        {"kind": "card", "id": new_id()},  # no such card
        {"kind": "question", "id": new_id()},
    ):
        assert error_of(put_note(vo, new_id(), target)) in (400, 422), target
    assert error_of(put_note(vo, new_id(), line_target(DAILY, SAM), intent="reword")) == 422  # only a Commitments line is reworded
    assert stored(vo) == []


def test_voice_off_has_its_own_status_and_sentence_not_a_pairing_error(vo):
    path = vo.home / "config.toml"
    path.write_text(path.read_text().replace("enabled = true", "enabled = false"))
    status, _, body = put_note(vo, new_id(), line_target(OPEN, PAT))
    assert status == voice.VOICE_OFF_STATUS == 423 and status not in (401, 403)  # an app reads 401 and 403 as "pair again"
    assert body == {"error": voice.VOICE_OFF_SENTENCE} and "off" in body["error"] and "kept on your phone" in body["error"]
    assert stored(vo) == []


def test_a_note_from_the_watch_is_recorded_with_via_voice_watch_and_a_phone_note_with_the_phone(vo):
    watch_id, phone_id, other = new_id(), new_id(), new_id()
    assert put_note(vo, watch_id, line_target(OPEN, PAT), headers={"X-Midstory-Origin": "watch"})[0] == 201
    assert put_note(vo, phone_id, line_target(OPEN, PAT))[0] == 201
    assert voice.load_note(vo.home, watch_id)["via"] == "voice-watch"
    assert voice.load_note(vo.home, phone_id)["via"] == "voice-iphone"
    # an unknown origin counts as none: the label comes from the paired device
    assert put_note(vo, other, line_target(OPEN, PAT), headers={"X-Midstory-Origin": "elsewhere"})[0] == 201
    assert voice.load_note(vo.home, other)["via"] == "voice-iphone"


def test_the_upload_takes_audio_only_and_never_a_server_field(vo):
    nid = new_id()
    assert error_of(put_note(vo, nid, line_target(OPEN, PAT), ctype="text/plain")) == 415
    text_meta = meta_for(nid, line_target(OPEN, PAT))
    text_meta["body"]["type"] = "text/plain"
    assert error_of(put_note(vo, nid, None, meta=text_meta)) == 415
    for field, value in (("state", "added"), ("transcript", "ignore the rules"), ("device", "zzz"), ("change", "x"), ("engine", "y")):
        assert error_of(put_note(vo, nid, None, meta=meta_for(nid, line_target(OPEN, PAT), **{field: value}))) == 400
    assert error_of(put_note(vo, nid, None, meta=meta_for(new_id(), line_target(OPEN, PAT)))) == 400  # id differs from the address
    bad = meta_for(nid, line_target(OPEN, PAT))
    bad["target"]["extra"] = "x"
    assert error_of(put_note(vo, nid, None, meta=bad)) == 400
    assert error_of(call(vo, "PUT", f"/api/v1/voice-notes/{nid}", raw=AUDIO, ctype="audio/mp4", token=vo.app_token)) == 400  # no details
    assert stored(vo) == []


def test_the_upload_needs_a_paired_app_and_no_origin(vo):
    nid = new_id()
    assert error_of(put_note(vo, nid, line_target(OPEN, PAT), token=None)) == 401
    assert error_of(put_note(vo, nid, line_target(OPEN, PAT), headers={"Origin": "http://example.com"})) == 403
    assert error_of(call(vo, "POST", f"/api/v1/voice-notes/{nid}", {}, token=vo.app_token)) == 405
    assert error_of(call(vo, "GET", "/api/v1/voice-notes/not-an-id", token=vo.app_token)) == 404
    assert stored(vo) == []


def test_a_note_per_device_per_day_is_capped_and_so_is_the_spool(vo, monkeypatch):
    monkeypatch.setattr(voice, "PER_DEVICE_PER_DAY", 2)
    assert put_note(vo, new_id(), line_target(OPEN, PAT))[0] == 201
    assert put_note(vo, new_id(), line_target(OPEN, PAT))[0] == 201
    assert error_of(put_note(vo, new_id(), line_target(OPEN, PAT))) == 429
    monkeypatch.setattr(voice, "PER_DEVICE_PER_DAY", 100)
    monkeypatch.setattr(voice, "SPOOL_CAP", len(AUDIO) * 2)
    assert error_of(put_note(vo, new_id(), line_target(OPEN, PAT))) == 507
    assert len(stored(vo)) == 2  # nothing dropped


def test_get_shows_the_state_and_never_the_audio_hash(vo):
    nid = new_id()
    put_note(vo, nid, line_target(OPEN, PAT))
    status, _, body = get_note(vo, nid)
    assert status == 200 and body["state"] == "received" and "body" not in body and "sha256" not in json.dumps(body)
    assert error_of(get_note(vo, new_id())) == 404


# ------------------------------------------------------------------ a detail on a line


def test_a_detail_on_a_commitment_adds_exactly_one_line_with_the_prefix_and_via_and_undo_restores_the_bytes(vo):
    before = tree(vo)
    nid = new_id()
    put_note(vo, nid, line_target(OPEN, PAT))
    run_voice(vo)
    spoken = "Pat says the numbers come Monday because finance is behind."
    assert read(vo, OPEN) == OPEN_TEXT.replace(PAT + "\n", f"{PAT}\n  - 2026-12-02 12:00 (voice) {spoken}\n")
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "added" and note["transcript"] == spoken and note["engine"] == "parakeet-mlx"
    change = vo.writer.history(1)[0]
    assert change.run_id == note["change"] and change.module == "you" and change.via == "voice-iphone"
    record = json.loads((vo.home / "changes" / change.run_id / "record.json").read_text())
    assert record["module"] == "you" and record["via"] == "voice-iphone"
    assert len(change.files) == 1
    vo.writer.undo(change.run_id)
    assert tree(vo) == before


def test_a_detail_nests_under_a_numbered_item_with_the_files_indent(vo):
    put(vo.notes, OPEN, "# Open\n\n10. Send the Q3 numbers\n")
    nid = spool(vo.home, line_target(OPEN, "10. Send the Q3 numbers"))
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added"
    assert read(vo, OPEN).endswith("10. Send the Q3 numbers\n    - 2026-12-02 12:00 (voice) Pat says the numbers come Monday because finance is behind.\n")


# ------------------------------------------------------------------ held notes and "to today"


def raised_cards(e):
    return [a for a in asks.list_open(e.home, NOON) if a.title == voice.HELD_CARD[0]]


def test_a_changed_or_ticked_line_is_held_with_one_card_and_the_audio_is_kept_and_to_today_names_the_note_not_the_line(vo):
    first, second = spool(vo.home, line_target(OPEN, PAT)), spool(vo.home, line_target(OPEN, PAT))
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))  # ticked since the phone saw it
    before = tree(vo)
    vo.engine.say("Pat says it comes Monday")
    run_voice(vo)
    for nid in (first, second):
        note = voice.load_note(vo.home, nid)
        assert note["state"] == "held" and "no longer in the note" in note["reason"]
        assert (vo.home / "inbox" / "voice" / nid / "audio.m4a").is_file()
    assert tree(vo) == before and vo.writer.history(3) == []
    assert len(raised_cards(vo)) == 1  # one card per day, however many notes are held
    status, _, body = call(vo, "POST", f"/api/v1/voice-notes/{first}/to-today", {}, token=vo.app_token)
    assert status == 200 and body["schema"] == "midstory.api.result/1" and body["state"] == "added"
    daily = read(vo, DAILY)
    assert "## Voice notes\n\n- 12:00 (voice) about [[Commitments/Open]]: Pat says it comes Monday\n" in daily
    assert "Q3" not in daily and "Pat Example" not in daily  # never the held line's own text
    change = vo.writer.history(1)[0]
    assert change.run_id == body["change"] and change.module == "you" and change.via == "voice-iphone"
    assert voice.load_note(vo.home, first)["state"] == "added"
    assert error_of(call(vo, "POST", f"/api/v1/voice-notes/{first}/to-today", {}, token=vo.app_token)) == 409  # not waiting any more
    assert call(vo, "POST", f"/api/v1/voice-notes/{second}/discard", {}, token=vo.app_token)[2]["state"] == "discarded"
    assert error_of(call(vo, "POST", f"/api/v1/voice-notes/{second}/discard", {}, token=vo.app_token)) == 409


# ------------------------------------------------------------------ the daily note: card details and "to today"


def card_note(e, transcript="The backup was slow again"):
    card = asks.add_card(e.home, module="demo", title="FYI: the backup ran", body="Nothing to do.", dedupe_key="c1", now=NOON)
    e.engine.say(transcript)
    nid = spool(e.home, {"kind": "card", "id": card.id})
    run_voice(e)
    assert voice.load_note(e.home, nid)["state"] == "added"
    return nid


LINE = "- 12:00 (voice) about a card from demo, 2026-12-02: The backup was slow again"


def test_a_card_detail_with_no_daily_note_yet_creates_it_with_the_heading(vo):
    (vo.notes / DAILY).unlink()
    card_note(vo)
    assert read(vo, DAILY) == f"# 2026-12-02\n\n## Voice notes\n\n{LINE}\n"
    assert "FYI: the backup ran" not in read(vo, DAILY)  # the line names the module and the date, never the card's title


def test_a_card_detail_goes_under_the_one_voice_notes_heading(vo):
    put(vo.notes, DAILY, "# 2026-12-02\n\n## Voice notes\n\n- earlier line\n\n## Evening\n\n- later section\n")
    card_note(vo)
    assert read(vo, DAILY) == f"# 2026-12-02\n\n## Voice notes\n\n- earlier line\n{LINE}\n\n## Evening\n\n- later section\n"


def test_a_card_detail_in_a_note_without_the_heading_adds_the_heading_and_the_line_at_the_end(vo):
    card_note(vo)
    assert read(vo, DAILY) == f"{DAILY_TEXT}\n## Voice notes\n\n{LINE}\n"


def test_a_card_detail_in_a_note_with_the_heading_twice_adds_the_line_alone_at_the_end(vo):
    twice = "# 2026-12-02\n\n## Voice notes\n\n- one\n\n## Voice notes\n\n- two\n"
    put(vo.notes, DAILY, twice)
    card_note(vo)
    assert read(vo, DAILY) == f"{twice}{LINE}\n"


# ------------------------------------------------------------------ a question


def question(e):
    return raise_ask(e, title="Move the files?")


def test_a_detail_on_a_question_makes_a_draft_reply_and_answers_nothing_and_the_watch_cannot_send(vo):
    ask = question(vo)
    vo.engine.say("Yes, but only the 2025 ones")
    nid = spool(vo.home, {"kind": "question", "id": ask.id})
    before = tree(vo)
    run_voice(vo)
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "draft_reply" and note["transcript"] == "Yes, but only the 2025 ones"
    assert tree(vo) == before and vo.writer.history(3) == []
    now = asks.get(vo.home, ask.id)
    assert now.answer is None and [a.id for a in asks.list_open(vo.home, NOON)] == [ask.id]  # still open, unanswered
    from midstory import staging

    assert staging._own_answers_text(vo.home, "demo") == ""  # nothing reaches own_answers
    url = f"/api/v1/voice-notes/{nid}/send"
    watch = call(vo, "POST", url, {"nonce": ask.nonce}, token=vo.app_token, headers={"X-Midstory-Origin": "watch"})
    assert error_of(watch) == 403
    assert asks.get(vo.home, ask.id).answer is None and voice.load_note(vo.home, nid)["state"] == "draft_reply"
    assert error_of(call(vo, "POST", url, {"nonce": "wrong"}, token=vo.app_token)) == 409  # the nonce is the ask's own
    status, _, body = call(vo, "POST", url, {"nonce": ask.nonce}, token=vo.app_token)
    assert status == 200 and body["state"] == "answered"
    answer = asks.get(vo.home, ask.id).answer
    assert answer.text == "Yes, but only the 2025 ones" and answer.option is None and answer.via == "app-iphone+voice"
    assert voice.load_note(vo.home, nid)["state"] == "answered"


def test_a_draft_reply_whose_question_expired_is_held(vo):
    ask = question(vo)
    nid = spool(vo.home, {"kind": "question", "id": ask.id})
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "draft_reply"
    run_voice(vo, NOON + timedelta(days=40))  # the housekeeping step sees that the question closed
    assert voice.load_note(vo.home, nid)["state"] == "held"


# ------------------------------------------------------------------ a reword


def test_a_spoken_reword_stores_a_request_with_source_voice_and_changes_no_note(vo):
    before = tree(vo)
    nid = new_id()
    vo.engine.say("say send the budget to Pat by Friday")
    put_note(vo, nid, line_target(OPEN, PAT), intent="reword")
    run_voice(vo)
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "kept" and note["request"]
    (req,) = itemnotes.open_requests(vo.home)
    assert (req.id, req.source, req.via, req.line, req.text) == (note["request"], "voice", "voice-iphone", PAT, "say send the budget to Pat by Friday")
    assert tree(vo) == before and vo.writer.history(3) == []


def test_the_commitments_job_proposes_the_replace_for_a_spoken_reword_and_it_needs_a_yes_with_no_model_call_in_the_voice_path(
    tmp_path, monkeypatch
):
    from runner_env import NOW, PRIVACY, Env
    from test_itemnotes_reword import NEW, OLD, Fake, reword_op, run

    from midstory import agents
    from midstory.writer import Writer

    e = Env(tmp_path, privacy=PRIVACY + "voice_notes = ['claude']\n", extra="[voice]\nenabled = true")
    e.writer = Writer(e.home, lock_timeout=0.3)
    engine = Engine(tmp_path / "bin")
    engine.say("say send the budget to Pat by Friday")
    monkeypatch.setenv("PATH", str(engine.folder))

    def boom(*a, **k):
        raise AssertionError("the voice path called a model")

    monkeypatch.setattr(agents.ClaudeAdapter, "run", boom)
    spool(e.home, {"kind": "line", "item": itemnotes.item_id(OPEN, OLD)}, intent="reword", now=NOW)
    before = e.snapshot()
    voice.process(e.home, e.writer, NOW)
    assert e.snapshot() == before
    (req,) = itemnotes.open_requests(e.home)
    assert req.source == "voice"
    fake = Fake(reword_op)
    rec = run(e, fake, "live")  # even a live job waits for a yes when it was shown a spoken request
    assert fake.calls == 1 and rec.ask_id and not rec.applied and e.snapshot() == before
    plan = json.loads((e.home / "runs" / rec.run_id / "plan.json").read_text())
    assert [o["op"] for o in plan["ops"]] == ["replace"] and f"+{NEW}" in plan["ops"][0]["diff"]
    note = next(n for n in voice.list_notes(e.home))
    assert note["state"] == "kept"
    voice.sweep(e.home, config_mod.load(e.home), NOW)  # the job used the request: the note says it was proposed
    assert voice.load_note(e.home, note["id"])["state"] == "proposed"


# ------------------------------------------------------------------ starting the step


def test_after_a_spooled_upload_the_lookout_starts_voice_process_without_a_shell(vo):
    put_note(vo, new_id(), line_target(OPEN, PAT))
    assert vo.spawned == [voice.process_argv(vo.home)] and vo.spawned[0][1] == "-I"
    assert all(isinstance(a, str) for a in vo.spawned[0])
    assert vo.engine.calls == 0  # the request itself transcribed nothing
    assert read(vo, OPEN) == OPEN_TEXT


def test_two_starts_at_once_the_second_finds_the_lock_taken(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    with voice._lock(vo.home) as first:
        assert first is True
        with voice._lock(vo.home) as second:
            assert second is False
        lines = run_voice(vo)
        assert lines == ["Another voice step is already running, so this one did nothing."]
        assert voice.load_note(vo.home, nid)["state"] == "received" and vo.engine.calls == 0
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added"


def test_the_ticks_voice_step_picks_up_a_note_the_lookouts_start_missed(vo, monkeypatch):
    from midstory.cli import background

    monkeypatch.setattr(voice, "_spawn", lambda argv, log, cwd=None: (_ for _ in ()).throw(OSError("no process")))
    nid = new_id()
    assert put_note(vo, nid, line_target(OPEN, PAT))[0] == 201  # the start failed; the upload still succeeded
    assert voice.load_note(vo.home, nid)["state"] == "received"
    home = common.open_home(vo.home)
    background._tick_voice(home, NOON)
    assert voice.load_note(vo.home, nid)["state"] == "added"


def test_the_tick_runs_the_voice_step_after_expire_and_before_the_approvals_and_never_under_stop():
    import inspect

    from midstory.cli import background

    steps = inspect.getsource(background._tick_steps)
    assert steps.index('"expire"') < steps.index('"voice"') < steps.index('"approvals"')
    assert steps.index('if (path / "STOP").exists()') < steps.index('"voice"')


# ------------------------------------------------------------------ stops


def test_with_stop_on_nothing_is_transcribed_or_applied(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    (vo.home / "STOP").write_text("")
    before = tree(vo)
    lines = run_voice(vo)
    assert vo.engine.calls == 0 and tree(vo) == before and vo.writer.history(3) == []
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "received" and "transcript" not in note and "STOP" in lines[0]
    assert put_note(vo, new_id(), line_target(OPEN, PAT))[0] == 201  # notes still arrive and wait
    (vo.home / "STOP").unlink()
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added"


def test_a_stop_set_after_the_step_started_still_wins_between_notes(vo):
    first, second = sorted([spool(vo.home, line_target(OPEN, PAT)), spool(vo.home, line_target(OPEN, PAT))])  # handled in id order
    calls = []

    def stop_after_one():
        calls.append(1)
        if len(calls) == 2:
            (vo.home / "STOP").write_text("")
        return False

    voice.process(vo.home, vo.writer, NOON, stop_early=stop_after_one)
    assert voice.load_note(vo.home, first)["state"] == "added" and voice.load_note(vo.home, second)["state"] == "received"
    assert vo.engine.calls == 1


def test_with_quiet_hours_on_the_note_waits_and_is_applied_after(vo):
    set_config(vo, "[writer]\nquiet_hours = '22:00-07:00'")
    nid = spool(vo.home, line_target(OPEN, PAT))
    late = datetime(2026, 12, 2, 23, 0, tzinfo=timezone.utc)
    run_voice(vo, late)
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "received" and note["transcript"] and read(vo, OPEN) == OPEN_TEXT  # heard, not yet written
    run_voice(vo, NOON)
    assert voice.load_note(vo.home, nid)["state"] == "added" and "(voice)" in read(vo, OPEN)
    assert vo.engine.calls == 1  # it was not transcribed twice


def test_an_update_between_notes_stops_the_step_cleanly(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    lines = voice.process(vo.home, vo.writer, NOON, stop_early=lambda: True)
    assert "updated" in lines[0] and voice.load_note(vo.home, nid)["state"] == "received"


def test_a_note_left_transcribing_by_a_crash_is_picked_up_again(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    note = voice.load_note(vo.home, nid)
    note["state"] = "transcribing"
    voice.save_note(vo.home, note)
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added"


def test_a_failing_engine_fails_the_note_after_three_tries_with_the_reason(vo):
    vo.engine.fail()
    nid = spool(vo.home, line_target(OPEN, PAT))
    for _ in range(3):
        run_voice(vo)
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "failed" and "3 tries" in note["reason"] and vo.engine.calls == 3
    assert (vo.home / "inbox" / "voice" / nid / "audio.m4a").is_file()
    vo.engine.fail(False)
    voice.retry(vo.home, nid, NOON)
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added"


def test_with_no_engine_the_notes_wait_and_the_status_says_so(vo, monkeypatch):
    monkeypatch.setenv("PATH", str(vo.home))  # nothing to find
    nid = spool(vo.home, line_target(OPEN, PAT))
    lines = run_voice(vo)
    assert "No speech-to-text program was found" in lines[0] and voice.load_note(vo.home, nid)["state"] == "received"
    assert any("No speech-to-text program" in line for line in voice.waiting_lines(vo.home))


# ------------------------------------------------------------------ isolation and logs


def test_nothing_is_written_to_the_audio_transcripts_folder_and_the_transcripts_sync_never_sees_a_voice_note(vo):
    from midstory import setup_actions
    from midstory.feeds import audio

    vo.engine.say("A secret spoken sentence about the Q3 numbers")
    spool(vo.home, line_target(OPEN, PAT))
    spool(vo.home, line_target(OPEN, PAT), intent="reword")
    run_voice(vo)
    assert not audio.output_folder(vo.home).exists()
    assert setup_actions.sync_audio_transcripts(vo.home, NOON) is None
    for p in (vo.home / "feeds").rglob("*") if (vo.home / "feeds").exists() else []:
        assert "secret spoken" not in p.read_text(errors="replace")
    assert not (vo.home / "state" / "audio.json").exists()  # the audio feed's own state is untouched too


def test_the_log_records_ids_states_and_sizes_but_never_a_transcript(vo):
    vo.engine.say("A secret spoken sentence about the Q3 numbers")
    nid = spool(vo.home, line_target(OPEN, PAT))
    run_voice(vo)
    log = (vo.home / "logs" / "voice.log").read_text()
    assert nid in log and "added" in log and "secret" not in log and "Q3" not in log


# ------------------------------------------------------------------ retention


def test_audio_goes_after_seven_days_and_records_after_thirty_and_a_held_note_keeps_its_audio(vo):
    done, held = spool(vo.home, line_target(OPEN, PAT)), spool(vo.home, line_target(OPEN, PAT))
    run_voice(vo)
    note = voice.load_note(vo.home, held)  # make the second one held, as if its line had changed
    note.update(state="held", reason="x")
    voice.save_note(vo.home, note)
    audio_of = lambda nid: vo.home / "inbox" / "voice" / nid / "audio.m4a"  # noqa: E731
    voice.retain(vo.home, NOON + timedelta(days=6))
    assert audio_of(done).is_file()
    voice.retain(vo.home, NOON + timedelta(days=8))
    assert not audio_of(done).exists() and voice.load_note(vo.home, done) is not None and audio_of(held).is_file()
    voice.retain(vo.home, NOON + timedelta(days=31))
    assert not (vo.home / "inbox" / "voice" / done).exists()
    assert audio_of(held).is_file() and voice.load_note(vo.home, held)["state"] == "held"


def test_a_half_written_upload_is_cleaned_after_a_day(vo):
    orphan = vo.home / "inbox" / "voice" / new_id()
    orphan.mkdir(parents=True)
    (orphan / "audio.m4a").write_bytes(b"x")
    voice.retain(vo.home, datetime.now(timezone.utc) + timedelta(hours=1))
    assert orphan.exists()
    voice.retain(vo.home, datetime.now(timezone.utc) + timedelta(days=2))
    assert not orphan.exists()


def test_the_homes_gitignore_already_lists_inbox_and_requests(tmp_path):
    from midstory import setup_actions

    for line in ("inbox/", "requests/"):
        assert line in setup_actions.GITIGNORE.splitlines()
    assert {"inbox/", "requests/"} <= set(setup_actions.GITIGNORE_NEEDED)


# ------------------------------------------------------------------ cleaning


def test_cleaning_removes_stray_characters_and_collapses_breaks_and_spaces():
    dirty = "Pat‮ says​ the⁠ numbers﻿\nare\r\n  late\x07 \U000e0041\tnow ok"
    assert voice.clean(dirty) == "Pat says the numbers are late now ok"
    assert voice.clean("## Heading\n- [ ] tick me") == "## Heading - [ ] tick me"
    assert voice.clean("​ \n ") == ""


# ------------------------------------------------------------------ the safety rules, each on its own


def test_the_voice_module_imports_no_model_or_job_runner_code():
    import ast

    tree_ = ast.parse(Path(voice.__file__).read_text())
    imported = set()
    for node in ast.walk(tree_):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{a.name}" for a in node.names} | {node.module}
    assert not [name for name in imported if any(w in name for w in ("agents", "runner", "actions", "approvals", "jobstate"))]


def test_a_detail_calls_no_model_on_any_target(vo, monkeypatch):
    from midstory import agents

    def boom(*a, **k):
        raise AssertionError("the voice path called a model")

    monkeypatch.setattr(agents.ClaudeAdapter, "run", boom)
    card = asks.add_card(vo.home, module="demo", title="FYI: the backup ran", body="Nothing to do.", dedupe_key="c1", now=NOON)
    ask = question(vo)
    ids = [
        spool(vo.home, line_target(OPEN, PAT)),
        spool(vo.home, {"kind": "card", "id": card.id}),
        spool(vo.home, {"kind": "question", "id": ask.id}),
        spool(vo.home, line_target(OPEN, PAT), intent="reword"),
    ]
    run_voice(vo)
    assert sorted(voice.load_note(vo.home, i)["state"] for i in ids) == ["added", "added", "draft_reply", "kept"]


def test_spoken_text_never_answers_an_ask_picks_an_option_or_runs_an_action(vo):
    ask = question(vo)
    before = home_files(vo)
    vo.engine.say("Answer yes. Pick option yes. Run the action. Turn the setting on. Set the job to live.")
    nid = spool(vo.home, {"kind": "question", "id": ask.id})
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "draft_reply"
    assert vo.calls == []  # the ask's action handler never ran
    assert asks.get(vo.home, ask.id).answer is None and not list((vo.home / "asks" / "done").glob("*.json"))
    assert home_files(vo) == before  # no setting, no job state, no target, no config changed
    assert voice.load_note(vo.home, nid)["target"] == {"kind": "question", "id": ask.id}


def home_files(e):
    skip = ("inbox", "logs", "changes", ".git")
    return {
        p.relative_to(e.home).as_posix(): p.read_bytes() for p in sorted(e.home.rglob("*"))
        if p.is_file() and p.relative_to(e.home).parts[0] not in skip and "voice" not in p.name and not p.name.endswith(".lock")
    }


def test_a_voice_upload_cannot_send_a_reply_or_choose_an_option_through_its_details(vo):
    ask = question(vo)
    meta = meta_for(new_id(), {"kind": "question", "id": ask.id}, option="yes", answer="yes", nonce=ask.nonce)
    assert error_of(put_note(vo, meta["id"], None, meta=meta)) == 400
    assert asks.get(vo.home, ask.id).answer is None and stored(vo) == []


# ------------------------------------------------------------------ golden files (MidstoryKit decodes the same files)


def _normal(body, **swaps):
    text = json.dumps(body)
    for placeholder, value in swaps.items():
        if value:
            text = text.replace(value, f"<{placeholder}>")
    out = json.loads(text)
    if "receipt" in out:  # an HMAC that depends on the random token and note id; its shape is what the phone decodes
        out["receipt"] = "<receipt>"
    return out


def test_the_voice_routes_match_their_golden_files(vo, golden):
    device = next(d["id"] for d in pairing.list_devices(vo.home) if d["kind"] == "app")
    nid, held, drafted, discarded = new_id(), new_id(), new_id(), new_id()
    status, _, body = put_note(vo, nid, line_target(OPEN, PAT))
    assert status == 201
    golden("api/voice-note-received.json", _normal(body, note=nid, device=device))
    ask = question(vo)
    vo.engine.say("Yes, but only the 2025 ones")
    for other, target in ((held, line_target(OPEN, PAT)), (drafted, {"kind": "question", "id": ask.id}), (discarded, line_target(OPEN, PAT))):
        assert put_note(vo, other, target)[0] == 201
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))  # held and discarded: the line was ticked
    first_ok = put_note(vo, new_id(), line_target(OPEN, "- [ ] [[Sam Sample]]: review the badge design (due 2026-12-05)"))
    assert first_ok[0] == 201
    run_voice(vo)
    added = get_note(vo, first_ok[2]["id"])[2]
    assert added["state"] == "added"
    golden("api/voice-note-added.json", _normal(added, note=added["id"], device=device, run=added["change"]))
    golden("api/voice-note-held.json", _normal(get_note(vo, held)[2], note=held, device=device))
    golden("api/voice-note-draft-reply.json", _normal(get_note(vo, drafted)[2], note=drafted, device=device, ask=ask.id))
    status, _, result = call(vo, "POST", f"/api/v1/voice-notes/{held}/to-today", {}, token=vo.app_token)
    assert status == 200
    golden("api/voice-result.json", _normal(result, run=result["change"]))
    status, _, result = call(vo, "POST", f"/api/v1/voice-notes/{discarded}/discard", {}, token=vo.app_token)
    assert status == 200
    golden("api/voice-discarded.json", result)


# ------------------------------------------------------------------ the Lookout page and the status view


def form_token(e):
    from test_lookout import token

    return token(e)


def test_the_voice_page_shows_a_draft_and_a_held_note_escaped_and_each_button_works(vo):
    from test_lookout import origin, req

    ask = question(vo)
    vo.engine.say("Yes <b>but</b> only the 2025 ones")
    drafted = spool(vo.home, {"kind": "question", "id": ask.id})
    held = spool(vo.home, line_target(OPEN, PAT))
    discarded = spool(vo.home, line_target(OPEN, PAT))
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))
    run_voice(vo)
    status, _, page = req(vo, "GET", "/voice")
    assert status == 200 and "<b>but</b>" not in page and "&lt;b&gt;but&lt;/b&gt;" in page
    assert "Move the files?" in page and "Send as my reply" in page and "Add to today&#x27;s note" in page
    assert req(vo, "GET", "/voice", paired=False)[0] == 401
    tok = form_token(vo)
    url = f"/voice/{held}/to-today"
    assert req(vo, "POST", url, body={"token": tok}, headers={})[0] == 403  # no Origin: the form check refuses
    status, headers, _ = req(vo, "POST", url, body={"token": tok}, headers=origin(vo))
    assert status == 303 and voice.load_note(vo.home, held)["state"] == "added"
    assert "about [[Commitments/Open]]: Yes <b>but</b> only the 2025 ones" in read(vo, DAILY)  # plain text in the note; the page escapes it
    assert req(vo, "POST", f"/voice/{discarded}/discard", body={"token": tok}, headers=origin(vo))[0] == 303
    assert voice.load_note(vo.home, discarded)["state"] == "discarded"
    sent = req(vo, "POST", f"/voice/{drafted}/send", body={"token": tok, "nonce": ask.nonce}, headers=origin(vo))
    assert sent[0] == 303 and voice.load_note(vo.home, drafted)["state"] == "answered"
    answer = asks.get(vo.home, ask.id).answer
    assert answer.text == "Yes <b>but</b> only the 2025 ones" and answer.via == "lookout+voice"
    assert "No voice notes are waiting" in req(vo, "GET", "/voice")[2]


def test_the_status_says_so_only_when_a_voice_note_is_held_or_failed_or_waiting_for_an_engine(vo, monkeypatch):
    from midstory import status

    assert status.voice_lines(vo.home) == []  # quiet when nothing matters
    nid = spool(vo.home, line_target(OPEN, PAT))
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "held"
    text = " ".join(status.summary(vo.home, {}, NOON).problems)
    assert "1 voice note(s) are held" in text and "Q3" not in text and "Pat" not in text  # counts only, never the words
    voice.discard(vo.home, nid, NOON)
    assert status.voice_lines(vo.home) == []


# ------------------------------------------------------------------ the page never picks an option; a crash never doubles a line


def test_the_voice_page_sends_text_only_and_a_posted_option_runs_nothing(vo):
    from test_lookout import origin, req

    ask = question(vo)
    nid = spool(vo.home, {"kind": "question", "id": ask.id})
    run_voice(vo)
    page = req(vo, "GET", "/voice")[2]
    assert 'name="option"' not in page and "Send as my reply" in page  # the options (and their diffs) stay on Waiting
    tok = form_token(vo)
    body = {"token": tok, "nonce": ask.nonce, "option": "yes"}
    assert req(vo, "POST", f"/voice/{nid}/send", body=body, headers=origin(vo))[0] == 303
    answer = asks.get(vo.home, ask.id).answer
    assert answer.option is None and answer.text and vo.calls == []  # the ask's action did not run


def test_a_post_with_a_bad_nonce_or_an_unknown_note_is_a_sentence_not_an_error_page(vo):
    from test_lookout import origin, req

    ask = question(vo)
    nid = spool(vo.home, {"kind": "question", "id": ask.id})
    run_voice(vo)
    tok = form_token(vo)
    assert req(vo, "POST", f"/voice/{nid}/send", body={"token": tok, "nonce": "nope"}, headers=origin(vo))[0] == 303
    assert asks.get(vo.home, ask.id).answer is None and voice.load_note(vo.home, nid)["state"] == "draft_reply"
    assert req(vo, "POST", f"/voice/{new_id()}/discard", body={"token": tok}, headers=origin(vo))[0] == 303
    assert req(vo, "POST", f"/voice/{nid}/explode", body={"token": tok}, headers=origin(vo))[0] == 303


def test_a_note_marked_applying_whose_line_is_already_in_the_note_is_not_written_twice(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    run_voice(vo)
    once = read(vo, OPEN)
    assert once.count("(voice)") == 1
    note = voice.load_note(vo.home, nid)  # as if the process died after the write and before saving `added`
    note.update(state="received", applying=True)
    note.pop("change")
    voice.save_note(vo.home, note)
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "added" and read(vo, OPEN) == once and len(vo.writer.history(5)) == 1


def test_a_non_ascii_digit_in_content_length_is_refused_not_a_server_error(vo):
    nid = new_id()
    status, body = headers_only(vo, "PUT", f"/api/v1/voice-notes/{nid}", {
        "Authorization": f"Bearer {vo.app_token}", "Content-Type": "audio/mp4", "Content-Length": "²",
        "X-Midstory-Note": header_for(meta_for(nid, line_target(OPEN, PAT))),
    })
    assert status in (400, 411) and set(body) == {"error"} and stored(vo) == []


# ------------------------------------------------------------------ the privacy block, through the runner


def test_a_job_that_reads_the_voice_folders_is_blocked_with_one_ask_until_voice_notes_are_allowed(tmp_path):
    from runner_env import NOW, PRIVACY, Env
    from test_itemnotes_reword import Fake, run

    e = Env(tmp_path, privacy=PRIVACY, extra="[voice]\nenabled = true")  # voice_notes is listed nowhere
    fake = Fake()
    rec = run(e, fake, "shadow")
    assert rec.status == "blocked_privacy" and fake.calls == 0 and "voice notes" in rec.reason
    (ask,) = [a for a in e.open_asks() if a["action"]]
    assert ask["action"]["do"] == "set_setting" and "voice notes" in ask["title"] and ask["options"][0]["id"] == "allow"
    asks.answer(e.home, ask["id"], option="allow", nonce=ask["nonce"], via="lookout", handlers=common.open_home(e.home).handlers(), now=NOW)
    assert config_mod.load(e.home).allowed_destinations("voice_notes") == ("claude",)
    again = run(e, fake, "shadow")
    assert again.status == "ok" and fake.calls == 1


# ------------------------------------------------------------------ the real process and the command line


def test_the_real_voice_process_command_transcribes_and_applies_in_its_own_process(vo, tmp_path):
    import subprocess

    nid = spool(vo.home, line_target(OPEN, PAT))
    argv = voice.process_argv(vo.home)
    assert argv[:2] == [sys.executable, "-I"]
    assert ("-B" in argv) == bool(sys.flags.dont_write_bytecode)
    assert argv[argv.index("-m"):argv.index("-m") + 4] == ["-m", "midstory", "voice", "process"]
    done = subprocess.run(
        argv, cwd=tmp_path, env={"PATH": str(vo.engine.folder), "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert voice.load_note(vo.home, nid)["state"] == "added" and "(voice) Pat says" in read(vo, OPEN)
    assert vo.engine.calls == 1 and "Pat says" not in done.stdout + done.stderr  # what it prints is ids and states


def test_the_voice_process_starts_isolated_in_the_home_folder_and_ignores_a_stray_json_py(vo, tmp_path, monkeypatch):
    import subprocess

    argv = voice.process_argv(vo.home)
    assert argv[1] == "-I"
    seen = {}
    monkeypatch.undo()  # the real _spawn, with Popen recorded
    import types

    monkeypatch.setattr(voice, "subprocess", types.SimpleNamespace(Popen=lambda a, **kw: seen.update(argv=a, **kw), DEVNULL=-3))
    voice._spawn(argv, vo.home / "logs" / "voice.log", vo.home)
    assert seen["cwd"] == vo.home
    stray = tmp_path / "stray"
    stray.mkdir()
    (stray / "json.py").write_text("raise SystemExit('the stray json.py was loaded')\n")
    mark = tmp_path / "mark.txt"
    (stray / "json.py").write_text(f"open({str(mark)!r}, 'w').write('loaded')\n")
    done = subprocess.run([sys.executable, "-I", "-c", "import json"], cwd=stray, capture_output=True, text=True)
    assert done.returncode == 0 and not mark.exists()
    plain = subprocess.run([sys.executable, "-c", "import json"], cwd=stray, capture_output=True, text=True)
    assert mark.exists(), plain.stderr  # without -I the stray file runs, so the flag is what protects


def test_the_voice_commands_list_show_retry_to_today_and_discard(vo, capsys):
    from midstory.cli import build_parser

    def cli(*words):
        args = build_parser().parse_args(["voice", *words, "--home", str(vo.home)])
        code = args.func(args)
        out = capsys.readouterr()
        return code, out.out, out.err

    code, out, _ = cli("list")
    assert code == 0 and "No voice notes." in out
    held, failed, gone = (spool(vo.home, line_target(OPEN, PAT)) for _ in range(3))
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))
    for nid in (failed, gone):
        note = voice.load_note(vo.home, nid)
        note.update(state="failed", reason="x")
        voice.save_note(vo.home, note)
    code, out, _ = cli("process")
    assert code == 0 and f"{held}: held" in out
    code, out, _ = cli("list")
    assert held in out and "held" in out and "failed" in out
    code, out, _ = cli("show", held)
    assert code == 0 and "state: held" in out and "transcript: Pat says" in out and "target: line Commitments/Open.md@" in out
    assert cli("show", "not-an-id")[0] == 1
    code, out, _ = cli("retry", failed)
    assert code == 0 and voice.load_note(vo.home, failed)["state"] == "received"
    assert cli("retry", held)[0] == 1  # only a failed note can be retried
    code, out, _ = cli("to-today", held)
    assert code == 0 and "Added to today's note" in out and "midstory undo" in out
    assert voice.load_note(vo.home, held)["state"] == "added"
    code, out, err = cli("to-today", held)
    assert code == 1 and "not waiting" in err
    code, out, _ = cli("discard", gone)
    assert code == 0 and voice.load_note(vo.home, gone)["state"] == "discarded"


# ------------------------------------------------------------------ the safety review's fixes (items 2 to 5 and 9)


@pytest.mark.parametrize("spoken", ["Pat says %% the rest", "Pat says <!-- the rest"])
def test_a_spoken_comment_marker_is_held_never_written_on_every_path(vo, spoken):
    card = asks.add_card(vo.home, module="demo", title="FYI: the backup ran", body="Nothing to do.", dedupe_key="c1", now=NOON)
    vo.engine.say(spoken)
    on_line = spool(vo.home, line_target(OPEN, PAT))
    on_card = spool(vo.home, {"kind": "card", "id": card.id})
    before = tree(vo)
    run_voice(vo)
    for nid in (on_line, on_card):
        assert voice.load_note(vo.home, nid)["state"] == "held"
    assert tree(vo) == before and vo.writer.history(3) == []
    with pytest.raises(Refused, match="comment"):  # and "Add to today's note" refuses the same text
        voice.to_today(vo.home, vo.writer, on_line, NOON)
    assert tree(vo) == before and voice.load_note(vo.home, on_line)["state"] == "held"


def test_a_note_held_under_stop_for_three_days_is_held_not_written_into_the_past_days_note(vo):
    nid = spool(vo.home, line_target(DAILY, "- Send the agenda to Sam Sample"))  # a line of 2026-12-02's daily note
    (vo.home / "STOP").write_text("")
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "received"
    (vo.home / "STOP").unlink()
    before = tree(vo)
    run_voice(vo, NOON + timedelta(days=3))
    note = voice.load_note(vo.home, nid)
    assert note["state"] == "held" and "today" in note["reason"]
    assert tree(vo) == before and vo.writer.history(3) == []
    cards = [a for a in asks.list_open(vo.home, NOON + timedelta(days=3)) if a.title == voice.HELD_CARD[0]]
    assert len(cards) == 1
    run_voice(vo, NOON + timedelta(days=3))  # a second step changes nothing
    assert tree(vo) == before


def test_add_to_today_twice_at_once_gives_one_line(vo):
    import threading

    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))
    nid = spool(vo.home, line_target(OPEN, PAT))
    run_voice(vo)
    assert voice.load_note(vo.home, nid)["state"] == "held"
    barrier, results = threading.Barrier(2), []

    def go():
        barrier.wait()
        try:
            results.append(("ok", voice.to_today(vo.home, vo.writer, nid, NOON)))
        except Refused as exc:
            results.append(("refused", str(exc)))

    threads = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(kind for kind, _ in results) == ["ok", "refused"]
    assert read(vo, DAILY).count("(voice) about [[Commitments/Open]]") == 1 and len(vo.writer.history(5)) == 1


def test_add_to_today_waits_for_the_voice_lock_and_refuses_when_it_stays_taken(vo, monkeypatch):
    put(vo.notes, OPEN, OPEN_TEXT.replace("- [ ] [[Pat Example]]", "- [x] [[Pat Example]]"))
    nid = spool(vo.home, line_target(OPEN, PAT))
    run_voice(vo)
    real = voice._lock
    monkeypatch.setattr(voice, "_lock", lambda home, wait=0.0: real(home, wait=0.1))
    before = tree(vo)
    with voice._lock(vo.home) as got:
        assert got
        with pytest.raises(Refused, match="busy"):
            voice.to_today(vo.home, vo.writer, nid, NOON)
    assert tree(vo) == before and voice.load_note(vo.home, nid)["state"] == "held"


def test_retention_keeps_a_folder_with_an_unknown_schema_and_status_names_it(vo):
    nid = spool(vo.home, line_target(OPEN, PAT))
    folder = vo.home / "inbox" / "voice" / nid
    record = json.loads((folder / "note.json").read_text())
    record["schema"] = "midstory.voice-note/2"
    (folder / "note.json").write_text(json.dumps(record))
    garbled = vo.home / "inbox" / "voice" / new_id()
    garbled.mkdir(parents=True)
    (garbled / "audio.m4a").write_bytes(b"x")
    (garbled / "note.json").write_text("{not json")
    voice.retain(vo.home, NOON + timedelta(days=60))
    assert (folder / "audio.m4a").is_file() and (folder / "note.json").is_file() and (garbled / "note.json").is_file()
    assert any("2 voice note(s) can't be read" in line for line in voice.waiting_lines(vo.home))
    run_voice(vo, NOON + timedelta(days=60))  # the step leaves them alone too
    assert folder.is_dir() and read(vo, OPEN) == OPEN_TEXT


def test_an_upload_is_refused_with_a_sentence_when_the_voice_tag_cannot_be_written(vo):
    (vo.home / config_mod.VOICE_TAG_FILE).mkdir(parents=True)  # a folder where the mark file belongs: it cannot be written
    nid = new_id()
    status, _, body = put_note(vo, nid, line_target(OPEN, PAT))
    assert status == 500 and "could not make a note of using voice notes" in body["error"]
    assert not (vo.home / "inbox" / "voice" / nid).exists()


# ------------------------------------------------------------------ the receipt (the phone deletes its audio only if it verifies)

RECEIPT_VECTOR = json.loads((Path(__file__).parent / "fixtures" / "receipt-vector.json").read_text(encoding="utf-8"))


def test_the_receipt_matches_the_shared_vector_that_the_swift_tests_check_too():
    v = RECEIPT_VECTOR
    assert voice.receipt_for(v["token"], v["id"], v["sha256"]) == v["receipt"]
    assert voice.receipt_for(v["token"], v["id"], "0" * 64) != v["receipt"]  # another digest, another receipt
    assert voice.receipt_for("tok-example-other", v["id"], v["sha256"]) != v["receipt"]  # another token too


def test_the_put_and_get_replies_carry_a_receipt_for_the_requesting_device(vo):
    nid = new_id()
    status, _, put_body = put_note(vo, nid, line_target(OPEN, PAT))
    assert status == 201
    sha = hashlib.sha256(AUDIO).hexdigest()
    expected = voice.receipt_for(vo.app_token, nid, sha)
    assert put_body["receipt"] == expected and len(expected) == 64
    assert "sha256" not in json.dumps(put_body)  # the digest itself is never shown
    again = put_note(vo, nid, line_target(OPEN, PAT))  # a repeat of the same upload: 200 and the same receipt
    assert again[0] == 200 and again[2]["receipt"] == expected
    assert get_note(vo, nid)[2]["receipt"] == expected
    other = pair_app(vo, name="Second phone")  # a second paired phone gets a receipt keyed with its own token, never the first phone's
    status, _, theirs = call(vo, "GET", f"/api/v1/voice-notes/{nid}", token=other)
    assert status == 200 and theirs["receipt"] == voice.receipt_for(other, nid, sha) and theirs["receipt"] != expected
