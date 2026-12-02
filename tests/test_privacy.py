"""The privacy gate and report: allowed, blocked, fail closed, user-tagged kinds, no paths in the text."""

import pytest

from midstory import config, manifest, privacy
from midstory.errors import ConfigError

KERNEL = "0.1.0"


def make_module(root, mid, *, writes, inputs, name="Meeting notes", job_id="daily"):
    folder = root / mid
    (folder / "prompts").mkdir(parents=True, exist_ok=True)
    (folder / "prompts" / "p.md").write_text("Do it.")
    w = "".join(f'"{f}" = ["create"]\n' for f in writes)
    ins = ", ".join(f'"{i}"' for i in inputs)
    (folder / "module.toml").write_text(
        f'schema = "midstory.module/1"\n[module]\nid = "{mid}"\nname = "{name}"\nversion = "0.1.0"\nkernel = ">=0.1,<0.2"\n'
        f'summary = "s"\n[writes]\n{w}[[jobs]]\nid = "{job_id}"\nschedule = "07:15"\nprompt = "prompts/p.md"\n'
        f'inputs = [{ins}]\nmodel = "medium"\nmax_minutes = 15\nmax_usd = 0.75\n'
    )
    return manifest.load_module(folder, KERNEL)


def cfg(tmp_path, extra=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n' + extra)
    return config.load(home)


def one(tmp_path, inputs, writes=("Meetings",)):
    m = make_module(tmp_path, "meeting-notes", writes=writes, inputs=inputs)
    return {m.id: m}, m.jobs[0]


def test_allowed(tmp_path):
    mods, job = one(tmp_path, ["transcripts", "calendar"])
    assert privacy.check_job(job, mods, cfg(tmp_path, '[privacy]\ntranscripts = ["claude"]\ncalendar = ["claude", "local"]\n')) == []


def test_blocked_for_one_kind(tmp_path):
    mods, job = one(tmp_path, ["transcripts", "calendar"])
    out = privacy.check_job(job, mods, cfg(tmp_path, '[privacy]\ntranscripts = ["local"]\ncalendar = ["claude"]\n'))
    assert out == [
        "The Meeting notes daily job reads meeting transcripts, and your privacy settings "
        "don't allow meeting transcripts to go to Claude."
    ]


def test_missing_kind_fails_closed(tmp_path):
    mods, job = one(tmp_path, ["transcripts", "own_answers"])
    out = privacy.check_job(job, mods, cfg(tmp_path, '[privacy]\ntranscripts = ["claude"]\n'))
    assert len(out) == 1 and "your own answers" in out[0]
    assert len(privacy.check_job(job, mods, cfg(tmp_path))) == 2  # no [privacy] table at all: nothing may go anywhere
    out = privacy.check_job(job, mods, cfg(tmp_path, "[privacy]\ntranscripts = []\nown_answers = []\n"))
    assert len(out) == 2


def test_other_destination(tmp_path):
    mods, job = one(tmp_path, ["transcripts"])
    c = cfg(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    assert privacy.check_job(job, mods, c, "local") == []
    assert len(privacy.check_job(job, mods, c, "claude")) == 1
    with pytest.raises(ConfigError):
        privacy.check_job(job, mods, c, "elsewhere")


def test_user_tagged_kind_and_notes_kind(tmp_path):
    mods, job = one(tmp_path, ["notes:Health"])
    c = cfg(tmp_path, '[folders."Health"]\nkinds = ["health"]\n[privacy]\nnotes = ["claude"]\nhealth = ["local"]\n')
    out = privacy.check_job(job, mods, c)
    assert len(out) == 1 and "health" in out[0] and "to Claude" in out[0]
    out = privacy.check_job(job, mods, cfg(tmp_path, '[folders."Health"]\nkinds = ["health"]\n[privacy]\nhealth = ["claude"]\n'))
    assert len(out) == 1 and "your notes" in out[0]


def test_kind_flows_from_a_writer_into_the_gate(tmp_path):
    first = make_module(tmp_path, "first", writes=["Inbox"], inputs=["transcripts"], name="First")
    second = make_module(tmp_path, "second", writes=["Out"], inputs=["notes:Inbox"], name="Second")
    mods = {"first": first, "second": second}
    c = cfg(tmp_path, '[privacy]\nnotes = ["claude"]\n')
    out = privacy.check_job(second.jobs[0], mods, c)
    assert len(out) == 1 and "meeting transcripts" in out[0] and "Second daily" in out[0]


def test_report(tmp_path):
    first = make_module(tmp_path, "first", writes=["Inbox/Deep"], inputs=["transcripts"], name="First", job_id="intake")
    second = make_module(tmp_path, "second", writes=["Out"], inputs=["notes:Inbox/Deep", "own_answers"], name="Second", job_id="digest")
    mods = {"first": first, "second": second}
    text = privacy.report(mods, cfg(tmp_path, '[privacy]\ntranscripts = ["claude"]\nnotes = ["claude"]\nown_answers = ["claude"]\n'))
    assert "First, intake job" in text and "Second, digest job" in text
    assert "allowed" in text and "blocked" not in text
    assert "/" not in text and "\\" not in text
    text = privacy.report(mods, cfg(tmp_path, '[privacy]\nnotes = ["claude"]\n'))
    assert text.count("blocked") == 2 and "nowhere" in text and "Inbox > Deep" in text
    assert "/" not in text and "\\" not in text
    assert "nothing is read" in privacy.report({}, cfg(tmp_path))
