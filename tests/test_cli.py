"""The `fsb` command line (see docs/SPEC.md, "Launch and CLI")."""

import json
import socket
import subprocess
import sys
from urllib.parse import urlsplit

import pytest

from fsbrowse import cli, daemon
from fsbrowse.keymap import config_text


@pytest.fixture
def opened(monkeypatch):
    """URLs passed to the browser."""
    urls = []

    def fake_open(url):
        urls.append(url)
        return True

    monkeypatch.setattr(cli.webbrowser, "open", fake_open)
    monkeypatch.setattr(cli, "can_open_browser", lambda: True)
    return urls


@pytest.fixture
def in_dir(monkeypatch):
    def chdir(path):
        monkeypatch.chdir(path)
        monkeypatch.setenv("PWD", str(path))

    return chdir


# Opening tabs


def test_open_current_directory(running, served_root, opened, in_dir):
    in_dir(served_root / "projects")
    assert cli.main([]) == 0
    url = urlsplit(opened.pop())
    assert (url.hostname, url.port) == ("127.0.0.1", running.port)
    assert url.path == "/"
    assert url.query == f"token={running.token}"
    assert url.fragment == "/projects"


def test_open_root_is_empty_hash(running, served_root, opened, in_dir):
    in_dir(served_root)
    cli.main([])
    assert urlsplit(opened.pop()).fragment == "/"


def test_open_file_and_encoded_names(running, served_root, opened, in_dir):
    in_dir(served_root)
    cli.main(["projects/notes.md"])
    assert urlsplit(opened.pop()).fragment == "/projects/notes.md"
    cli.main(["projects/a b%c"])
    assert urlsplit(opened.pop()).fragment == "/projects/a%20b%25c"


def test_open_absolute_and_dotted_paths(running, served_root, opened, in_dir):
    in_dir(served_root / "projects")
    cli.main([str(served_root / "projects" / ".." / "projects" / "notes.md")])
    assert urlsplit(opened.pop()).fragment == "/projects/notes.md"
    cli.main([".."])
    assert urlsplit(opened.pop()).fragment == "/"


def test_open_through_symlinked_pwd(running, served_root, opened, in_dir, tmp_path):
    link = tmp_path / "shortcut"
    link.symlink_to(served_root / "projects")
    in_dir(link)
    cli.main([])
    assert urlsplit(opened.pop()).fragment == "/projects"


def test_open_through_symlinked_root(tmp_path, opened, in_dir, monkeypatch):
    # The server's root is a symlink; the shell's PWD is the real path.
    real = tmp_path / "real"
    (real / "sub").mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    state = {"pid": 2, "port": 1, "root": str(tmp_path / "link"), "token": "t"}
    in_dir(real / "sub")
    assert urlsplit(cli.tab_url(state, ".")).fragment == "/sub"


def test_open_outside_root_fails(running, opened, tmp_path, capsys):
    assert cli.main([str(tmp_path)]) == 1
    assert "outside the server's root" in capsys.readouterr().err
    assert opened == []


def test_open_missing_path_fails(running, opened, capsys):
    assert cli.main(["no-such-thing"]) == 1
    assert "no such file or directory" in capsys.readouterr().err
    assert opened == []


def test_open_without_server_fails(opened, capsys):
    assert cli.main([]) == 1
    assert "no server running; start one with: fsb start" in capsys.readouterr().err
    assert opened == []


def test_open_never_sends_token_to_a_foreign_server(running, opened, capsys):
    state = daemon.read_state()
    daemon.state_path().write_text(
        json.dumps(state | {"token": "zz-recorded-token-zz"})
    )
    assert cli.main([]) == 1
    captured = capsys.readouterr()
    assert "not sent the token" in captured.err
    assert opened == []
    assert "zz-recorded-token-zz" not in captured.out + captured.err


def test_no_browser_prints_url_and_tunnel_hint(running, served_root, in_dir, capsys):
    in_dir(served_root)
    assert cli.main(["--no-browser"]) == 0
    out = capsys.readouterr().out
    port, token = running.port, running.token
    assert f"http://127.0.0.1:{port}/?token={token}#/" in out
    assert f"ssh -L {port}:localhost:{port} HOST" in out
    assert f"http://localhost:{port}/?token={token}#/" in out


def test_url_prints_only_the_url(running, served_root, in_dir, capsys):
    in_dir(served_root)
    assert cli.main(["url", "projects"]) == 0
    out = capsys.readouterr().out
    assert out == f"http://127.0.0.1:{running.port}/?token={running.token}#/projects\n"


def test_no_browser_on_linux_without_display(monkeypatch):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert not cli.can_open_browser()
    monkeypatch.setenv("DISPLAY", ":0")
    assert cli.can_open_browser()


