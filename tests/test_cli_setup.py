"""`midstory init`, `doctor` and `demo`. Invented data only; temporary folders only; no network and never a real `claude`."""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from midstory import approvals, asks, config as config_mod, homegit
from midstory.agents import CLAUDE_FLAGS
from midstory.cli import main
from midstory.cli import setup as setup_cli
from midstory.cli.common import open_home
from midstory.ids import new_id

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A fake HOME, an empty git config, a PATH with only git and a fake claude, and a stubbed timer check."""
    home_dir = tmp_path / "user-home"
    home_dir.mkdir()
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    git = Path(homegit.git_path() or "")
    if git.name:
        (bindir / "git").symlink_to(git)
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "midstory-home"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: [])
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return tmp_path


def fake_claude(env, flags=CLAUDE_FLAGS, record=None):
    script = env / "bin" / "claude"
    help_text = "Usage: claude [options]\n" + "\n".join(f"  {f}  something" for f in flags)
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if '--version' in sys.argv: print('9.9.9 (Fake)'); sys.exit(0)\n"
        f"if '--help' in sys.argv: print({help_text!r}); sys.exit(0)\n"
        + (f"import json, os; open({str(record)!r}, 'w').write(json.dumps([sys.argv, os.getcwd()]))\n" if record else "")
        + "sys.stdin.read(); print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '{}'}))\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def make_home(env, capsys):
    home = env / "home"
    code, out, err = run(capsys, "init", str(home), "--managed", "--zone", "UTC")
    assert code == 0, err
    return home


def approve_all(home):
    for m in open_home(home).modules.values():
        approvals._store(home, m, None)


needs_git = pytest.mark.skipif(homegit.git_path() is None, reason="git is not installed")


# ------------------------------------------------------------------ init


@needs_git
def test_init_vault_makes_the_home(env, capsys):
    notes = env / "mynotes"
    notes.mkdir()
    (notes / "Idea.md").write_text("an idea\n")
    home = env / "home"
    code, out, err = run(capsys, "init", str(home), "--vault", str(notes), "--zone", "Europe/London")
    assert code == 0 and err == ""
    assert "Traceback" not in out
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    cfg = config_mod.load(home)
    assert cfg.notes_root == notes.resolve() and cfg.zone == "Europe/London"
    assert cfg.allowed_destinations("calendar") == ("claude",)
    assert cfg.allowed_destinations("own_answers") == ("claude",)
    assert (notes / ".midstory-writer").is_file() and (home / "home.json").is_file()
    ignore = (home / ".gitignore").read_text().splitlines()
    for line in ("secrets/", "trash/", "runs/", "logs/", "changes/*/prior/", "changes/*/journal.json", "*.lock", "state/scheduler.json", "inbox/", "requests/", "state/lookout-devices.json", "state/pairing-codes.json"):
        assert line in ignore
    log = subprocess.run(["git", "log", "--name-only", "--format=%s"], cwd=home, capture_output=True, text=True).stdout
    assert "Start the Midstory home" in log and "config.toml" in log and ".gitignore" in log
    assert (notes / "Idea.md").read_text() == "an idea\n"
    for step in ("midstory doctor", "midstory demo", "midstory schedule install"):
        assert step in out
    assert "may leave" in out and "Claude" in out
    assert str(notes.resolve()) in out and str(home.resolve()) in out


@needs_git
def test_init_managed_makes_a_notes_folder(env, capsys):
    home = make_home(env, capsys)
    notes = home / "notes"
    assert all((notes / d).is_dir() for d in ("Daily", "Meetings", "People"))
    assert config_mod.load(home).notes_root == notes.resolve()
    assert (notes / ".midstory-writer").is_file()
    assert stat.S_IMODE(home.stat().st_mode) == 0o700


def test_init_refuses_an_existing_home(env, capsys):
    home = make_home(env, capsys)
    before = (home / "config.toml").read_text()
    code, out, err = run(capsys, "init", str(home), "--managed")
    assert code == 1 and "already a Midstory home" in err
    assert (home / "config.toml").read_text() == before


def test_init_without_a_flag_refuses_when_not_a_terminal(env, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    home = env / "home"
    code, out, err = run(capsys, "init", str(home))
    assert code == 1 and "--vault" in err and "--managed" in err and "Traceback" not in err
    assert not home.exists()


def test_init_asks_one_question_at_a_terminal(env, capsys, monkeypatch):
    class Tty(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Tty())
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    home = env / "home"
    code, out, err = run(capsys, "init", str(home))
    assert code == 0, err
    assert "Do you keep notes in a folder already?" in out and (home / "notes" / "Daily").is_dir()


def test_init_rejects_a_missing_vault_and_leaves_no_home(env, capsys):
    home = env / "home"
    code, out, err = run(capsys, "init", str(home), "--vault", str(env / "nope"))
    assert code == 1 and "doesn't exist" in err and not home.exists()


def test_init_rejects_a_notes_folder_claimed_by_another_home(env, capsys):
    other = make_home(env, capsys)
    code, out, err = run(capsys, "init", str(env / "second"), "--vault", str(other / "notes"))
    assert code == 1 and "claimed by the Midstory home at" in err and not (env / "second").exists()


def test_init_without_git_says_so(env, capsys, monkeypatch):
    monkeypatch.setattr(homegit, "git_path", lambda: None)
    home = env / "home"
    code, out, err = run(capsys, "init", str(home), "--managed")
    assert code == 0 and "git isn't installed" in out and not (home / ".git").exists()


# ------------------------------------------------------------------ doctor


@needs_git
def test_a_folder_that_holds_the_home_is_refused_as_a_transcripts_folder(env, capsys):
    from midstory import setup_actions
    from midstory.errors import Refused

    home = make_home(env, capsys)
    with pytest.raises(Refused):
        setup_actions.transcripts_set_folder(home, home.parent)


def test_a_home_inside_the_notes_folder_is_refused(env):
    from midstory import setup_actions
    from midstory.errors import Refused

    vault = env / "vault"
    vault.mkdir()
    with pytest.raises(Refused):
        setup_actions.init_home(vault / "h", vault=vault, managed=False, zone="UTC")
    assert not (vault / "h").exists() and not (vault / ".midstory-writer").exists()


@needs_git
def test_a_folder_holding_a_gitignore_is_refused_and_left_alone(env):
    from midstory import setup_actions
    from midstory.errors import Refused

    project = env / "project"
    project.mkdir()
    (project / ".gitignore").write_text("node_modules\n")
    mode = stat.S_IMODE(project.stat().st_mode)
    with pytest.raises(Refused):
        setup_actions.init_home(project, vault=None, managed=True, zone="UTC")
    assert (project / ".gitignore").read_text() == "node_modules\n"
    assert stat.S_IMODE(project.stat().st_mode) == mode and sorted(p.name for p in project.iterdir()) == [".gitignore"]


def test_init_refuses_the_whole_home_folder_on_the_command_line(env, capsys):
    code, out, err = run(capsys, "init", "~", "--managed")
    assert code != 0 and "own folder" in err
    assert not (env / "user-home" / ".gitignore").exists() and not (env / "user-home" / "config.toml").exists()


@needs_git
def test_an_empty_existing_folder_may_become_the_home(env, capsys):
    home = env / "empty-home"
    home.mkdir()
    code, out, err = run(capsys, "init", str(home), "--managed", "--zone", "UTC")
    assert code == 0, err
    assert (home / ".gitignore").exists()


@needs_git
def test_an_emoji_notes_folder_makes_a_home_that_opens(env):
    from midstory import setup_actions

    notes = env / "📝 Notes"
    notes.mkdir()
    done = setup_actions.init_home(env / "h", vault=notes, managed=False, zone="UTC")
    assert open_home(env / "h").config.notes_root == notes.resolve() and done.notes == notes.resolve()


def test_a_failed_init_leaves_no_claim_and_no_home_so_trying_again_works(env, monkeypatch):
    from midstory import setup_actions

    notes = env / "notes"
    notes.mkdir()
    with monkeypatch.context() as m:
        m.setattr(setup_actions, "_start_git", lambda home: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError):
            setup_actions.init_home(env / "h1", vault=notes, managed=False, zone="UTC")
    assert not (env / "h1").exists() and not (notes / ".midstory-writer").exists()
    setup_actions.init_home(env / "h2", vault=notes, managed=False, zone="UTC")


def test_toml_strings_round_trip_odd_characters():
    try:  # tomllib is 3.11+; tomli is the declared dependency on 3.10
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib

    from midstory import setup_actions

    for text in ("📝 Notes", "café", "a\tb", "del\x7fchar", 'quo"te\\back'):
        assert tomllib.loads("x = " + setup_actions._toml_string(text))["x"] == text


def test_doctor_all_ok(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0, out
    assert "PROBLEM" not in out and out.count("ok: ") >= 8
    assert "checked only with `midstory doctor --live`" in out
    assert "Traceback" not in out + err


@needs_git
def test_doctor_live_makes_one_call_through_the_fake(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert code == 0 and "sign-in works" in out


@needs_git
def test_doctor_missing_claude(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "PROBLEM: The `claude` command isn't installed" in out


@needs_git
def test_doctor_missing_flag(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env, flags=[f for f in CLAUDE_FLAGS if f != "--restricted"])
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "PROBLEM" in out and "--restricted" in out and "update Claude Code" in out


@needs_git
@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_doctor_notes_not_writable(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    notes = home / "notes"
    notes.chmod(0o500)
    try:
        code, out, err = run(capsys, "doctor", "--home", str(home))
    finally:
        notes.chmod(0o700)
    assert code == 1 and "can't be written" in out


@needs_git
def test_doctor_claim_of_another_home(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    (home / "notes" / ".midstory-writer").write_text(f'{{"schema": "midstory.writer-claim/1", "home_id": "{new_id()}"}}\n')
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "claimed by another Midstory home" in out and "deleting the file" in out


@needs_git
def test_init_on_a_notes_folder_another_home_claims_names_that_home_and_how_to_release_it(env, capsys):
    first = env / "first-home"
    notes = env / "shared-notes"
    notes.mkdir()
    assert run(capsys, "init", str(first), "--vault", str(notes), "--zone", "UTC")[0] == 0
    second = env / "second-home"
    code, out, err = run(capsys, "init", str(second), "--vault", str(notes), "--zone", "UTC")
    assert code == 1 and not second.exists()
    claim = notes / ".midstory-writer"
    assert f"the Midstory home at {first}" in err and f"--home {first}" in err
    assert f"deleting the file {claim}" in err and "pick another notes folder" in err
    assert "different Midstory home" not in err
    claim.unlink()  # following the advice works
    assert run(capsys, "init", str(second), "--vault", str(notes), "--zone", "UTC")[0] == 0


@needs_git
def test_init_on_a_notes_folder_claimed_by_a_home_that_is_not_found(env, capsys):
    notes = env / "shared-notes"
    notes.mkdir()
    gone = new_id()
    (notes / ".midstory-writer").write_text(f'{{"schema": "midstory.writer-claim/1", "home_id": "{gone}"}}\n')
    code, out, err = run(capsys, "init", str(env / "new-home"), "--vault", str(notes), "--zone", "UTC")
    assert code == 1 and f"id {gone}" in err and "wasn't found on this computer" in err
    assert f"deleting the file {notes / '.midstory-writer'}" in err
    assert (notes / ".midstory-writer").exists()  # the other home's claim is left alone


@needs_git
def test_doctor_module_not_approved_is_a_note_and_init_already_asked(env, capsys):
    home = make_home(env, capsys)
    fake_claude(env)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0, out  # a fresh home passes doctor: a module waiting for you is a decision, not a fault
    assert "note: The Meeting notes module is waiting for you to allow it" in out and "PROBLEM" not in out
    allow = [a for a in asks.list_open(home) if a.action is not None and a.action.do == "approve_module_change"]
    assert len(allow) == len(open_home(home).modules)  # init raised one ask per module, so `midstory ask` shows them


CUSTOM_MODULE = """schema = "midstory.module/1"

