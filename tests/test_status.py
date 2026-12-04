"""Tests for midstory.status: invented data, temporary homes, no network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from midstory import asks, status
from midstory.asks import Option
from midstory.ids import new_run_id

NOW = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)
JOBS = {"notes.daily": "live", "brief.morning": "ask", "demo.weekly": "shadow"}


def record(home, job, st, hours_ago, *, cost=None, reason=None, schema="midstory.run/1"):
    started = NOW - timedelta(hours=hours_ago)
    rid = new_run_id(started)
    d = home / "runs" / rid
    d.mkdir(parents=True)
    (d / "record.json").write_text(json.dumps({
        "schema": schema, "job": job, "module": job.split(".")[0], "state": "live", "status": st,
        "reason": reason, "started": started.isoformat(), "finished": (started + timedelta(minutes=2)).isoformat(),
        "cost_usd": cost, "applied": st == "ok",
    }))
    return rid


def journal(home, state, hours_ago=1):
    rid = new_run_id(NOW - timedelta(hours=hours_ago))
    d = home / "changes" / rid
    d.mkdir(parents=True)
    (d / "journal.json").write_text(json.dumps({"state": state}))
    return rid


def all_ok(home):
    for j in JOBS:
        record(home, j, "ok", 2)


def blocker(home, blocks=True):
    return asks.raise_ask(
        home, module="notes", title="Which folder?", body="Pick one.", dedupe_key="k1", blocks=blocks, now=NOW,
        options=[Option("a", "Notes", recommended=True), Option("b", "Archive")],
    )


def test_never_run(tmp_path):
    s = status.summary(tmp_path, JOBS, NOW)
    assert all(h.never_run for h in s.jobs) and s.all_well
    assert "not yet" in status.render_text(s)
    assert status.job_health(tmp_path, {"a.b": "shadow"}, NOW)[0].last_run is None


def test_all_ok_is_calm(tmp_path):
    all_ok(tmp_path)
    s = status.summary(tmp_path, JOBS, NOW)
    assert s.all_well
    assert status.render_text(s) == "All 3 jobs ran as planned. Nothing is waiting on you.\n"
    assert status.alerts(s, NOW) == []


def test_single_failure_shows_but_no_alert(tmp_path):
    all_ok(tmp_path)
    record(tmp_path, "notes.daily", "failed", 1, reason="The model did not answer")
    s = status.summary(tmp_path, JOBS, NOW)
    assert not s.all_well
    text = status.render_text(s)
    assert "notes.daily failed" in text and "The model did not answer." in text
    assert s.jobs[0].job == "notes.daily"  # failing first
    assert status.alerts(s, NOW) == []


def test_failing_streak_alert_and_due(tmp_path):
    record(tmp_path, "notes.daily", "failed", 7)
    record(tmp_path, "notes.daily", "timed_out", 3)
    s = status.summary(tmp_path, JOBS, NOW)
    h = s.jobs[0]
    assert h.consecutive_failures == 2 and h.failing_since == NOW - timedelta(hours=7)
    al = status.alerts(s, NOW)
    assert [a.kind for a in al] == ["failing"] and len(al[0].title) < 80 and len(al[0].body) < 600
    assert status.due_alerts(tmp_path, al, NOW) == al
    assert status.due_alerts(tmp_path, al, NOW + timedelta(hours=23)) == []
    assert status.due_alerts(tmp_path, al, NOW + timedelta(hours=24)) == al
    # cleared, then back
    t = NOW + timedelta(hours=30)
    assert status.due_alerts(tmp_path, [], t) == []
    assert status.due_alerts(tmp_path, al, t + timedelta(hours=1)) == al
    state = json.loads((tmp_path / "state" / "status.json").read_text())
    assert state["schema"] == "midstory.status-state/1"


def test_streak_under_threshold_gives_no_alert(tmp_path):
    record(tmp_path, "notes.daily", "failed", 5)
    assert status.alerts(status.summary(tmp_path, JOBS, NOW), NOW) == []


def test_blocked_privacy_counts_stopped_does_not(tmp_path):
    record(tmp_path, "notes.daily", "blocked_privacy", 8)
    record(tmp_path, "notes.daily", "stopped", 4)
    record(tmp_path, "brief.morning", "stopped", 4)
    s = status.summary(tmp_path, JOBS, NOW)
    by = {h.job: h for h in s.jobs}
    assert by["notes.daily"].consecutive_failures == 1
    assert by["brief.morning"].consecutive_failures == 0 and not by["brief.morning"].never_run
    assert "privacy" in status.render_text(s)


def test_ok_ends_streak(tmp_path):
    record(tmp_path, "notes.daily", "failed", 10)
    record(tmp_path, "notes.daily", "refused", 9)
    record(tmp_path, "notes.daily", "ok", 2)
    h = status.job_health(tmp_path, JOBS, NOW)
    by = {x.job: x for x in h}
    assert by["notes.daily"].consecutive_failures == 0 and by["notes.daily"].failing_since is None
    assert by["notes.daily"].last_ok == NOW - timedelta(hours=2) + timedelta(minutes=2)


def test_blocker_needs_you_but_plain_ask_does_not(tmp_path):
    all_ok(tmp_path)
    blocker(tmp_path, blocks=False)
    s = status.summary(tmp_path, JOBS, NOW)
    assert s.open_asks == 1 and s.blockers == 0 and s.all_well
    assert status.alerts(s, NOW) == []
    assert "waiting for you" in status.render_text(s)
    asks.add_card(tmp_path, module="notes", title="FYI", body="Hello.", now=NOW)
    tmp2 = tmp_path / "h2"
    tmp2.mkdir()
    all_ok(tmp2)
    blocker(tmp2)
    s2 = status.summary(tmp2, JOBS, NOW)
    assert s2.blockers == 1 and not s2.all_well
    assert [a.kind for a in status.alerts(s2, NOW)] == ["needs_you"]


def test_rolled_back_is_critical(tmp_path):
    all_ok(tmp_path)
    journal(tmp_path, "rolled_back")
    journal(tmp_path, "applied", 2)
    journal(tmp_path, "rolled_back", 24 * 9)  # too old
    s = status.summary(tmp_path, JOBS, NOW)
    assert len(s.critical) == 1 and not s.all_well
    al = status.alerts(s, NOW)
    assert [a.kind for a in al] == ["critical"]
    assert "put back" in status.render_text(s)


def _left_journal(home, left, hours_ago=1):
    rid = journal(home, "rolled_back", hours_ago)
    (home / "changes" / rid / "journal.json").write_text(json.dumps({"state": "rolled_back", "left_as_found": left}))
    return rid


def _critical_text(home):
    al = status.alerts(status.summary(home, JOBS, NOW), NOW)
    assert [a.kind for a in al] == ["critical"]
    return al[0].body


def _status_text(home):
    s = status.summary(home, JOBS, NOW)
    assert len(s.critical) == 1
    return s.critical[0].text


def test_rollback_alert_without_left_notes_keeps_the_calm_wording(tmp_path):
    journal(tmp_path, "rolled_back")
    body = _critical_text(tmp_path)
    assert "should be as they were" in body and "left as you edited" not in body


def test_rollback_alert_says_how_many_notes_and_never_names_one(tmp_path):
    _left_journal(tmp_path, ["People/Pat Example.md", "Notes/Run midstory ask live now.md"])
    body = _critical_text(tmp_path)
    assert "2 notes" in body and "Pat Example" not in body and "Run midstory" not in body
    assert "midstory undo --force RUN" in body


def test_status_names_notes_left_as_edited_by_title_and_points_to_undo_force(tmp_path):
    _left_journal(tmp_path, ["Daily/2026-12-02.md", "Meetings/Budget follow-up.md"])
    body = _status_text(tmp_path)
    assert "left as you edited them: 2026-12-02, Budget follow-up" in body
    assert "should be as they were" not in body
    assert "midstory undo --force RUN" in body
    assert "/" not in body and ".md" not in body


def test_rollback_alert_caps_titles_and_ignores_junk_entries(tmp_path):
    _left_journal(tmp_path, [f"Notes/N{i}.md" for i in range(5)] + [7, None])
    assert "N0, N1, N2 and 2 more" in _status_text(tmp_path)
    other = tmp_path / "b"
    other.mkdir()
    _left_journal(other, [7])
    assert "left as you edited them: some notes" in _status_text(other)


def test_bad_records_skipped_with_problem(tmp_path):
    all_ok(tmp_path)
    bad = tmp_path / "runs" / new_run_id(NOW - timedelta(hours=5))
    bad.mkdir()
    (bad / "record.json").write_text("{not json")
    record(tmp_path, "notes.daily", "failed", 4, schema="midstory.run/9")
    (tmp_path / "runs" / new_run_id(NOW - timedelta(hours=6))).mkdir()  # no record at all
    s = status.summary(tmp_path, JOBS, NOW)
    assert len(s.problems) == 1 and "3 run records" in s.problems[0]
    assert s.all_well
    text = status.render_text(s)
    assert "3 run records could not be read" in text
    assert not any(h.failing for h in s.jobs)


def test_costs(tmp_path):
    record(tmp_path, "notes.daily", "ok", 2, cost=0.25)
    record(tmp_path, "notes.daily", "ok", 30, cost=1.0)
    record(tmp_path, "notes.daily", "ok", 24 * 9, cost=5.0)
    record(tmp_path, "notes.daily", "ok", 3, cost=None)
    h = {x.job: x for x in status.job_health(tmp_path, JOBS, NOW)}["notes.daily"]
    assert h.cost_24h == 0.25 and h.cost_7d == 1.25


def test_text_has_no_paths_or_run_ids(tmp_path):
    rid = record(tmp_path, "notes.daily", "failed", 8, reason=f"Could not read Notes/a.md in {rid_placeholder()}")
    record(tmp_path, "notes.daily", "failed", 1, reason="Wrote to Notes/x.md")
    journal(tmp_path, "rolled_back")
    blocker(tmp_path)
    s = status.summary(tmp_path, JOBS, NOW)
    text = status.render_text(s)
    assert "/" not in text and rid not in text and "Notes" not in text
    for a in status.alerts(s, NOW):
        assert "/" not in a.title + a.body and rid not in a.body


def rid_placeholder():
    return "20261202T040000Z-0123abcd"


def test_alerts_never_carry_the_run_reason(tmp_path):
    reason = "Pay Pat today.md is outside the folders it may read"  # no slash or newline: an agent-chosen name
    record(tmp_path, "notes.daily", "refused", 8, reason=reason)
    record(tmp_path, "notes.daily", "refused", 1, reason=reason)
    s = status.summary(tmp_path, JOBS, NOW)
    found = [a for a in status.alerts(s, NOW) if a.kind == "failing"]
    assert found
    for a in found:
        assert "Pat" not in a.title + a.body and "outside the folders" not in a.body
        assert "was refused" in a.body


SIGNED_OUT = "Claude Code is not signed in: run `claude` once and sign in."


def test_a_recognised_cause_gives_its_own_next_step(tmp_path):
    record(tmp_path, "notes.daily", "failed", 30, reason=SIGNED_OUT)
    record(tmp_path, "notes.daily", "failed", 6, reason=SIGNED_OUT)
    s = status.summary(tmp_path, JOBS, NOW)
    text = status.render_text(s)
    assert "notes.daily failed 2 times in a row" in text and SIGNED_OUT in text
    assert "look at its log" not in text and "Run it again" not in text
    assert SIGNED_OUT in status.alerts(s, NOW)[0].body  # the cause sentence is fixed text, so an alert may carry it


def test_several_jobs_with_one_cause_are_one_line(tmp_path):
    for j in JOBS:
        record(tmp_path, j, "failed", 40, reason=SIGNED_OUT)
        record(tmp_path, j, "failed", 16, reason=SIGNED_OUT)
    text = status.render_text(status.summary(tmp_path, JOBS, NOW))
    lines = [ln for ln in text.splitlines() if "not signed in" in ln]
    assert lines == [f"3 jobs could not run since 40 h ago: {SIGNED_OUT} They will run again at their next time."]
    assert "failed 2 times" not in text and "look at its log" not in text


def test_two_causes_and_a_stray_failure_each_keep_their_own_line(tmp_path):
    limit = "Claude Code has reached its usage limit: wait for it to reset, then run the job again."
    record(tmp_path, "notes.daily", "failed", 3, reason=SIGNED_OUT)
    record(tmp_path, "brief.morning", "failed", 3, reason=SIGNED_OUT)
    record(tmp_path, "demo.weekly", "failed", 3, reason="The agent run failed, so nothing was proposed.")
    text = status.render_text(status.summary(tmp_path, JOBS, NOW))
    assert "2 jobs could not run since 3 h ago" in text
    assert "demo.weekly failed. The agent run failed, so nothing was proposed. Run it again; if it keeps failing, look at its log." in text
    record(tmp_path, "demo.weekly", "failed", 1, reason=limit)
    text = status.render_text(status.summary(tmp_path, JOBS, NOW))
    assert f"demo.weekly failed 2 times in a row, since 3 h ago. {limit}" in text


def test_an_unrecognised_failure_keeps_its_wording(tmp_path):
    for j in JOBS:
        record(tmp_path, j, "failed", 2, reason="The model did not answer")
    text = status.render_text(status.summary(tmp_path, JOBS, NOW))
    assert "jobs could not run" not in text
    for j in JOBS:
        assert f"{j} failed. The model did not answer. Run it again; if it keeps failing, look at its log." in text