# Server commands


def test_status_running(running, capsys):
    assert cli.main(["status"]) == 0
    assert f"running: root {running.launch_root}" in capsys.readouterr().out


def test_status_not_running(capsys):
    assert cli.main(["status"]) == 1
    assert capsys.readouterr().out == "not running\n"


def test_start_when_running_only_confirms(running, monkeypatch, capsys):
    monkeypatch.setattr(daemon, "spawn", fail_if_called)
    assert cli.main(["start"]) == 0
    assert "already running" in capsys.readouterr().out


def test_serve_when_running_refuses(running, capsys):
    assert cli.main(["serve", "--port", str(running.port)]) == 1
    assert "already running" in capsys.readouterr().err


def test_start_rejects_bad_keymap(config_home, monkeypatch, capsys):
    monkeypatch.setattr(daemon, "spawn", fail_if_called)
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text('nope = ["x"]\n')
    assert cli.main(["start"]) == 2
    err = capsys.readouterr().err
    assert "bad keymap" in err
    assert "nope" in err


def test_start_rejects_pseudo_filesystem_root(monkeypatch, capsys):
    monkeypatch.setattr(daemon, "spawn", fail_if_called)
    assert cli.main(["start", "--root", "/dev"]) == 2
    assert "pseudo-filesystem" in capsys.readouterr().err


def test_stop_does_not_signal_a_foreign_server(running, monkeypatch):
    monkeypatch.setattr(daemon, "stop", fail_if_called)
    state = daemon.read_state()
    daemon.state_path().write_text(
        json.dumps(state | {"token": "zz-recorded-token-zz"})
    )
    assert cli.main(["stop"]) == 1


def test_stop_when_not_running(capsys):
    assert cli.main(["stop"]) == 0
    assert capsys.readouterr().out == "not running\n"


@pytest.mark.integration
def test_start_status_open_stop(tmp_path, capsys):
    root = tmp_path / "srv"
    (root / "sub").mkdir(parents=True)
    port = str(free_port())
    try:
        assert cli.main(["start", "--root", str(root), "--port", port]) == 0
        assert "started" in capsys.readouterr().out
        assert cli.main(["start"]) == 0
        assert "already running" in capsys.readouterr().out
        assert cli.main(["status"]) == 0
        assert "running" in capsys.readouterr().out
        assert cli.main(["url", str(root / "sub")]) == 0
        url = capsys.readouterr().out.strip()
        assert url.startswith(f"http://127.0.0.1:{port}/?token=")
        assert url.endswith("#/sub")
    finally:
        assert cli.main(["stop"]) == 0
    assert "stopped" in capsys.readouterr().out
    assert not daemon.state_path().exists()
    assert cli.main(["status"]) == 1


# Arguments


@pytest.mark.parametrize(
    "argv, command",
    [
        ([], "open"),
        (["--no-browser"], "open"),
        (["docs"], "open"),
        (["./start"], "open"),
        (["open", "start"], "open"),
        (["start"], "start"),
        (["stop"], "stop"),
        (["url"], "url"),
        (["write-keys"], "write-keys"),
    ],
)
def test_dispatch(argv, command):
    args = cli.parse_args(argv)
    assert args.func is getattr(cli, "cmd_" + command.replace("-", "_"))


def test_path_named_like_a_command():
    assert cli.parse_args(["./start"]).path == "./start"


@pytest.mark.parametrize("command", [*cli.COMMANDS, None])
def test_every_command_has_help(command):
    argv = [sys.executable, "-m", "fsbrowse.cli"]
    argv += [command, "--help"] if command else ["--help"]
    result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert result.stdout.startswith("usage: fsb")


def test_bad_port_option(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["start", "--port", "70000"])
    assert exc.value.code == 2
    assert "not a port number" in capsys.readouterr().err


# write-keys


def test_write_keys_creates_config(config_home, capsys):
    assert cli.main(["write-keys"]) == 0
    path = config_home / "fsb" / "keys.toml"
    assert path.read_text() == config_text()
    assert str(path) in capsys.readouterr().out


def test_write_keys_refuses_to_overwrite(config_home, capsys):
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text("mine\n")
    assert cli.main(["write-keys"]) == 1
    assert "--force" in capsys.readouterr().err
    assert path.read_text() == "mine\n"


def test_write_keys_force_overwrites(config_home):
    path = config_home / "fsb" / "keys.toml"
    path.parent.mkdir()
    path.write_text("mine\n")
    assert cli.main(["write-keys", "--force"]) == 0
    assert path.read_text() == config_text()


# Helpers


def fail_if_called(*args, **kwargs):
    raise AssertionError("should not be called")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
