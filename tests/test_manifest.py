"""Module manifests: loading, every refusal, settings, data kinds and trust, widening, prompt changes."""

import hashlib
import os

import pytest

from midstory import config, manifest
from midstory.errors import ConfigError

KERNEL = "0.1.0"


def make_module(root, mid="meeting-notes", *, writes=None, jobs=None, settings="", head=None, kernel=">=0.1,<0.2", prompt_text="Do it."):
    """Write a module folder under `root` and return its path. `jobs` is a list of dicts of job fields to override."""
    folder = root / mid
    (folder / "prompts").mkdir(parents=True, exist_ok=True)
    (folder / "prompts" / "daily.md").write_text(prompt_text)
    writes = {"Meetings": ["create"], "Daily": ["create", "append"]} if writes is None else writes
    jobs = [{}] if jobs is None else jobs
    text = 'schema = "midstory.module/1"\n[module]\n'
    fields = {"id": mid, "name": "Meeting notes", "version": "0.1.0", "kernel": kernel, "summary": "Files notes."}
    fields.update(head or {})
    for k, v in fields.items():
        if v is not None:
            text += f"{k} = {tv(v)}\n"
    text += "[writes]\n" + "".join(f'"{f}" = {tv(o)}\n' for f, o in writes.items())
    for j in jobs:
        base = {
            "id": "daily", "schedule": "07:15", "prompt": "prompts/daily.md", "inputs": ["transcripts"],
            "model": "medium", "max_minutes": 15, "max_usd": 0.75,
        }
        base.update(j)
        text += "[[jobs]]\n" + "".join(f"{k} = {tv(v)}\n" for k, v in base.items() if v is not None)
    (folder / "module.toml").write_text(text + settings)
    return folder