[module]
id = "garden-log"
name = "Garden log"
version = "0.1.0"
kernel = ">=0.0,<0.2"
summary = "An invented module for a test."

[writes]
"Garden" = ["create"]

[[jobs]]
id = "weekly"
schedule = "02:00"
prompt = "prompts/p.md"
inputs = ["notes:Garden"]
model = "small"
max_minutes = 5
max_usd = 0.10
"""


@needs_git
def test_ask_raises_the_allow_question_for_a_module_added_after_init(env, capsys):
    home = make_home(env, capsys)
    mod = home / "modules" / "garden-log"
    (mod / "prompts").mkdir(parents=True)
    (mod / "module.toml").write_text(CUSTOM_MODULE)
    (mod / "prompts" / "p.md").write_text("Write the week's garden note.\n")
    fake_claude(env)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert "The Garden log module is waiting for you to allow it" in out and "`midstory ask`" in out
    # no timers have run: `midstory ask` itself raises the question doctor points to
    code, out, err = run(capsys, "ask", "--home", str(home))
    assert code == 0 and "Allow Garden log to start?" in out
    code, out, err = run(capsys, "ask", "--home", str(home))
    assert out.count("Allow Garden log to start?") == 1  # listing again doesn't raise it twice


@needs_git
def test_doctor_notes_an_older_home_whose_gitignore_lacks_inbox_and_requests(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0 and "gitignore" not in out  # a new home lists both
    devices = "state/lookout-devices.json\nstate/pairing-codes.json\n"
    (home / ".gitignore").write_text("secrets/\ninbox/\n" + devices)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0 and "doesn't list requests/" in out and "inbox/" not in out.split("doesn't list")[1].split(",")[0]
    assert "printf '\\nrequests/\\n' >> .gitignore" in out
    (home / ".gitignore").write_text("secrets/\n")
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert "doesn't list inbox/ and requests/ and state/lookout-devices.json and state/pairing-codes.json" in out
    (home / ".gitignore").write_text("secrets/\ninbox/\nrequests/\n")
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert "doesn't list state/lookout-devices.json and state/pairing-codes.json" in out  # a home from before the device files
    (home / ".gitignore").write_text("secrets/\ninbox/\nrequests/\n" + devices)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert "gitignore" not in out


@needs_git
def test_doctors_printf_fix_joins_a_gitignore_with_no_final_newline_cleanly(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    (home / ".gitignore").write_text("secrets/")  # no newline at the end
    code, out, err = run(capsys, "doctor", "--home", str(home))
    fix = out.split("run inside the home: ")[1].splitlines()[0]
    subprocess.run(["/bin/sh", "-c", fix], cwd=home, check=True)
    lines = (home / ".gitignore").read_text().splitlines()
    assert "secrets/" in lines and "inbox/" in lines and "state/lookout-devices.json" in lines
    assert not any(ln.startswith("secrets/") and ln != "secrets/" for ln in lines)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert "gitignore" not in out


def test_doctor_suggests_private_notifications_until_the_key_is_set(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    cfg = home / "config.toml"
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0 and "[notify] and private = true" not in out  # a new home sets it
    before = cfg.read_text().replace("[notify]\nprivate = true\n", "")  # an older home has no such key
    assert "[notify]" not in before
    cfg.write_text(before)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0 and "note: " in out and "[notify] and private = true" in out
    assert cfg.read_text() == before  # nothing is changed for the person
    cfg.write_text(before + "\n[notify]\nprivate = false\n")
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0 and "private = true" not in out


def test_doctor_secrets_file_with_loose_mode(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    (home / "secrets").mkdir()
    secret = home / "secrets" / "calendar.url"
    secret.write_text("https://example.com/private.ics\n")
    secret.chmod(0o644)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "secrets/calendar.url" in out and "chmod 600" in out
    secret.chmod(0o600)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0


@needs_git
def test_doctor_names_a_timer_problem_and_an_override(env, capsys, monkeypatch):
    from midstory import overrides

    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    overrides.set_setting(home, {"key": "writer.enabled", "value": False})
    problem = "The crontab line for this home is different from what Midstory writes now; run `midstory schedule install` to fix it."
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: [problem])
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "PROBLEM: The crontab line for this home is different" in out and "writer.enabled" in out


@needs_git
@pytest.mark.parametrize("missing", [
    ["The crontab has no line for this home; run `midstory schedule install` to fix it."],
    ["The unit file midstory-tick.service is missing; run `midstory schedule install` to fix it.",
     "The ticker for this home is not loaded; run `midstory schedule install` to fix it."],
])
def test_doctor_timers_not_installed_yet_is_a_note(env, capsys, monkeypatch, missing):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: missing)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0, out
    assert "note: The timers aren't installed yet" in out and "midstory schedule install" in out and "PROBLEM" not in out


def test_doctor_checks_the_timers_install_writes(env, capsys, monkeypatch):
    from midstory.cli import background, common

    home = make_home(env, capsys)
    seen = {}
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda backend, **k: (seen.update(doctor=k), [])[1])
    run(capsys, "doctor", "--home", str(home))
    monkeypatch.setattr(background.scheduler, "resolve_backend", lambda *a, **k: "systemd")
    monkeypatch.setattr(setup_cli.scheduler, "resolve_backend", lambda *a, **k: "systemd")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(env / "xdg"))
    k = background._scheduler_args(open_home(home))
    assert k == common.scheduler_args(home, "systemd") and k["unit_dir"] == env / "xdg" / "systemd" / "user"
    assert {key: seen["doctor"][key] for key in ("home", "command", "path_env")} == {key: k[key] for key in ("home", "command", "path_env")}


def test_doctor_without_a_home(env, capsys):
    code, out, err = run(capsys, "doctor", "--home", str(env / "nothing"))
    assert code == 1 and "There is no Midstory home" in out and "Traceback" not in out + err


# ------------------------------------------------------------------ demo


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (None if p.is_dir() else p.read_bytes()) for p in sorted(root.rglob("*"))}


def notes_only(root: Path) -> dict:
    return {k: v for k, v in tree(root).items() if k != ".midstory-writer"}


@needs_git
def test_demo_yes_applies_undoes_and_touches_nothing_else(env, capsys):
    before = tree(env)
    code, out, err = run(capsys, "demo", "--yes")
    assert code == 0, out + err
    assert "Traceback" not in out + err
    assert "as if you had said yes" in out
    assert "+++ b/Meetings/2026-12-01 Budget review.md" in out and "\033[" not in out
    assert "applied" in out and "create Meetings/2026-12-01 Budget review.md" in out
    assert "meeting-notes.daily: applied." in out and "morning-brief.daily: applied." in out  # both jobs, each on the notes as they are
    assert "refused" not in out
    assert "back exactly as they were" in out and "The demo folder is removed." in out
    assert tree(env) == before  # the person's home, their folders and the temporary folder are all as they were


@needs_git
def test_the_module_questions_after_init_name_the_models(env, capsys):
    home = make_home(env, capsys)
    bodies = " ".join(a.body for a in asks.list_open(home))
    assert "uses Claude Sonnet and" in bodies and "the medium model" not in bodies and "the small model" not in bodies


@needs_git
def test_the_demo_home_is_set_up_on_the_clock_it_is_given_not_the_wall_clock(tmp_path):
    # The demo video fixes its clock at a day in the past; answering the module questions on the wall clock found them expired,
    # so the test run broke once that day was a week old (2026-12-17). A date far in the past must work whatever today is.
    from datetime import datetime, timezone
    from midstory import data
    env = setup_cli.DemoEnv(tmp_path, data.demo_dir(), say=lambda *a, **k: None, now=datetime(2020, 1, 6, 8, 30, tzinfo=timezone.utc))
    assert all(approvals.is_approved(env.home_dir, m) for m in env.home.modules.values())


def test_demo_without_a_home_says_to_make_one(env, capsys):
    code, out, err = run(capsys, "demo", "--yes")
    assert code == 0 and "Next: midstory init <your home> --vault <your notes folder>" in out


@needs_git
def test_demo_with_a_home_names_the_step_that_fits(env, capsys):
    home = make_home(env, capsys)
    code, out, err = run(capsys, "demo", "--yes", "--home", str(home))
    assert code == 0, out + err
    last = out[out.index("Next:"):]
    assert "midstory init" not in last and "already set up" in last and "midstory ask" in last
    assert "midstory run meeting-notes.daily --dry-run" in last
    assert f"midstory ask --home {home}" in last  # not the default home, so the commands carry --home


@needs_git
def test_demo_with_the_default_home_leaves_out_the_home_option(env, capsys):
    default = Path(os.environ["MIDSTORY_HOME"])
    assert run(capsys, "init", str(default), "--managed", "--zone", "UTC")[0] == 0
    code, out, err = run(capsys, "demo", "--yes")
    last = out[out.index("Next:"):]
    assert code == 0 and "already set up" in last and "--home" not in last


@needs_git
def test_demo_keep_leaves_notes_as_they_were(env, capsys):
    code, out, err = run(capsys, "demo", "--yes", "--keep")
    assert code == 0, out + err
    kept = [p for p in (env / "scratch").iterdir() if p.name.startswith("midstory-demo-")]
    assert len(kept) == 1
    assert notes_only(kept[0] / "notes") == tree(ROOT / "demo" / "notes")
    assert any((kept[0] / "home" / "changes").glob("*/record.json"))  # the apply and the undo are on record


@needs_git
def test_demo_answering_n_applies_nothing(env, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("n\n"))
    code, out, err = run(capsys, "demo", "--keep")
    assert code == 0, out + err
    assert "Apply these changes to the demo notes? [y/N]" in out and "Nothing was applied" in out
    kept = next(p for p in (env / "scratch").iterdir() if p.name.startswith("midstory-demo-"))
    assert notes_only(kept / "notes") == tree(ROOT / "demo" / "notes")
    assert not list((kept / "home" / "changes").glob("*/record.json"))


def test_demo_with_empty_stdin_applies_nothing(env, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    code, out, err = run(capsys, "demo")
    assert code == 0 and "Nothing was applied" in out


@needs_git
def test_doctor_live_uses_the_locked_down_command_in_a_private_folder(env, capsys):
    home = make_home(env, capsys)
    approve_all(home)
    rec = env / "call.json"
    fake_claude(env, record=rec)
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert code == 0 and "sign-in works" in out
    argv, cwd = json.loads(rec.read_text())
    assert "--strict-mcp-config" in argv and ("--safe-mode" in argv or "--bare" in argv)
    assert "--restricted" in argv and argv[argv.index("--tools") + 1] == ""
    assert Path(cwd).name.startswith("midstory-doctor-") and Path(cwd) != Path(tempfile.gettempdir())
    assert not Path(cwd).exists()  # removed afterwards


def test_doctor_live_fails_when_claude_answers_with_an_error(env, capsys):
    """Exit code 0 with output isn't enough: a signed-out Claude still prints a result, marked as an error."""
    home = make_home(env, capsys)
    script = fake_claude(env)
    script.write_text(script.read_text().replace("'is_error': False", "'is_error': True"))
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert code == 1 and "The test call to Claude failed" in out


