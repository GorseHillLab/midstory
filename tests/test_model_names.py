"""Questions name the model as the config maps it ("Claude Haiku"), never "the small model"."""

import pytest

from midstory import approvals, asks, manifest
from tests.test_approvals import load, mods


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


@pytest.mark.parametrize("tier, name", [("small", "Claude Haiku"), ("medium", "Claude Sonnet"), ("large", "Claude Opus")])
def test_the_default_mapping_names_the_model(tmp_path, tier, name):
    m = load(tmp_path, jobs=[{"model": tier}])
    text = " ".join(manifest.widening(None, m))
    assert f"uses {name} and" in text
    assert "small model" not in text and "medium model" not in text and "large model" not in text


def test_the_configs_own_mapping_is_what_the_question_says(tmp_path):
    m = load(tmp_path, jobs=[{"model": "medium"}])
    assert "uses Claude Opus and" in " ".join(manifest.widening(None, m, {"medium": "opus"}))
    assert "uses Claude Haiku and" in " ".join(manifest.widening(None, m, {"medium": "claude-haiku-9"}))
    assert "uses the model my-local-model and" in " ".join(manifest.widening(None, m, {"medium": "my-local-model"}))


def test_a_costlier_model_in_an_update_is_named(tmp_path):
    old = load(tmp_path / "o")
    new = load(tmp_path / "n", jobs=[{"model": "large"}])
    out = manifest.widening(old, new, {"large": "opus"})
    assert any("now uses Claude Opus, which costs more" in s for s in out)


def test_the_module_question_carries_the_name(home, tmp_path):
    m = load(tmp_path / "a", jobs=[{"model": "small"}])
    approvals.review(home, mods(m), first_party_root=tmp_path / "pkg", models={"small": "haiku"})
    [ask] = asks.list_open(home)
    assert "uses Claude Haiku and" in ask.body and "small model" not in ask.body
    assert approvals.pending_widening(home, m, {"small": "sonnet"})[-1].count("Claude Sonnet") == 1
