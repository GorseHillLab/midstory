"""Adapters: the recorded one, and the Claude one against a fake `claude` script. The real `claude` never runs here."""

import json
import os
import time

import pytest
from runner_env import NOW, Env, fake_claude, stream

from midstory.agents import CLAUDE_FLAGS, ClaudeAdapter, RecordedAdapter, parse_stream, settings_json
from midstory.proposal import agent_schema
from midstory.runner import run_job

OUT = {"summary": "s", "ops": [], "notes_for_user": [], "sources": []}


def adapter(env, script):
    return ClaudeAdapter(str(script), notes_root=env.notes, home=env.home)


def run(env, ad, minutes=1, usd=0.5, model="haiku"):
    job = env.modules["meeting-notes"].jobs[0]
    run_dir = env.tmp / "rundir"
    run_dir.mkdir(exist_ok=True)
    return ad.run(job, run_dir, "PROMPT TEXT", agent_schema(), model, minutes, usd), run_dir


def seen(script):
    return json.loads((script.parent / "seen.json").read_text())


def test_recorded_adapter(tmp_path):
    env = Env(tmp_path)
    r = RecordedAdapter(env.recorded("meeting-notes.daily")).run(None, tmp_path, "p", {}, "m", 1, 1)
    assert r.status == "ok" and r.cost_usd == 0.0 and r.tool_calls == [] and "ops" in r.output
    bad = tmp_path / "bad.json"
    bad.write_text("nope")
    assert RecordedAdapter(bad).run(None, tmp_path, "p", {}, "m", 1, 1).status == "failed"
    assert RecordedAdapter(tmp_path / "missing.json").run(None, tmp_path, "p", {}, "m", 1, 1).status == "failed"


def test_command_line_has_every_flag_and_nothing_that_grants_tools(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT))
    res, run_dir = run(env, adapter(env, script), usd=0.75)
    assert res.status == "ok"
    s = seen(script)
    argv = s["argv"]
    assert argv[0] == "-p"
    flags = [a for a in argv if a.startswith("-")]
    assert set(flags) == set(CLAUDE_FLAGS)
    assert len(flags) == len(CLAUDE_FLAGS)  # nothing extra, nothing repeated
    val = lambda f: argv[argv.index(f) + 1]  # noqa: E731
    assert val("--model") == "haiku" and val("--tools") == "Read,Glob,Grep" and val("--permission-mode") == "dontAsk"
    assert val("--permission-prompts") == "none" and val("--max-budget-usd") == "0.75" and val("--output-format") == "stream-json"
    assert json.loads(val("--json-schema")) == agent_schema()
    for banned in ("--allowedTools", "--allowed-tools", "--dangerously-skip-permissions", "--mcp-config", "--add-dir", "--bare",
                   "--plugin-dir", "--disallowedTools", "--append-system-prompt"):
        assert banned not in argv
    assert s["cwd"] == str(run_dir.resolve()) or os.path.samefile(s["cwd"], run_dir)
    assert s["prompt"] == "PROMPT TEXT"
    assert s["mcp"] == "false"
    assert s["pgid"] == s["pid"]  # its own process group: start_new_session


def test_settings_json_blocks_outside_reads_and_denies_home_and_notes(tmp_path):
    env = Env(tmp_path)
    st = json.loads(settings_json(env.notes, env.home))
    assert st["permissions"]["blockReadsOutsideWorkingDirectories"] is True
    deny = st["permissions"]["deny"]
    assert f"Read(/{os.path.abspath(env.home)}/**)" in deny and f"Read(/{os.path.abspath(env.notes)}/**)" in deny
    assert all(d.startswith("Read(//") for d in deny)


def test_settings_flag_carries_the_settings(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT))
    run(env, adapter(env, script))
    argv = seen(script)["argv"]
    assert json.loads(argv[argv.index("--settings") + 1]) == json.loads(settings_json(env.notes, env.home))


