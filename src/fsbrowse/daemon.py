"""The long-running server's bookkeeping: settings from the config file,
the state file, verification, and starting, serving, and stopping (see
docs/SPEC.md, "Launch and CLI").

The state file holds the token, so it is private (`0600` in a `0700`
directory), and no client trusts it, or sends the token anywhere, until
`check` has seen the server prove it holds the token.
"""

import errno
import http.client
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fsbrowse.keymap import config_dir
from fsbrowse.server import (
    BIND_HOST,
    FsbServer,
    hello_digest,
    is_pseudo_fs,
    make_server,
    same_secret,
)

DEFAULT_PORT = 8471
CONFIG_KEYS = {"port", "root"}
START_TIMEOUT_SECONDS = 10.0
STOP_TIMEOUT_SECONDS = 5.0
POLL_SECONDS = 0.05
HELLO_TIMEOUT_SECONDS = 2.0
LOG_TAIL_LINES = 20

# What `check` finds behind a state file.
ABSENT = "absent"  # no state file
RUNNING = "running"  # the server answered with proof of the token
STALE = "stale"  # nothing is there any more
FOREIGN = "foreign"  # something else answers on the port


class DaemonError(Exception):
    """A problem to report and exit with `code` (2: bad usage or config)."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Settings:
    root: Path  # absolute, symlinks kept
    port: int


# Public API


def resolve_settings(root: str | None = None, port: int | None = None) -> Settings:
    """Options over the config file over the defaults; the root checked."""
    config = load_config()
    raw = root or config.get("root") or str(Path.home())
    path = Path(os.path.abspath(os.path.expanduser(raw)))
    if not path.is_dir():
        raise DaemonError(f"not a directory: {path}", code=2)
    if is_pseudo_fs(path.resolve()):
        raise DaemonError(
            f"refusing to serve a system pseudo-filesystem: {path}", code=2
        )
    return Settings(path, port or config.get("port") or DEFAULT_PORT)


def current() -> tuple[str, dict | None]:
    """This host's server: its status and state. A stale state file is
    removed."""
    state = read_state()
    if state is None:
        return ABSENT, None
    status = check(state)
    if status == STALE:
        remove_state(state["pid"])
    return status, state


def check(state: dict) -> str:
    """RUNNING only if the state's pid is alive and the server on its port
    proves it holds the state's token."""
    if not pid_alive(state["pid"]):
        return STALE
    nonce = secrets.token_urlsafe(16)
    try:
        answer = hello(state["port"], nonce)
    except ConnectionRefusedError:
        return STALE
    except (OSError, http.client.HTTPException):
        return FOREIGN
    if answer is None:
        return FOREIGN
    if not same_secret(answer, hello_digest(state["token"], nonce)):
        return FOREIGN
    return RUNNING


def spawn(settings: Settings) -> dict:
    """Start `fsb serve` detached, and return its state once it verifies.
    On failure, the error carries the end of the log."""
    ensure_state_dir()
    log = log_path()
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "fsbrowse.cli",
                "serve",
                "--root",
                str(settings.root),
                "--port",
                str(settings.port),
            ],
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd="/",
        )
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise DaemonError(failure_message("the server exited", log))
        state = read_state()
        if state and state["pid"] == proc.pid and check(state) == RUNNING:
            return state
        time.sleep(POLL_SECONDS)
    proc.terminate()
    raise DaemonError(failure_message("the server did not start in time", log))


def serve(settings: Settings, keymap: list[dict]):
    """Run the server in the foreground until SIGTERM or Ctrl-C. The state
    file exists only while it serves."""
    try:
        httpd = make_server(settings.root, settings.port, keymap)
    except OSError as e:
        raise DaemonError(bind_failure_message(settings.port, e)) from None
    signal.signal(signal.SIGTERM, exit_on_signal)
    pid = os.getpid()
    try:
        write_state(httpd)
        print(f"Serving {httpd.launch_root} on port {httpd.port} (pid {pid})")
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        remove_state(pid)
        httpd.server_close()
        print("Stopped.")


def stop(state: dict):
    """Stop a server `check` has verified, and wait for it to exit."""
    pid = state["pid"]
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
    while not server_gone(pid, state["port"]):
        if time.monotonic() > deadline:
            raise DaemonError(f"the server (pid {pid}) did not exit")
        time.sleep(POLL_SECONDS)
    remove_state(pid)


def describe(state: dict) -> str:
    return (
        f"root {state['root']}, port {state['port']}, pid {state['pid']}, "
        f"since {state['started']}"
    )


