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


# The stricter setting wins: an answer stands only while config.toml still says what it said when the answer was stored.

def _home_with(tmp_path, privacy_text):
    cfg(tmp_path, privacy_text)
    return tmp_path / "home"


def _allow(home, kind="transcripts", dest="claude"):
    from midstory import asks
    from midstory.actions import handlers

    in_file = config.load(home).privacy_file.get(kind)
    handlers(home, {})["set_setting"](
        None,
        asks.Action("yes", "set_setting", {
            "setting": "privacy", "kinds": [kind], "destination": dest,
            "file": {kind: None if in_file is None else sorted(in_file)},
        }),
    )


def _rewrite(home, tmp_path, privacy_text):
    (home / "config.toml").write_text(f'schema = "midstory.config/1"\n[notes]\nroot = "{tmp_path / "notes"}"\n' + privacy_text)


def test_allow_alone_still_works(tmp_path):
    mods, job = one(tmp_path, ["transcripts"])
    home = _home_with(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    assert privacy.check_job(job, mods, config.load(home))
    _allow(home)
    c = config.load(home)
    assert privacy.check_job(job, mods, c) == [] and c.allowed_destinations("transcripts") == ("claude", "local")


def test_allow_then_tightening_the_file_blocks_the_job(tmp_path):
    mods, job = one(tmp_path, ["transcripts"])
    home = _home_with(tmp_path, '[privacy]\ntranscripts = ["local"]\n')
    _allow(home)
    _rewrite(home, tmp_path, "[privacy]\ntranscripts = []\n")
    c = config.load(home)
    assert privacy.check_job(job, mods, c) != []
    assert c.privacy_dropped == ("privacy.transcripts",) and c.overridden == ()
    assert "stricter setting wins" in privacy.report(mods, c)


def test_widening_the_file_alone_works(tmp_path):
    mods, job = one(tmp_path, ["transcripts"])
    home = _home_with(tmp_path, "[privacy]\ntranscripts = []\n")
    _rewrite(home, tmp_path, '[privacy]\ntranscripts = ["claude"]\n')
    assert privacy.check_job(job, mods, config.load(home)) == []


def test_an_old_override_without_the_file_value_never_widens(tmp_path):
    import json

    mods, job = one(tmp_path, ["transcripts"])
    home = _home_with(tmp_path, "")
    (home / "state").mkdir()
    entry = {"value": ["claude"], "set_at": "2026-03-04T09:00:00+00:00"}
    (home / "state" / "overrides.json").write_text(json.dumps({"schema": "midstory.overrides/1", "overrides": {"privacy.transcripts": entry}}))
    assert privacy.check_job(job, mods, config.load(home)) == []  # file silent on the kind: the old answer still stands
    _rewrite(home, tmp_path, "[privacy]\ntranscripts = []\n")
    c = config.load(home)
    assert privacy.check_job(job, mods, c) != [] and c.privacy_dropped == ("privacy.transcripts",)


def test_a_sent_spoken_reply_makes_own_answers_carry_voice_notes(tmp_path):
    from datetime import datetime, timezone

    from midstory import asks

    mods, job = one(tmp_path, ["own_answers"])
    extra = '[privacy]\nown_answers = ["claude"]\n'
    assert privacy.check_job(job, mods, cfg(tmp_path, extra)) == []
    home = tmp_path / "home"
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    ask = asks.raise_ask(
        home, module="meeting-notes", title="Which day?", body="Body.",
        options=[asks.Option("a", "A"), asks.Option("b", "B", True)], dedupe_key="k", now=now,
    )
    asks.answer(home, ask.id, text="Pat says Thursday", nonce=ask.nonce, via="app-iphone+voice", handlers={}, now=now)
    out = privacy.check_job(job, mods, cfg(tmp_path, extra))
    assert len(out) == 1 and "voice notes" in out[0]
    assert privacy.check_job(job, mods, cfg(tmp_path, extra + 'voice_notes = ["claude"]\n')) == []