def test_api_key_uses_bare_instead_of_safe_mode(tmp_path, monkeypatch):
    env = Env(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-value")
    script = fake_claude(tmp_path, stream(OUT))
    run(env, adapter(env, script))
    argv = seen(script)["argv"]
    assert "--bare" in argv and "--safe-mode" not in argv


def test_stream_parsing_tool_calls_cost_and_output(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT, cost=0.4242, tools=("Read", "Grep", "Read")))
    res, _ = run(env, adapter(env, script))
    assert (res.status, res.output, res.cost_usd, res.tool_calls) == ("ok", OUT, 0.4242, ["Read", "Grep", "Read"])


def test_result_text_is_parsed_when_there_is_no_structured_output(tmp_path):
    env = Env(tmp_path)
    lines = [json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.1, "result": json.dumps(OUT)})]
    res, _ = run(env, adapter(env, fake_claude(tmp_path, lines)))
    assert res.status == "ok" and res.output == OUT


def test_failures_are_failed(tmp_path):
    env = Env(tmp_path)
    cases = {
        "error result": [json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 0.5})],
        "no result": [json.dumps({"type": "system"})],
        "text result": [json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "just words"})],
    }
    for name, lines in cases.items():
        res, _ = run(env, adapter(env, fake_claude(tmp_path, lines, name=f"c{abs(hash(name))}")))
        assert res.status == "failed" and res.output is None, name
    res, _ = run(env, adapter(env, fake_claude(tmp_path, stream(OUT), exit_code=3, name="bad-exit")))
    assert res.status == "failed"
    res, _ = run(env, ClaudeAdapter(str(tmp_path / "no-such-claude"), notes_root=env.notes, home=env.home))
    assert res.status == "failed"


def test_timeout_kills_the_process_group_and_records_timed_out(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT), sleep=60, child=True)
    t0 = time.monotonic()
    res, _ = run(env, adapter(env, script), minutes=0.05)  # three seconds
    assert res.status == "timed_out" and res.output is None
    assert time.monotonic() - t0 < 20
    pid = seen(script)["pid"]
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.killpg(pid, 0)
    kid = int((script.parent / "child.pid").read_text())  # a grandchild in the same group dies too, not just the child
    with pytest.raises(ProcessLookupError):
        os.kill(kid, 0)


def test_timeout_through_the_runner(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT), sleep=60)
    ad = adapter(env, script)
    original = ad.run
    ad.run = lambda job, d, p, s, m, minutes, usd: original(job, d, p, s, m, 0.05, usd)
    rec = run_job(env.home, "meeting-notes.daily", modules=env.modules, adapter=ad, now=NOW, cache_dir=env.cache)
    assert rec.status == "timed_out" and not (env.cache / rec.run_id).exists()
    assert json.loads((env.home / "runs" / rec.run_id / "record.json").read_text())["status"] == "timed_out"


def test_runner_passes_the_run_folder_as_cwd_with_inputs_staged(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT, tools=("Read",)))
    rec = run_job(env.home, "meeting-notes.daily", modules=env.modules, adapter=adapter(env, script), now=NOW, cache_dir=env.cache)
    s = seen(script)
    assert rec.status == "ok" and rec.tool_calls == ["Read"] and rec.cost_usd == 0.0123 and rec.adapter == "claude"
    assert s["cwd"].endswith(rec.run_id) and s["argv"][s["argv"].index("--model") + 1] == "sonnet"
    assert "./inputs/" in s["prompt"]


def test_parse_stream_ignores_junk_lines():
    out, cost, tools, ok = parse_stream("not json\n{bad\n[1]\n" + "\n".join(stream(OUT)))
    assert out == OUT and tools == ["Read", "Glob"] and ok and cost == 0.0123


def test_a_tool_outside_the_list_fails_the_run_through_the_fake_claude(tmp_path):
    env = Env(tmp_path)
    script = fake_claude(tmp_path, stream(OUT, tools=("Read", "Bash")))
    rec = run_job(env.home, "meeting-notes.daily", modules=env.modules, adapter=adapter(env, script), now=NOW, cache_dir=env.cache)
    assert rec.status == "failed" and "not on its list" in rec.reason and "Bash" not in rec.reason and rec.tool_calls == ["Read", "Bash"]
    assert not (env.home / "runs" / rec.run_id / "proposal.json").exists()