def foreign_message(state: dict) -> str:
    port = state["port"]
    return (
        f"port {port} is answering, but not as the fsb server recorded in "
        f"{state_path()}, so it was not sent the token. "
        f"See what holds the port with: lsof -i :{port}"
    )


# Config file


def load_config() -> dict:
    """`config.toml` in the config directory, checked; {} if missing."""
    path = config_file()
    try:
        with path.open("rb") as f:
            config = tomllib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise DaemonError(f"bad config: {path}: {e}", code=2) from None
    unknown = sorted(set(config) - CONFIG_KEYS)
    if unknown:
        names = ", ".join(unknown)
        raise DaemonError(f"bad config: {path}: unknown key: {names}", code=2)
    port = config.get("port")
    if port is not None and not valid_port(port):
        raise DaemonError(f"bad config: {path}: bad port: {port!r}", code=2)
    root = config.get("root")
    if root is not None and not (isinstance(root, str) and root):
        raise DaemonError(f"bad config: {path}: bad root: {root!r}", code=2)
    return config


def config_file() -> Path:
    return config_dir() / "config.toml"


def valid_port(port) -> bool:
    return type(port) is int and 1 <= port <= 65535


# State file


def read_state() -> dict | None:
    """This host's state, or None if missing or unusable."""
    try:
        state = json.loads(state_path().read_text())
    except (OSError, ValueError):
        return None
    if not (
        isinstance(state, dict)
        # A pid of 0 or -1 would signal a whole process group.
        and type(state.get("pid")) is int
        and state["pid"] > 1
        and valid_port(state.get("port"))
        and isinstance(state.get("token"), str)
        and isinstance(state.get("root"), str)
        and isinstance(state.get("started"), str)
    ):
        return None
    return state


def write_state(httpd: FsbServer):
    """Create the state file private from the start, then rename it into
    place, so it is never readable by others or seen half-written."""
    state = {
        "pid": os.getpid(),
        "port": httpd.port,
        "root": str(httpd.launch_root),
        "token": httpd.token,
        "started": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    ensure_state_dir()
    path = state_path()
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def remove_state(pid: int):
    """Remove the state file if it still names `pid`."""
    state = read_state()
    if state is not None and state["pid"] == pid:
        state_path().unlink(missing_ok=True)


def ensure_state_dir() -> Path:
    path = state_dir()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def state_path() -> Path:
    return state_dir() / f"server-{host_name()}.json"


def log_path() -> Path:
    return state_dir() / f"server-{host_name()}.log"


def state_dir() -> Path:
    """`$XDG_STATE_HOME/fsb`, default `~/.local/state/fsb`."""
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "fsb"


def host_name() -> str:
    """This host's short name. A home directory on a cluster is shared by
    many login nodes, each of which can run its own server."""
    return socket.gethostname().split(".")[0] or "localhost"


# Helpers


def hello(port: int, nonce: str) -> str | None:
    """The server's answer to /api/hello, or None if it is not a 200."""
    conn = http.client.HTTPConnection(BIND_HOST, port, timeout=HELLO_TIMEOUT_SECONDS)
    try:
        conn.request(
            "GET",
            f"/api/hello?nonce={nonce}",
            headers={"Host": f"{BIND_HOST}:{port}"},
        )
        resp = conn.getresponse()
        body = resp.read(256)
    finally:
        conn.close()
    if resp.status != 200:
        return None
    return body.decode("ascii", "replace").strip()


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # alive, but someone else's
    return True


def server_gone(pid: int, port: int) -> bool:
    """The process has exited, or has removed its state file and closed
    its port. (An exited child of a still-running parent, such as `fsb
    start` within one process, stays a zombie that `kill(pid, 0)` finds.)"""
    if not pid_alive(pid):
        return True
    state = read_state()
    if state is not None and state["pid"] == pid:
        return False
    try:
        socket.create_connection((BIND_HOST, port), timeout=POLL_SECONDS).close()
    except OSError:
        return True
    return False


def exit_on_signal(signum, frame):
    raise SystemExit(0)


def bind_failure_message(port: int, e: OSError) -> str:
    if e.errno == errno.EADDRINUSE:
        return (
            f"port {port} is in use. Choose another with --port, or with "
            f"`port = N` in {config_file()}"
        )
    return f"cannot listen on port {port}: {e}"


def failure_message(what: str, log: Path) -> str:
    try:
        lines = log.read_text(errors="replace").splitlines()[-LOG_TAIL_LINES:]
    except OSError:
        lines = []
    tail = "".join(f"\n    {line}" for line in lines)
    return f"{what}; see {log}{tail}"
