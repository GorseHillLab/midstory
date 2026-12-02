"""The four v0.1 jobs, run with their recorded outputs on the demo notes; the manifests, the prompts and the Commitments format.

Invented data only, temporary folders only, no network.
"""

import re

import pytest
from runner_env import NOW, ROOT, Env

from midstory import config, manifest, privacy
from midstory.agents import AgentResult, RecordedAdapter
from midstory.runner import build_prompt, run_job

JOBS = ["meeting-notes.daily", "morning-brief.daily", "commitments.daily", "commitments.weekly"]
PLACEHOLDER = re.compile(r"placeholder text|PLACEHOLDER|\bTODO\b|\bTBD\b|phase 3|[Ll]orem|<[A-Za-z ]*here>")


def go(env, full_id, adapter=None):
    adapter = adapter or RecordedAdapter(env.recorded(full_id))
    return run_job(env.home, full_id, modules=env.modules, adapter=adapter, now=NOW, cache_dir=env.cache)


def job_of(env, full_id):
    module, _, job = full_id.partition(".")
    return env.modules[module], next(j for j in env.modules[module].jobs if j.id == job)


@pytest.mark.parametrize("full_id", JOBS)
def test_recorded_output_plans_ok_in_ask_state(tmp_path, full_id):
    env = Env(tmp_path)
    env.set_state(full_id, "ask")
    before = env.snapshot()
    rec = go(env, full_id)
    assert (rec.status, rec.state, rec.refusals, rec.applied) == ("ok", "ask", 0, False), rec.reason
    assert env.snapshot() == before  # asking changes no note
    asks = [a for a in env.open_asks() if a["action"]]
    assert len(asks) == (1 if rec.ops else 0)


def test_weekly_proposes_no_ops_and_gives_cards(tmp_path):
    env = Env(tmp_path)
    rec = go(env, "commitments.weekly")
    assert rec.ops == 0 and rec.status == "ok"
    out = RecordedAdapter(env.recorded("commitments.weekly")).run(None, tmp_path, "", {}, "m", 1, 1).output
    assert out["ops"] == [] and 1 <= len(out["notes_for_user"]) <= 3


def test_manifests_load_with_the_declared_shape():
    mods = manifest.load_modules([ROOT / "modules" / m for m in ("meeting-notes", "morning-brief", "commitments")])
    c = mods["commitments"]
    assert {f: set(o) for _k, f, o in c.writes.folders} == {"Commitments": {"create", "append", "replace"}}
    jobs = {j.id: j for j in c.jobs}
    assert jobs["daily"].schedule == "07:45" and jobs["daily"].model == "small"
    assert list(jobs["daily"].inputs) == ["notes:Meetings", "notes:Daily", "notes:Commitments", "requests"]
    assert jobs["weekly"].schedule == "weekly mon 08:00" and list(jobs["weekly"].inputs) == ["notes:Commitments"]
    assert "notes:Commitments" in next(j for j in mods["morning-brief"].jobs).inputs
    assert all(manifest.job_untrusted(j) for m in mods.values() for j in m.jobs)  # every job reads untrusted text


def test_privacy_report_names_what_each_job_reads(tmp_path):
    env = Env(tmp_path)
    text = privacy.report(env.modules, config.load(env.home))
    assert "Commitments, daily job" in text and "Commitments, weekly job" in text
    assert text.count("Status: allowed to run with Claude.") == 4 and "blocked" not in text
    section = text.split("Commitments, weekly job")[1].split("\n\n")[0]
    assert "Reads:" in section and "Commitments" in section


@pytest.mark.parametrize("full_id", JOBS)
def test_prompts_are_real(tmp_path, full_id):
    env = Env(tmp_path)
    module, job = job_of(env, full_id)
    body = (module.folder / job.prompt).read_text()
    assert len(body.split()) > 150 and body.startswith("Goal:") and not PLACEHOLDER.search(body)
    assert "## Never" in body and "ops" in body
    full, overridden = build_prompt(env.home, module, job, "2026-12-02", "UTC")
    assert not overridden and full.index("The job itself") < full.index("Goal:")


def test_prompts_keep_to_their_folders(tmp_path):
    env = Env(tmp_path)
    for full_id in JOBS:
        module, job = job_of(env, full_id)
        body = (module.folder / job.prompt).read_text()
        allowed = {f for _k, f, _o in module.writes.folders}
        for folder in re.findall(r"`((?:Meetings|Daily|People|Commitments|Projects)/[^`]*)`", body):
            reads = ("inputs/notes/" + folder.split("/")[0]) in body
            assert folder.split("/")[0] in allowed or reads, (full_id, folder)


def test_commitments_daily_ticks_with_a_replace_the_kernel_accepts(tmp_path):
    env = Env(tmp_path)
    source = env.notes / "Meetings" / "2026-11-24 Kickoff.md"
    source.write_text(source.read_text().replace("- Alex Placeholder to draft", "- [x] Alex Placeholder to draft"))
    open_md = (env.notes / "Commitments" / "Open.md").read_text()
    ticked = open_md.replace("- [ ] [[Sam Sample]]: confirm", "- [x] [[Sam Sample]]: confirm")
    assert ticked != open_md
    out = {
        "summary": "Tick 1",
        "ops": [{"op": "replace", "path": "Commitments/Open.md", "content": ticked, "why": "Daily/2026-12-01.md"}],
        "notes_for_user": [],
        "sources": [{"kind": "notes", "ref": "Commitments/Open.md"}],
    }
    rec = go(env, "commitments.daily", _Scripted(AgentResult(out, 0.0, ["Read"], "", "ok")))
    assert rec.status == "ok" and rec.refusals == 0 and "[x] [[Sam Sample]]" in rec.plan.ops[0].diff
    assert (env.notes / "Commitments" / "Open.md").read_text() == open_md  # a dry plan; nothing applied


def test_commitments_cannot_write_elsewhere_or_hold_a_tool(tmp_path):
    env = Env(tmp_path)
    elsewhere = {
        "summary": "x",
        "ops": [{"op": "append", "path": "Daily/2026-12-02.md", "under": "## Notes", "content": "- x", "why": "w"}],
        "notes_for_user": [],
        "sources": [],
    }
    rec = go(env, "commitments.daily", _Scripted(AgentResult(elsewhere, 0.0, ["Read"], "", "ok")))
    assert rec.status == "refused" and rec.refusals == 1
    rec = go(env, "commitments.daily", _Scripted(AgentResult(elsewhere | {"ops": []}, 0.0, ["Read", "Bash"], "", "ok")))
    assert rec.status == "failed" and "not on its list" in (rec.reason or "")
    rec = go(env, "commitments.weekly", _Scripted(AgentResult(elsewhere, 0.0, ["Read"], "", "ok")))
    assert rec.status == "refused"  # the weekly job may not write at all outside Commitments either


def test_demo_commitments_note_follows_the_documented_format():
    text = (ROOT / "demo" / "notes" / "Commitments" / "Open.md").read_text()
    assert "## I owe" in text and "## Owed to me" in text and re.search(r"^me: .+", text, re.M)
    line = re.compile(r"^- \[[ x]\] .+?: .+?( \(due \d{4}-\d{2}-\d{2}\))? from \[\[.+\]\]$")
    items = [l for l in text.splitlines() if l.startswith("- [")]
    assert len(items) >= 3 and all(line.match(l) for l in items)
    assert "due 2026-12-02" in text  # something is due on the demo day, so the brief has something to say


class _Scripted:
    name = "scripted"

    def __init__(self, result):
        self.result = result

    def run(self, job, run_dir, prompt, schema, model, max_minutes, max_usd):
        return self.result