@pytest.mark.parametrize("text, sentence", [
    ("Invalid API key · Please run /login", "Claude Code is not signed in: run `claude` once and sign in."),
    ("Claude AI usage limit reached|1770000000", "Claude Code has reached its usage limit"),
])
def test_doctor_live_says_which_cause_it_saw(env, capsys, text, sentence):
    home = make_home(env, capsys)
    script = fake_claude(env)
    error = {"type": "result", "subtype": "success", "is_error": True, "result": text}
    script.write_text(script.read_text().replace("print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '{}'}))",
                                                 f"print(json.dumps({error!r}))"))
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert code == 1 and f"The test call to Claude failed. {sentence}" in out
    assert "/login" not in out and "1770000000" not in out


@needs_git
def test_doctor_lookout_service_missing_is_a_note_and_not_running_is_a_problem(env, capsys, monkeypatch):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    missing = ["The Lookout service file lookout.plist is missing; run `midstory schedule install` to fix it.",
               "The Lookout service for this home is not loaded; run `midstory schedule install` to fix it."]
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: missing)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 0, out
    assert "note: The Lookout isn't set up to run in the background yet" in out and "PROBLEM" not in out
    stopped = ["The Lookout service for this home is installed but not running; run `midstory schedule install` to fix it."]
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: stopped)
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert code == 1 and "PROBLEM: The Lookout service for this home is installed but not running" in out