def tv(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(tv(x) for x in v) + "]"
    return str(v)


def load(tmp_path, **kw):
    return manifest.load_module(make_module(tmp_path, **kw), KERNEL)


def cfg(tmp_path, extra=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n' + extra)
    return config.load(home)


def load_all(tmp_path, specs):
    out = {}
    for mid, kw in specs:
        m = manifest.load_module(make_module(tmp_path, mid, **kw), KERNEL)
        out[m.id] = m
    return out


# ---------------------------------------------------------------- loading


def test_valid_manifest(tmp_path):
    m = load(tmp_path, settings='[settings.people_folder]\ntype = "string"\ndefault = "People"\nhelp = "Where people live"\n')
    assert (m.id, m.name, m.version, m.kernel) == ("meeting-notes", "Meeting notes", "0.1.0", ">=0.1,<0.2")
    assert m.writes.allows("Meetings/x.md", "create") and not m.writes.allows("Meetings/x.md", "append")
    (job,) = m.jobs
    assert job.full_id == "meeting-notes.daily" and job.module == "meeting-notes"
    assert (job.schedule, job.inputs, job.model, job.max_minutes, job.max_usd) == ("07:15", ("transcripts",), "medium", 15, 0.75)
    assert job.prompt_sha256 == hashlib.sha256(b"Do it.").hexdigest()
    assert m.settings["people_folder"].default == "People" and m.folder == tmp_path / "meeting-notes"


def refuse(tmp_path, match=None, **kw):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, **kw)
    if match:
        assert match in str(e.value)
    return str(e.value)


def test_refuses_wrong_schema(tmp_path):
    folder = make_module(tmp_path)
    p = folder / "module.toml"
    p.write_text(p.read_text().replace("midstory.module/1", "midstory.module/2"))
    with pytest.raises(ConfigError, match="schema"):
        manifest.load_module(folder, KERNEL)


def test_refuses_missing_file_and_bad_toml(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ConfigError):
        manifest.load_module(tmp_path / "empty", KERNEL)
    (tmp_path / "empty" / "module.toml").write_text("= = =")
    with pytest.raises(ConfigError):
        manifest.load_module(tmp_path / "empty", KERNEL)


@pytest.mark.parametrize("key", ["id", "name", "version", "kernel", "summary"])
def test_refuses_missing_module_key(tmp_path, key):
    refuse(tmp_path, key, head={key: None})


def test_refuses_unknown_keys(tmp_path):
    refuse(tmp_path, "oops", head={"oops": "x"})
    refuse(tmp_path, "oops", jobs=[{"oops": 1}])
    folder = make_module(tmp_path, "other")
    p = folder / "module.toml"
    p.write_text(p.read_text() + '\n[extra]\na = 1\n')
    with pytest.raises(ConfigError, match="extra"):
        manifest.load_module(folder, KERNEL)
    folder = make_module(tmp_path, "third", settings='[settings.a]\ntype = "int"\ndefault = 1\nhelp = "x"\nzzz = 1\n')
    with pytest.raises(ConfigError, match="zzz"):
        manifest.load_module(folder, KERNEL)


@pytest.mark.parametrize("mid", ["Meeting", "1abc", "has_underscore", "a" * 41, "-x"])
def test_refuses_bad_module_id(tmp_path, mid):
    with pytest.raises(ConfigError, match="id"):
        manifest.load_module(make_module(tmp_path, "folder", head={"id": mid}), KERNEL)


@pytest.mark.parametrize("mid", ["you", "kernel", "person"])
def test_refuses_reserved_module_id(tmp_path, mid):
    with pytest.raises(ConfigError, match=f'"{mid}" is a name Midstory keeps for itself'):
        manifest.load_module(make_module(tmp_path, "folder", head={"id": mid}), KERNEL)
    manifest.load_module(make_module(tmp_path, "folder2", head={"id": mid + "s"}), KERNEL)  # near misses are fine


@pytest.mark.parametrize("v", ["1.0", "1.0.0.0", "v1.0.0", "x"])
def test_refuses_bad_version(tmp_path, v):
    refuse(tmp_path, "version", head={"version": v})


@pytest.mark.parametrize("spec", ["", "0.1", ">=", ">=0.1;<0.2", "~0.1", ">=0.1,"])
def test_refuses_malformed_kernel(tmp_path, spec):
    refuse(tmp_path, "kernel", kernel=spec)


@pytest.mark.parametrize("spec", [">=0.2", "<0.1", ">0.1.0", "==0.1.1", ">=0.1,<0.1.0"])
def test_refuses_kernel_mismatch(tmp_path, spec):
    refuse(tmp_path, "Midstory", kernel=spec)


@pytest.mark.parametrize("spec", [">=0.1", ">=0.1,<0.2", "==0.1.0", "<=0.1", ">0.0.9", ">=0.1.0, <0.1.1"])
def test_accepts_kernel_clauses(tmp_path, spec):
    assert load(tmp_path, kernel=spec).kernel == spec


@pytest.mark.parametrize(
    "writes",
    [{"": ["create"]}, {"../x": ["create"]}, {"/abs": ["create"]}, {".hid": ["create"]}, {"A": []}, {"A": ["delete"]}, {"A": "create"}],
)
def test_refuses_bad_writes(tmp_path, writes):
    refuse(tmp_path, writes=writes)


def test_refuses_job_missing_field(tmp_path):
    for field in ["id", "schedule", "prompt", "inputs", "model", "max_minutes", "max_usd"]:
        refuse(tmp_path, field, jobs=[{field: None}])


@pytest.mark.parametrize("jid", ["Daily", "a b", "", "x" * 41, "a_b"])
def test_refuses_bad_job_id(tmp_path, jid):
    refuse(tmp_path, "id", jobs=[{"id": jid}])


def test_refuses_duplicate_job_ids(tmp_path):
    refuse(tmp_path, "daily", jobs=[{}, {}])


@pytest.mark.parametrize("sched", ["7:15", "24:00", "07:60", "daily", "weekly 08:00", "weekly mon 8:00", "weekly funday 08:00", "HOURLY", ""])
def test_refuses_bad_schedule(tmp_path, sched):
    refuse(tmp_path, "schedule", jobs=[{"schedule": sched}])


@pytest.mark.parametrize("sched", ["00:00", "23:59", "hourly", "weekly mon 08:00", "weekly sun 23:30"])
def test_accepts_schedules(tmp_path, sched):
    assert load(tmp_path, jobs=[{"schedule": sched}]).jobs[0].schedule == sched


@pytest.mark.parametrize("prompt", ["../x.md", "/etc/x.md", "prompts/daily.txt", "prompts/../prompts/daily.md", "nope.md", "prompts", "", "a\\b.md"])
def test_refuses_bad_prompt_path(tmp_path, prompt):
    refuse(tmp_path, "prompt", jobs=[{"prompt": prompt}])


def test_refuses_prompt_symlinks(tmp_path):
    folder = make_module(tmp_path)
    (folder / "real.md").write_text("x")
    os.symlink(folder / "real.md", folder / "link.md")
    os.symlink(folder / "prompts", folder / "linkdir")
    for prompt in ("link.md", "linkdir/daily.md"):
        text = (folder / "module.toml").read_text().replace("prompts/daily.md", prompt)
        (folder / "module.toml").write_text(text)
        with pytest.raises(ConfigError, match="symbolic link"):
            manifest.load_module(folder, KERNEL)
        (folder / "module.toml").write_text(text.replace(prompt, "prompts/daily.md"))


def test_refuses_prompt_that_is_a_folder(tmp_path):
    folder = make_module(tmp_path)
    (folder / "dir.md").mkdir()
    refuse_text = (folder / "module.toml").read_text().replace("prompts/daily.md", "dir.md")
    (folder / "module.toml").write_text(refuse_text)
    with pytest.raises(ConfigError, match="regular file"):
        manifest.load_module(folder, KERNEL)


@pytest.mark.parametrize(
    "inputs",
    [[], "calendar", ["mail"], ["notes:"], ["notes:/abs"], ["notes:../x"], ["notes:a/./b"], ["notes:.hid"], ["notes:."], ["notes"], [3]],
)
def test_refuses_bad_inputs(tmp_path, inputs):
    refuse(tmp_path, "input", jobs=[{"inputs": inputs}])


def test_accepts_all_input_kinds(tmp_path):
    ins = ["calendar", "transcripts", "own_answers", "notes:People", "notes:Work/Projects"]
    assert load(tmp_path, jobs=[{"inputs": ins}]).jobs[0].inputs == tuple(ins)


@pytest.mark.parametrize("model", ["tiny", "haiku", "", 3])
def test_refuses_bad_model(tmp_path, model):
    refuse(tmp_path, "model", jobs=[{"model": model}])


@pytest.mark.parametrize("mm", [0, 241, -1, 1.5, "15", True])
def test_refuses_bad_max_minutes(tmp_path, mm):
    refuse(tmp_path, "max_minutes", jobs=[{"max_minutes": mm}])


@pytest.mark.parametrize("mu", [0, -1, 25.01, 100, "1", True, float("nan")])
def test_refuses_bad_max_usd(tmp_path, mu):
    refuse(tmp_path, "max_usd", jobs=[{"max_usd": mu}])


def test_accepts_limit_edges(tmp_path):
    j = load(tmp_path, jobs=[{"max_minutes": 240, "max_usd": 25}]).jobs[0]
    assert j.max_minutes == 240 and j.max_usd == 25.0
    assert load(tmp_path, jobs=[{"max_minutes": 1, "max_usd": 0.01}]).jobs[0].max_minutes == 1


def test_refuses_bad_settings(tmp_path):
    def s(t, d):
        return f'[settings.x]\ntype = "{t}"\ndefault = {d}\nhelp = "h"\n'

    for t, d in [("text", '"a"'), ("string", "1"), ("int", "1.5"), ("int", "true"), ("float", '"1"'), ("bool", "1"), ("list", '"a"')]:
        refuse(tmp_path, "x", settings=s(t, d))
    refuse(tmp_path, "help", settings='[settings.x]\ntype = "int"\ndefault = 1\n')
    refuse(tmp_path, "Bad", settings='[settings.Bad]\ntype = "int"\ndefault = 1\nhelp = "h"\n')
    ok = load(tmp_path, settings=s("float", "2") + '[settings.l]\ntype = "list"\ndefault = ["a"]\nhelp = "h"\n')
    assert ok.settings["x"].default == 2.0 and ok.settings["l"].default == ["a"]


def test_duplicate_module_ids(tmp_path):
    a = make_module(tmp_path / "one", "alpha")
    b = make_module(tmp_path / "two", "alpha")
    with pytest.raises(ConfigError, match="alpha"):
        manifest.load_modules([a, b], KERNEL)
    c = make_module(tmp_path / "three", "beta")
    assert set(manifest.load_modules([a, c], KERNEL)) == {"alpha", "beta"}


# ---------------------------------------------------------------- settings

SETTINGS = '[settings.people_folder]\ntype = "string"\ndefault = "People"\nhelp = "h"\n[settings.limit]\ntype = "int"\ndefault = 5\nhelp = "h"\n'


def test_resolve_settings(tmp_path):
    m = load(tmp_path, settings=SETTINGS)
    assert manifest.resolve_settings(m, cfg(tmp_path)) == {"people_folder": "People", "limit": 5}
    c = cfg(tmp_path, '[modules.meeting-notes.settings]\nlimit = 9\n')
    assert manifest.resolve_settings(m, c) == {"people_folder": "People", "limit": 9}
    with pytest.raises(ConfigError, match="limit"):
        manifest.resolve_settings(m, cfg(tmp_path, '[modules.meeting-notes.settings]\nlimit = "nine"\n'))
    with pytest.raises(ConfigError, match="limit"):
        manifest.resolve_settings(m, cfg(tmp_path, "[modules.meeting-notes.settings]\nlimit = true\n"))
    with pytest.raises(ConfigError, match="nope"):
        manifest.resolve_settings(m, cfg(tmp_path, "[modules.meeting-notes.settings]\nnope = 1\n"))


# ---------------------------------------------------------------- data kinds


def test_simple_input_kinds(tmp_path):
    c = cfg(tmp_path)
    assert manifest.input_kinds("calendar", {}, c) == {"calendar"}
    assert manifest.input_kinds("transcripts", {}, c) == {"transcripts"}
    assert manifest.input_kinds("own_answers", {}, c) == {"own_answers"}
    assert manifest.input_kinds("notes:Daily", {}, c) == {"notes"}
    with pytest.raises(ConfigError):
        manifest.input_kinds("mail", {}, c)
    with pytest.raises(ConfigError):
        manifest.input_kinds("notes:../x", {}, c)


def test_folder_kinds_from_config_tags_including_parent(tmp_path):
    c = cfg(tmp_path, '[folders."Health"]\nkinds = ["health"]\n[folders."Work/Mail"]\nkinds = ["mail_bodies"]\n')
    assert manifest.input_kinds("notes:Health", {}, c) == {"notes", "health"}
    assert manifest.input_kinds("notes:health/2026", {}, c) == {"notes", "health"}  # a parent's tag covers subfolders, any case
    assert manifest.input_kinds("notes:Work/Mail/Inbox", {}, c) == {"notes", "mail_bodies"}
    assert manifest.input_kinds("notes:Work", {}, c) == {"notes", "mail_bodies"}  # reading a parent reads the tagged subfolder
    assert manifest.input_kinds("notes:Daily", {}, c) == {"notes"}
    assert manifest.input_kinds("notes:Healthy", {}, c) == {"notes"}  # whole segments only


def test_folder_kinds_from_a_module_that_writes_there(tmp_path):
    mods_ = load_all(tmp_path, [("meeting-notes", {"jobs": [{"inputs": ["transcripts", "calendar"]}]})])
    c = cfg(tmp_path)
    assert manifest.input_kinds("notes:Meetings", mods_, c) == {"notes", "transcripts", "calendar"}
    assert manifest.input_kinds("notes:meetings", mods_, c) == {"notes", "transcripts", "calendar"}
    assert manifest.input_kinds("notes:People", mods_, c) == {"notes"}


def test_folder_kinds_from_a_module_that_writes_a_subfolder_or_parent(tmp_path):
    mods_ = load_all(tmp_path, [("meeting-notes", {"writes": {"Work/Meetings": ["create"]}})])
    c = cfg(tmp_path)
    assert "transcripts" in manifest.input_kinds("notes:Work", mods_, c)  # reading the parent includes the subfolder
    assert "transcripts" in manifest.input_kinds("notes:Work/Meetings/2026", mods_, c)  # reading a child of what is written
    assert "transcripts" not in manifest.input_kinds("notes:Work/Other", mods_, c)
    mods2 = load_all(tmp_path / "b", [("wide", {"writes": {"Work": ["create"]}})])
    assert "transcripts" in manifest.input_kinds("notes:Work/Meetings", mods2, c)


def test_kinds_flow_through_two_modules(tmp_path):
    specs = [
        ("first", {"writes": {"Inbox": ["create"]}, "jobs": [{"inputs": ["transcripts"]}]}),
        ("second", {"writes": {"Digest": ["create"]}, "jobs": [{"inputs": ["notes:Inbox", "calendar"]}]}),
        ("third", {"writes": {"Out": ["create"]}, "jobs": [{"inputs": ["notes:Digest"]}]}),
    ]
    mods_ = load_all(tmp_path, specs)
    c = cfg(tmp_path)
    assert manifest.input_kinds("notes:Digest", mods_, c) == {"notes", "transcripts", "calendar"}
    third = mods_["third"].jobs[0]
    assert manifest.job_kinds(third, mods_, c) == {"notes", "transcripts", "calendar"}
    assert manifest.input_kinds("notes:Out", mods_, c) == {"notes", "transcripts", "calendar"}


def test_kinds_cycle_between_two_modules_terminates(tmp_path):
    specs = [
        ("aa", {"writes": {"A": ["create"]}, "jobs": [{"inputs": ["notes:B", "transcripts"]}]}),
        ("bb", {"writes": {"B": ["create"]}, "jobs": [{"inputs": ["notes:A", "calendar"]}]}),
    ]
    mods_ = load_all(tmp_path, specs)
    c = cfg(tmp_path)
    both = {"notes", "transcripts", "calendar"}
    assert manifest.job_kinds(mods_["aa"].jobs[0], mods_, c) == both
    assert manifest.job_kinds(mods_["bb"].jobs[0], mods_, c) == both
    assert manifest.input_kinds("notes:A", mods_, c) == both


def test_config_tag_flows_through_a_module(tmp_path):
    specs = [("reader", {"writes": {"Summaries": ["create"]}, "jobs": [{"inputs": ["notes:Health"]}]})]
    mods_ = load_all(tmp_path, specs)
    c = cfg(tmp_path, '[folders."Health"]\nkinds = ["health"]\n')
    assert manifest.input_kinds("notes:Summaries", mods_, c) == {"notes", "health"}


def test_job_untrusted(tmp_path):
    m = load_all(tmp_path, [("one", {"jobs": [{"id": "a", "inputs": ["own_answers"]}, {"id": "b", "inputs": ["own_answers", "calendar"]},
                                                {"id": "c", "inputs": ["notes:X"]}, {"id": "d", "inputs": ["transcripts"]}]})])["one"]
    assert [manifest.job_untrusted(j) for j in m.jobs] == [False, True, True, True]


# ---------------------------------------------------------------- widening


def mod(tmp_path, name, **kw):
    return manifest.load_module(make_module(tmp_path / name, "meeting-notes", **kw), KERNEL)


def test_widening_install_lists_everything(tmp_path):
    new = mod(tmp_path, "n", jobs=[{"inputs": ["transcripts", "notes:People/Sub"]}])
    out = manifest.widening(None, new)
    text = " ".join(out)
    assert '"Meetings"' in text and '"Daily"' in text and "add new notes" in text
    assert "your meeting transcripts" in text and '"People > Sub"' in text and "Claude Sonnet" in text and "medium" not in text and "15 minutes" in text
    assert "/" not in text


def test_widening_none_for_identical_and_narrowing(tmp_path):
    old = mod(tmp_path, "o", writes={"Meetings": ["create", "append"], "Daily": ["create"]},
              jobs=[{"inputs": ["transcripts", "calendar"], "model": "large", "max_usd": 2, "max_minutes": 30}, {"id": "extra"}])
    assert manifest.widening(old, old) == []
    new = mod(tmp_path, "n", writes={"Meetings": ["create"]},
              jobs=[{"inputs": ["transcripts"], "model": "small", "max_usd": 1, "max_minutes": 10}])
    assert manifest.widening(old, new) == []


def test_widening_each_case(tmp_path):
    old = mod(tmp_path, "o")
    def one(**kw):
        return manifest.widening(old, mod(tmp_path, "n", **kw))
    assert any('now add new notes in "People"' in s for s in one(writes={"Meetings": ["create"], "Daily": ["create", "append"], "People": ["create"]}))
    out = one(writes={"Meetings": ["create", "append"], "Daily": ["create", "append"]})
    assert len(out) == 1 and "add text to existing notes" in out[0] and '"Meetings"' in out[0]
    out = one(writes={"meetings": ["create"], "Daily": ["create", "append"]})  # same folder, other case: not new
    assert out == []
    out = one(jobs=[{}, {"id": "weekly", "schedule": "weekly mon 08:00"}])
    assert len(out) == 1 and '"weekly"' in out[0]
    out = one(jobs=[{"inputs": ["transcripts", "calendar"]}])
    assert len(out) == 1 and "calendar" in out[0]
    out = one(jobs=[{"inputs": ["transcripts", "notes:People"]}])
    assert len(out) == 1 and '"People"' in out[0]
    out = one(jobs=[{"model": "large"}])
    assert len(out) == 1 and "Claude Opus" in out[0] and "large" not in out[0]
    out = one(jobs=[{"max_usd": 3}])
    assert len(out) == 1 and "$3" in out[0] and "$0.75" in out[0]
    out = one(jobs=[{"max_minutes": 60}])
    assert len(out) == 1 and "60 minutes" in out[0]
    assert all("/" not in s for s in out)


def test_widening_when_a_narrower_subfolder_is_removed(tmp_path):
    old = mod(tmp_path, "o", writes={"Projects": ["create", "append", "replace"], "Projects/Private": ["append"]})
    new = mod(tmp_path, "n", writes={"Projects": ["create", "append", "replace"]})
    out = manifest.widening(old, new)
    assert len(out) == 1 and '"Projects > Private"' in out[0] and "add new notes" in out[0] and "replace" in out[0]
    # Adding a sub-folder that is no wider than its parent is not a widening.
    assert manifest.widening(new, old) == []


def test_prompt_changes(tmp_path):
    old = mod(tmp_path, "o", prompt_text="one")
    assert manifest.prompt_changes(old, mod(tmp_path, "same", prompt_text="one")) == []
    assert manifest.prompt_changes(old, mod(tmp_path, "diff", prompt_text="two")) == ["meeting-notes.daily"]
    assert manifest.prompt_changes(None, old) == []
    other = mod(tmp_path, "newjob", prompt_text="one", jobs=[{}, {"id": "other"}])
    assert manifest.prompt_changes(old, other) == []
