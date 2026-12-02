"""The [lookout] table of config.toml and how `midstory lookout` uses it. Nothing listens on a port."""

import pytest
from runner_env import Env

from midstory import config
from midstory.cli import main
from midstory.errors import ConfigError
from midstory.lookout import server as lookout_server

BASE = 'schema = "midstory.config/1"\n[notes]\nroot = "{root}"\n'


def load(tmp_path, extra=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text((BASE + extra).replace("{root}", str(tmp_path / "notes")))
    return config.load(home)


def test_defaults(tmp_path):
    cfg = load(tmp_path)
    assert (cfg.lookout_host, cfg.lookout_port, cfg.lookout_allowed_hosts) == ("127.0.0.1", 8765, ())


def test_values_are_read(tmp_path):
    cfg = load(tmp_path, '[lookout]\nhost = "127.0.0.2"\nport = 9000\nallowed_hosts = ["laptop.example.com", "laptop.example.com", "pat.example.net"]\n')
    assert (cfg.lookout_host, cfg.lookout_port) == ("127.0.0.2", 9000)
    assert cfg.lookout_allowed_hosts == ("laptop.example.com", "pat.example.net")


@pytest.mark.parametrize(
    "body",
    [
        "[lookout]\nport = 'x'",
        "[lookout]\nport = true",
        "[lookout]\nport = -1",
        "[lookout]\nport = 70000",
        "[lookout]\nhost = ''",
        "[lookout]\nhost = 'a b'",
        "[lookout]\nhost = 5",
        "[lookout]\nallowed_hosts = 'laptop.example.com'",
        "[lookout]\nallowed_hosts = [1]",
        "[lookout]\nallowed_hosts = ['']",
        "[lookout]\nallowed_hosts = ['a b']",
        "[lookout]\nbogus = 1",
        "lookout = 3",
    ],
)
def test_bad_values_are_refused_with_a_sentence(tmp_path, body):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, body)
    assert "config.toml" in str(e.value) and str(e.value).endswith((".", "]"))


@pytest.fixture
def lookout(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("MIDSTORY_HOME", str(tmp_path / "home"))
    env = Env(tmp_path)
    calls = {}

    class Fake:
        server_address = ("127.0.0.1", 1)

        def serve_forever(self):
            pass

        def server_close(self):
            pass

    def fake_make_server(home, ctx, host, port, allowed):
        calls.update(host=host, port=port, allowed=allowed)
        return Fake()

    monkeypatch.setattr(lookout_server, "make_server", fake_make_server)
    return env, calls


def set_lookout(env, text):
    path = env.home / "config.toml"
    path.write_text(path.read_text() + text)


def test_lookout_command_defaults(lookout):
    _, calls = lookout
    assert main(["lookout"]) == 0
    assert calls == {"host": "127.0.0.1", "port": 8765, "allowed": ()}


def test_lookout_command_uses_the_config(lookout):
    env, calls = lookout
    set_lookout(env, '\n[lookout]\nhost = "127.0.0.1"\nport = 9100\nallowed_hosts = ["laptop.example.com"]\n')
    assert main(["lookout"]) == 0
    assert calls == {"host": "127.0.0.1", "port": 9100, "allowed": ("laptop.example.com",)}


def test_flags_win_over_the_config(lookout):
    env, calls = lookout
    set_lookout(env, '\n[lookout]\nhost = "127.0.0.2"\nport = 9100\nallowed_hosts = ["laptop.example.com"]\n')
    assert main(["lookout", "--host", "::1", "--port", "0", "--allow-host", "pat.example.net"]) == 0
    assert calls == {"host": "::1", "port": 0, "allowed": ("pat.example.net",)}


def test_a_bad_lookout_table_stops_the_command_with_a_sentence(lookout, capsys):
    env, calls = lookout
    set_lookout(env, "\n[lookout]\nport = 'x'\n")
    assert main(["lookout"]) == 1
    assert "port in [lookout]" in capsys.readouterr().err
    assert calls == {}


def test_an_old_hub_table_gets_a_rename_error(tmp_path):
    with pytest.raises(ConfigError) as exc:
        load(tmp_path, "[hub]\nport = 9000\n")
    assert "[hub]" in str(exc.value) and "[lookout]" in str(exc.value)