@needs_git
def test_doctor_lookout_service_different_is_a_problem_and_asks_for_the_service(env, capsys, monkeypatch):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    seen = {}
    diff = ["The Lookout service file lookout.plist is different from what Midstory writes now; run `midstory schedule install` to fix it."]
    monkeypatch.setattr(setup_cli.scheduler, "check", lambda *a, **k: (seen.update(k), diff)[1])
    code, out, err = run(capsys, "doctor", "--home", str(home))
    assert seen["lookout"] is True
    assert code == 1 and "PROBLEM: The Lookout service file lookout.plist is different" in out


@needs_git
def test_doctor_live_sets_the_claude_ai_mcp_variable_and_fails_on_tool_calls(env, capsys, monkeypatch):
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    seen = {}
    real = setup_cli.subprocess.run

    def fake_run(cmd, *a, **k):
        if "--tools" in cmd:
            seen["env"] = k.get("env")
            out = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}) + "\n"
            out += json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "{}"}) + "\n"
            return setup_cli.subprocess.CompletedProcess(cmd, 0, out, "")
        return real(cmd, *a, **k)

    monkeypatch.setattr(setup_cli.subprocess, "run", fake_run)
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert seen["env"]["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert "The test call to Claude failed" in out


@needs_git
@pytest.mark.parametrize("tool, passes", [("StructuredOutput", True), ("Read", False)])
def test_doctor_live_accepts_the_structured_output_tool_and_no_other(env, capsys, monkeypatch, tool, passes):
    """Claude Code hands back a --json-schema answer as a StructuredOutput tool call. That alone is a success (it said "sign in"
    to everyone who was signed in); any other tool call still fails the check."""
    home = make_home(env, capsys)
    approve_all(home)
    fake_claude(env)
    real = setup_cli.subprocess.run

    def fake_run(cmd, *a, **k):
        if "--tools" in cmd:
            out = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool}]}}) + "\n"
            out += json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "{}",
                               "structured_output": {}}) + "\n"
            return setup_cli.subprocess.CompletedProcess(cmd, 0, out, "")
        return real(cmd, *a, **k)

    monkeypatch.setattr(setup_cli.subprocess, "run", fake_run)
    code, out, err = run(capsys, "doctor", "--live", "--home", str(home))
    assert ("sign-in works" in out) is passes
    assert ("The test call to Claude failed" in out) is not passes


