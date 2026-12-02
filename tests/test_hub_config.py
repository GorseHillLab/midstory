"""The [hub] table of config.toml and how `midstory hub` uses it. Nothing listens on a port."""

import pytest
from runner_env import Env

from midstory import config
from midstory.cli import main
from midstory.errors import ConfigError
from midstory.hub import server as hub_server

BASE = 'schema = "midstory.config/1"\n[notes]\nroot = "{root}"\n'


def load(tmp_path, extra=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text((BASE + extra).replace("{root}", str(tmp_path / "notes")))
    return config.load(home)


def test_defaults(tmp_path):
    cfg = load(tmp_path)
    assert (cfg.hub_host, cfg.hub_port, cfg.hub_allowed_hosts) == ("127.0.0.1", 8765, ())


def test_values_are_read(tmp_path):
    cfg = load(tmp_path, '[hub]\nhost = "127.0.0.2"\nport = 9000\nallowed_hosts = ["laptop.example.com", "laptop.example.com", "pat.example.net"]\n')
    assert (cfg.hub_host, cfg.hub_port) == ("127.0.0.2", 9000)
    assert cfg.hub_allowed_hosts == ("laptop.example.com", "pat.example.net")


@pytest.mark.parametrize(
    "body",
    [
        "[hub]\nport = 'x'",
        "[hub]\nport = true",
        "[hub]\nport = -1",
        "[hub]\nport = 70000",
        "[hub]\nhost = ''",
        "[hub]\nhost = 'a b'",
        "[hub]\nhost = 5",
        "[hub]\nallowed_hosts = 'laptop.example.com'",
        "[hub]\nallowed_hosts = [1]",
        "[hub]\nallowed_hosts = ['']",
        "[hub]\nallowed_hosts = ['a b']",
        "[hub]\nbogus = 1",
        "hub = 3",
    ],
)
def test_bad_values_are_refused_with_a_sentence(tmp_path, body):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, body)
    assert "config.toml" in str(e.value) and str(e.value).endswith((".", "]"))


@pytest.fixture
def hub(tmp_path, monkeypatch):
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

    monkeypatch.setattr(hub_server, "make_server", fake_make_server)
    return env, calls


def set_hub(env, text):
    path = env.home / "config.toml"
    path.write_text(path.read_text() + text)


def test_hub_command_defaults(hub):
    _, calls = hub
    assert main(["hub"]) == 0
    assert calls == {"host": "127.0.0.1", "port": 8765, "allowed": ()}


def test_hub_command_uses_the_config(hub):
    env, calls = hub
    set_hub(env, '\n[hub]\nhost = "127.0.0.1"\nport = 9100\nallowed_hosts = ["laptop.example.com"]\n')
    assert main(["hub"]) == 0
    assert calls == {"host": "127.0.0.1", "port": 9100, "allowed": ("laptop.example.com",)}


def test_flags_win_over_the_config(hub):
    env, calls = hub
    set_hub(env, '\n[hub]\nhost = "127.0.0.2"\nport = 9100\nallowed_hosts = ["laptop.example.com"]\n')
    assert main(["hub", "--host", "::1", "--port", "0", "--allow-host", "pat.example.net"]) == 0
    assert calls == {"host": "::1", "port": 0, "allowed": ("pat.example.net",)}


def test_a_bad_hub_table_stops_the_command_with_a_sentence(hub, capsys):
    env, calls = hub
    set_hub(env, "\n[hub]\nport = 'x'\n")
    assert main(["hub"]) == 1
    assert "port in [hub]" in capsys.readouterr().err
    assert calls == {}
