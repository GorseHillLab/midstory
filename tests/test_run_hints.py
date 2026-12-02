"""A newcomer is told how to make a job run now: in `--help` and in `status` when a job has never run."""

import re

import pytest
from runner_env import Env

from midstory.cli import main


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    return Env(tmp_path)


def test_help_says_how_to_run_a_job_now(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--help"])
    assert stop.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "midstory run JOB" in out and "--dry-run" in out and "change nothing" in out


def test_status_with_a_job_that_never_ran_says_how_to_run_it(env, capsys):
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "midstory run JOB" in out
    named = re.search(r"midstory run (\S+) --dry-run", out)
    assert named and named.group(1) in {j.full_id for m in env.modules.values() for j in m.jobs}


def test_status_gives_no_hint_once_every_job_has_run(env, capsys):
    jobs = [j.full_id for m in env.modules.values() for j in m.jobs]
    for job in jobs:
        assert main(["run", job, "--recorded", str(env.recorded(job))]) in (0, 1)
    capsys.readouterr()
    assert main(["status"]) == 0
    assert "midstory run JOB" not in capsys.readouterr().out
