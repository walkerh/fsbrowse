"""Settings, the state file, and verification (see docs/SPEC.md, "Launch
and CLI")."""

import errno
import json
import os
import socket
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from fsbrowse import daemon
from fsbrowse.daemon import FOREIGN, RUNNING, STALE, DaemonError


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "user"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


@pytest.fixture
def config(config_home):
    path = config_home / "fsb" / "config.toml"
    path.parent.mkdir()
    return path


@pytest.fixture
def impostor():
    """Something else on a loopback port: answers every request with 404."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        def log_message(self, format, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


# Verification


def test_running_server_verifies(running):
    status, state = daemon.current()
    assert status == RUNNING
    assert state["port"] == running.port
    assert state["token"] == running.token


def test_server_with_another_token_is_foreign(running):
    state = daemon.read_state() | {"token": "not-the-token"}
    assert daemon.check(state) == FOREIGN


def test_other_program_on_the_port_is_foreign(running, impostor):
    state = daemon.read_state() | {"port": impostor}
    assert daemon.check(state) == FOREIGN


def test_dead_pid_is_stale_and_removed(running):
    state = daemon.read_state()
    write_raw_state(state | {"pid": dead_pid()})
    status, _ = daemon.current()
    assert status == STALE
    assert not daemon.state_path().exists()


def test_closed_port_is_stale(running):
    state = daemon.read_state() | {"port": free_port()}
    assert daemon.check(state) == STALE


def test_no_state_file_is_absent():
    assert daemon.current() == (daemon.ABSENT, None)


# State file


def test_state_file_is_private_from_the_start(running):
    # A permissive umask must not widen the modes.
    old = os.umask(0)
    try:
        daemon.write_state(running)
    finally:
        os.umask(old)
    assert mode_of(daemon.state_path()) == 0o600
    assert mode_of(daemon.state_dir()) == 0o700


def test_existing_state_dir_is_made_private(running):
    daemon.state_dir().chmod(0o755)
    daemon.write_state(running)
    assert mode_of(daemon.state_dir()) == 0o700


def test_state_holds_the_server_details(running, served_root):
    state = json.loads(daemon.state_path().read_text())
    assert state["pid"] == os.getpid()
    assert state["port"] == running.port
    assert state["root"] == str(served_root)
    assert state["token"] == running.token
    assert state["started"]


def test_state_file_is_per_host(monkeypatch, state_home):
    monkeypatch.setattr(daemon.socket, "gethostname", lambda: "login1.cluster.org")
    assert daemon.state_path() == state_home / "fsb" / "server-login1.json"
    assert daemon.log_path() == state_home / "fsb" / "server-login1.log"


def test_remove_state_leaves_another_servers_file(running):
    daemon.remove_state(os.getpid() + 1)
    assert daemon.state_path().exists()
    daemon.remove_state(os.getpid())
    assert not daemon.state_path().exists()


@pytest.mark.parametrize(
    "change",
    [
        {"pid": 0},
        {"pid": -1},
        {"pid": 1},
        {"pid": "123"},
        {"pid": True},
        {"port": 0},
        {"port": 70000},
        {"token": None},
    ],
)
def test_unusable_state_is_ignored(running, change):
    write_raw_state(daemon.read_state() | change)
    assert daemon.read_state() is None


def test_corrupt_state_is_ignored(state_home):
    path = daemon.ensure_state_dir() / daemon.state_path().name
    path.write_text("{not json")
    assert daemon.read_state() is None


# Settings


def test_root_defaults_to_home_and_port_to_default(home):
    settings = daemon.resolve_settings()
    assert settings == daemon.Settings(home, daemon.DEFAULT_PORT)


def test_config_file_sets_root_and_port(home, config):
    (home / "work").mkdir()
    config.write_text('root = "~/work"\nport = 9001\n')
    assert daemon.resolve_settings() == daemon.Settings(home / "work", 9001)


def test_options_override_config(home, config, tmp_path):
    config.write_text('root = "~"\nport = 9001\n')
    settings = daemon.resolve_settings(str(tmp_path), 9002)
    assert settings == daemon.Settings(tmp_path, 9002)


def test_relative_root_is_made_absolute(home, monkeypatch):
    monkeypatch.chdir(home)
    (home / "sub").mkdir()
    assert daemon.resolve_settings("sub/../sub").root == home / "sub"


@pytest.mark.parametrize(
    "text, message",
    [
        ("prot = 1\n", "unknown key: prot"),
        ("port = 0\n", "bad port"),
        ('port = "8000"\n', "bad port"),
        ("port = true\n", "bad port"),
        ('root = ""\n', "bad root"),
        ("port = \n", "bad config"),
    ],
)
def test_bad_config_fails_naming_the_problem(home, config, text, message):
    config.write_text(text)
    with pytest.raises(DaemonError) as exc:
        daemon.resolve_settings()
    assert exc.value.code == 2
    assert message in str(exc.value)
    assert str(config) in str(exc.value)


def test_root_must_be_a_directory(tmp_path):
    with pytest.raises(DaemonError) as exc:
        daemon.resolve_settings(str(tmp_path / "nope"))
    assert exc.value.code == 2
    assert "not a directory" in str(exc.value)


def test_pseudo_filesystem_root_is_refused():
    with pytest.raises(DaemonError) as exc:
        daemon.resolve_settings("/dev")
    assert exc.value.code == 2
    assert "pseudo-filesystem" in str(exc.value)


def test_port_in_use_message_names_the_config():
    e = OSError(errno.EADDRINUSE, "Address already in use")
    message = daemon.bind_failure_message(8471, e)
    assert "port 8471 is in use" in message
    assert str(daemon.config_file()) in message


def test_serve_reports_a_taken_port(running, served_root):
    settings = daemon.Settings(served_root, running.port)
    with pytest.raises(DaemonError) as exc:
        daemon.serve(settings, [])
    assert f"port {running.port} is in use" in str(exc.value)


# Helpers


def write_raw_state(state: dict):
    daemon.state_path().write_text(json.dumps(state))


def dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def mode_of(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)