def test_claude_version_and_help_are_cached_for_ten_minutes_when_asked(env, monkeypatch):
    fake_claude(env)
    monkeypatch.setattr(setup_cli, "_CLAUDE_CACHE", {})
    calls = []
    real = setup_cli._run_quiet
    monkeypatch.setattr(setup_cli, "_run_quiet", lambda cmd, *a, **k: (calls.append(cmd[1]), real(cmd, *a, **k))[1])
    now = [1000.0]
    clock = lambda: now[0]
    first = setup_cli._check_claude(False, cached=True, clock=clock)
    assert calls == ["--version", "--help"]
    now[0] += 599
    assert setup_cli._check_claude(False, cached=True, clock=clock) == first and len(calls) == 2
    setup_cli._check_claude(False, clock=clock)  # not asking for the cache (the command line, the sign-in button): fresh
    assert len(calls) == 4
    now[0] += 2
    setup_cli._check_claude(False, cached=True, clock=clock)  # past ten minutes since the cached copy
    assert len(calls) == 6


def test_init_gives_the_new_home_the_plugin_claude_md(env, capsys):
    from midstory.cli.session import plugin_dir

    home = make_home(env, capsys)
    template = (plugin_dir() / "templates" / "home-CLAUDE.md").read_text(encoding="utf-8")
    assert (home / "CLAUDE.md").read_text(encoding="utf-8") == template


def test_init_never_overwrites_an_existing_claude_md(env, capsys, monkeypatch):
    from midstory import setup_actions

    seen = {}
    real = setup_actions._copy_home_claude_md

    def pre_existing(home):
        (home / "CLAUDE.md").write_text("mine\n", encoding="utf-8")
        real(home)
        seen["text"] = (home / "CLAUDE.md").read_text(encoding="utf-8")

    monkeypatch.setattr(setup_actions, "_copy_home_claude_md", pre_existing)
    make_home(env, capsys)
    assert seen["text"] == "mine\n"
