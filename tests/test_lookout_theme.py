"""The Lookout's colour theme setting: the saved file, POST /theme, and the field on the summary route.
Invented data only; the only network is 127.0.0.1 on port 0."""

import json
import os
import re
import stat

import pytest
from test_lookout import env, origin, req, token  # noqa: F401 - `env` is a fixture
from test_lookout_api import call, pair_app

from midstory.lookout import server, theme

FILE = "theme.json"


def path(e):
    return e.home / "state" / FILE


def post(e, fields, **kw):
    return req(e, "POST", "/theme", body=fields, headers=origin(e), **kw)


def good(e, name="night"):
    return {"token": token(e), "theme": name}


# ------------------------------------------------------------------------------------------------------- load and save


def test_load_gives_system_for_anything_unusable(tmp_path):
    assert theme.load(tmp_path) == "system"  # no file
    (tmp_path / "state").mkdir()
    file = tmp_path / "state" / FILE
    for body in (b"garbage", b"[]", b'["night"]', b'{"theme": "neon"}', b'{"theme": 3}', b"{}", b'{"theme": ["night"]}',
                 b'{"theme": "night", "pad": "' + b"x" * 2048 + b'"}', b"[" * 5000):
        file.write_bytes(body)
        assert theme.load(tmp_path) == "system", body[:20]
    file.unlink()
    file.mkdir()  # not a regular file
    assert theme.load(tmp_path) == "system"


def test_load_gives_the_saved_name(tmp_path):
    (tmp_path / "state").mkdir()
    for name in theme.THEMES:
        (tmp_path / "state" / FILE).write_text(json.dumps({"theme": name}))
        assert theme.load(tmp_path) == name


def test_the_names_are_the_six_and_system_is_the_default():
    assert theme.THEMES == ("system", "classic", "backlight", "paper", "night", "amber") and theme.DEFAULT == "system"
    assert set(theme.LABELS) == set(theme.THEMES) and theme.LABELS["system"] == "Match the system"


def test_save_round_trips_and_keeps_only_the_name(tmp_path):
    theme.save(tmp_path, "amber")
    assert theme.load(tmp_path) == "amber"
    assert json.loads((tmp_path / "state" / FILE).read_text()) == {"theme": "amber"}
    assert [p.name for p in (tmp_path / "state").iterdir()] == [FILE]  # no temp file left behind
    theme.save(tmp_path, "paper")
    assert theme.load(tmp_path) == "paper" and [p.name for p in (tmp_path / "state").iterdir()] == [FILE]


@pytest.mark.parametrize("bad", ["neon", "", "Night", "../night", None, 3, ["night"]])
def test_save_refuses_an_unknown_name_and_writes_nothing(tmp_path, bad):
    with pytest.raises(ValueError):
        theme.save(tmp_path, bad)
    assert not (tmp_path / "state").exists()
    theme.save(tmp_path, "night")
    with pytest.raises(ValueError):
        theme.save(tmp_path, bad)
    assert theme.load(tmp_path) == "night"


# ----------------------------------------------------------------------------------------------------------- POST /theme


def test_a_good_post_saves_and_goes_back_to_setup_with_a_flash(env):
    status, headers, _ = post(env, good(env))
    assert status == 303 and re.fullmatch(r"/setup\?m=[A-Za-z0-9_-]+", headers["Location"])
    assert theme.load(env.home) == "night"
    assert env.server.take_flash(headers["Location"].split("m=")[1]) == ("ok", "Theme: Night.")
    status, headers, _ = post(env, good(env, "system"))
    assert status == 303 and theme.load(env.home) == "system"
    assert env.server.take_flash(headers["Location"].split("m=")[1]) == ("ok", "Theme: Match the system.")


@pytest.mark.parametrize("bad", ["neon", "", "NIGHT", "night ", "../x", "<b>"])
def test_a_bad_name_saves_nothing(env, bad):
    theme.save(env.home, "paper")
    assert post(env, good(env, bad))[0] == 400
    assert post(env, {"token": token(env)})[0] == 400  # no theme field at all
    assert theme.load(env.home) == "paper"


def test_a_missing_or_wrong_token_saves_nothing(env):
    assert post(env, {"theme": "night"})[0] == 403
    assert post(env, {"token": "not-the-token", "theme": "night"})[0] == 403
    assert not path(env).exists()


def test_a_post_from_another_origin_saves_nothing(env):
    status, _, _ = req(env, "POST", "/theme", body=good(env), headers={"Origin": "http://192.0.2.9"})
    assert status == 403 and not path(env).exists()


def test_a_paired_phone_may_post_it(env, monkeypatch):
    monkeypatch.setattr(server._Handler, "_client_ip", lambda self: "192.0.2.77")  # a documentation-only address: not this computer
    assert post(env, good(env, "backlight"))[0] == 303 and theme.load(env.home) == "backlight"


def test_an_unpaired_request_cannot_post_it(env):
    assert post(env, good(env), paired=False)[0] == 401 and not path(env).exists()


def test_a_get_of_theme_is_not_a_route(env):
    assert req(env, "GET", "/theme")[0] == 404


def test_a_damaged_file_never_breaks_a_page_and_a_post_repairs_it(env):
    (env.home / "state").mkdir(exist_ok=True)
    path(env).write_text("not json")
    assert req(env, "GET", "/setup")[0] == 200
    assert post(env, good(env, "classic"))[0] == 303 and theme.load(env.home) == "classic"


# ------------------------------------------------------------------------------------------------------ the summary field


def test_the_summary_carries_the_theme(env):
    token_ = pair_app(env)
    status, _, body = call(env, "GET", "/api/v1/summary", token=token_)
    assert status == 200 and body["schema"] == "midstory.api.summary/1" and body["theme"] == "system"
    theme.save(env.home, "amber")
    assert call(env, "GET", "/api/v1/summary", token=token_)[2]["theme"] == "amber"
    path(env).write_text("garbage")
    assert call(env, "GET", "/api/v1/summary", token=token_)[2]["theme"] == "system"


# ------------------------------------------------------------------------------------- hostile files, errors, gates


def test_a_linked_file_reads_as_system_and_a_save_replaces_the_link_not_its_target(tmp_path):
    (tmp_path / "state").mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text('{"theme": "night"}')
    link = tmp_path / "state" / FILE
    link.symlink_to(target)
    assert theme.load(tmp_path) == "system"
    theme.save(tmp_path, "amber")
    assert not link.is_symlink() and theme.load(tmp_path) == "amber"
    assert target.read_text() == '{"theme": "night"}'


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
def test_a_named_pipe_reads_as_system_without_hanging(tmp_path):
    (tmp_path / "state").mkdir()
    os.mkfifo(tmp_path / "state" / FILE)
    assert theme.load(tmp_path) == "system"


def test_the_saved_file_is_private(tmp_path):
    theme.save(tmp_path, "paper")
    assert stat.S_IMODE((tmp_path / "state" / FILE).stat().st_mode) == 0o600


def assert_error_redirect(e, resp):
    status, headers, _ = resp
    assert status == 303 and re.fullmatch(r"/setup\?m=[A-Za-z0-9_-]+", headers["Location"])
    kind, _text = e.server.take_flash(headers["Location"].split("m=")[1])
    assert kind == "error"


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores folder permissions")
def test_a_read_only_state_folder_gives_an_error_message_and_no_temporary_file(env):
    folder = env.home / "state"
    folder.mkdir(exist_ok=True)
    folder.chmod(0o500)
    try:
        assert_error_redirect(env, post(env, good(env)))
        assert [p.name for p in folder.iterdir() if p.name.startswith(".tmp")] == []
    finally:
        folder.chmod(0o700)


def test_a_directory_in_place_of_the_file_gives_an_error_message_and_no_temporary_file(env):
    (env.home / "state").mkdir(exist_ok=True)
    path(env).mkdir()
    assert_error_redirect(env, post(env, good(env)))
    assert [p.name for p in (env.home / "state").iterdir() if p.name.startswith(".tmp")] == []


def test_a_refused_name_is_written_nowhere_under_the_home(env):
    marker = "zzneonmarker"
    assert post(env, good(env, marker))[0] == 400
    with pytest.raises(ValueError):
        theme.save(env.home, marker)
    for file in env.home.rglob("*"):
        if file.is_file():
            assert marker.encode() not in file.read_bytes(), file


def test_a_foreign_host_gets_421(env):
    status, _, _ = req(env, "POST", "/theme", body=good(env), headers=origin(env), host="evil.example")
    assert status == 421 and not path(env).exists()


def test_no_origin_and_no_referer_gets_403(env):
    assert req(env, "POST", "/theme", body=good(env))[0] == 403 and not path(env).exists()


def test_a_bearer_token_is_not_the_pairing_cookie(env):
    bearer = {"Authorization": f"Bearer {pair_app(env)}", **origin(env)}
    status, _, _ = req(env, "POST", "/theme", body=good(env), headers=bearer, paired=False)
    assert status == 401 and not path(env).exists()


def test_a_double_slash_path_from_a_phone_saves_the_theme_but_is_no_way_into_setup(env, monkeypatch):
    monkeypatch.setattr(server._Handler, "_client_ip", lambda self: "192.0.2.77")
    assert req(env, "POST", "//theme", body=good(env, "paper"), headers=origin(env))[0] == 303
    assert theme.load(env.home) == "paper"
    assert req(env, "POST", "//setup/demo", body={"token": token(env)}, headers=origin(env))[0] == 403


def test_the_summary_still_answers_when_the_theme_read_raises(env, monkeypatch):
    token_ = pair_app(env)

    def boom(home):
        raise RuntimeError("nope")

    monkeypatch.setattr(theme, "load", boom)
    status, _, body = call(env, "GET", "/api/v1/summary", token=token_)
    assert status == 200 and body["theme"] == "system"


def test_the_renderer_uses_the_one_list_of_names():
    from midstory.lookout import render

    assert render.THEME_NAMES == theme.THEMES
