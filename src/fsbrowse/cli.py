"""`fsb`: open directories and files in the browser, through one
long-running server per user and host (see docs/SPEC.md, "Launch and
CLI")."""

import argparse
import os
import sys
import webbrowser
from pathlib import Path, PurePath
from urllib.parse import quote

from fsbrowse import daemon
from fsbrowse.daemon import ABSENT, FOREIGN, RUNNING, STALE, DaemonError
from fsbrowse.keymap import KeymapError, config_path, load_keymap, write_config
from fsbrowse.server import BIND_HOST

COMMANDS = ("open", "url", "start", "serve", "status", "stop", "write-keys")
HELP_FLAGS = ("-h", "--help")
# encodeURIComponent leaves these unescaped, as the front end's hashes do.
HASH_SAFE = "!*'()"


# Entry point


def main(argv=None) -> int:
    # Show output promptly even when stdout is a pipe or the server's log.
    sys.stdout.reconfigure(line_buffering=True)
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return args.func(args) or 0
    except DaemonError as e:
        print(f"fsb: {e}", file=sys.stderr)
        return e.code


def parse_args(argv: list[str]) -> argparse.Namespace:
    """`fsb [PATH]` means `fsb open [PATH]`: a first argument that is not a
    command opens a path (`fsb ./start` opens a directory called start)."""
    argv = list(argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in HELP_FLAGS):
        argv.insert(0, "open")
    return build_parser().parse_args(argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fsb",
        description=(
            "Browse files, read-only, in your web browser. One server per "
            "user and host serves your home directory (start it with "
            "`fsb start`); `fsb [PATH]` opens a tab on it."
        ),
        epilog=(
            "The server binds to 127.0.0.1 only. On a remote host, run "
            "`fsb start` there, then `fsb --no-browser` for the URL and "
            "an SSH tunnelling hint."
        ),
    )
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    p = commands.add_parser(
        "open",
        help="open PATH in the browser (the default command)",
        description="Open PATH (default: .) in the default browser.",
    )
    add_path(p)
    p.add_argument(
        "--no-browser",
        action="store_true",
        help="print the URL and an SSH tunnelling hint instead",
    )
    p.set_defaults(func=cmd_open)

    p = commands.add_parser(
        "url",
        help="print PATH's URL, with the token",
        description="Print the URL that opens PATH (default: .), with the token.",
    )
    add_path(p)
    p.set_defaults(func=cmd_url)

    p = commands.add_parser(
        "start",
        help="start the server in the background",
        description=(
            "Start the server in the background, or confirm it is already "
            f"running. Its log is {daemon.log_path()}."
        ),
    )
    add_server_options(p)
    p.set_defaults(func=cmd_start)

    p = commands.add_parser(
        "serve",
        help="run the server in the foreground",
        description=(
            "Run the server in the foreground until Ctrl-C or SIGTERM "
            "(for debugging, or a launchd or systemd unit)."
        ),
    )
    add_server_options(p)
    p.set_defaults(func=cmd_serve)

    p = commands.add_parser(
        "status",
        help="report whether the server is running",
        description="Report whether the server is running; exit 1 if not.",
    )
    p.set_defaults(func=cmd_status)

    p = commands.add_parser(
        "stop", help="stop the server", description="Stop the server."
    )
    p.set_defaults(func=cmd_stop)

    p = commands.add_parser(
        "write-keys",
        help="write the keymap file with the default keys",
        description=(
            f"Write {config_path()} with every action's default keys, commented out."
        ),
    )
    p.add_argument("--force", action="store_true", help="overwrite the file")
    p.set_defaults(func=cmd_write_keys)
    return parser


def add_path(parser: argparse.ArgumentParser):
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="a directory or file under the server's root (default: .)",
    )


def add_server_options(parser: argparse.ArgumentParser):
    config = daemon.config_file()
    parser.add_argument(
        "--root",
        help=f"directory to serve (default: `root` in {config}, else your home)",
    )
    parser.add_argument(
        "--port",
        type=port_number,
        help=(
            f"port to listen on (default: `port` in {config}, "
            f"else {daemon.DEFAULT_PORT})"
        ),
    )


def port_number(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        port = 0
    if not daemon.valid_port(port):
        raise argparse.ArgumentTypeError(f"not a port number: {text}")
    return port


# Commands


def cmd_open(args) -> int:
    state = require_server()
    url = tab_url(state, args.path)
    if args.no_browser or not can_open_browser():
        print(url)
        print_tunnel_hint(state["port"], url)
    elif not webbrowser.open(url):
        print(f"fsb: could not open a browser; open this URL:\n    {url}")
        return 1
    return 0


def cmd_url(args) -> int:
    print(tab_url(require_server(), args.path))
    return 0


def cmd_start(args) -> int:
    settings = daemon.resolve_settings(args.root, args.port)
    keymap_or_exit()
    status, state = daemon.current()
    if status == RUNNING:
        print(f"fsb server already running: {daemon.describe(state)}")
        return 0
    if status == FOREIGN:
        raise DaemonError(daemon.foreign_message(state))
    state = daemon.spawn(settings)
    print(f"fsb server started: {daemon.describe(state)}")
    return 0


def cmd_serve(args) -> int:
    settings = daemon.resolve_settings(args.root, args.port)
    keymap = keymap_or_exit()
    status, state = daemon.current()
    if status == RUNNING:
        raise DaemonError(f"a server is already running: {daemon.describe(state)}")
    daemon.serve(settings, keymap)
    return 0


def cmd_status(args) -> int:
    status, state = daemon.current()
    if status == RUNNING:
        print(f"running: {daemon.describe(state)}")
        return 0
    if status == FOREIGN:
        raise DaemonError(daemon.foreign_message(state))
    if status == STALE:
        print("not running (removed a stale state file)")
    else:
        print("not running")
    return 1


def cmd_stop(args) -> int:
    status, state = daemon.current()
    if status == FOREIGN:
        raise DaemonError(daemon.foreign_message(state))
    if status in (ABSENT, STALE):
        print("not running")
        return 0
    daemon.stop(state)
    print(f"stopped (pid {state['pid']})")
    return 0


def cmd_write_keys(args) -> int:
    try:
        path = write_config(force=args.force)
    except FileExistsError as e:
        raise DaemonError(f"{e.filename} exists (--force overwrites it)") from None
    print(f"Wrote {path}")
    return 0


# Opening tabs


def require_server() -> dict:
    """The running server's state; exit if there is none."""
    status, state = daemon.current()
    if status == RUNNING:
        return state
    if status == FOREIGN:
        raise DaemonError(daemon.foreign_message(state))
    raise DaemonError("no server running; start one with: fsb start")


def tab_url(state: dict, path: str) -> str:
    """The URL opening `path`: the token, then the path as the front end's
    hash. The browser keeps the hash across the token redirect."""
    rel = root_relative(Path(state["root"]), path)
    fragment = "/".join(quote(part, safe=HASH_SAFE) for part in rel.parts)
    return f"http://{BIND_HOST}:{state['port']}/?token={state['token']}#/{fragment}"


def root_relative(root: Path, path: str) -> PurePath:
    """`path` relative to the root: lexically first, so a path through a
    symlink reads as typed, then resolved."""
    target = Path(os.path.normpath(Path(working_dir(), path)))
    if not target.exists():
        raise DaemonError(f"no such file or directory: {path}")
    if target.is_relative_to(root):
        return target.relative_to(root)
    resolved, real_root = target.resolve(), root.resolve()
    if resolved.is_relative_to(real_root):
        return resolved.relative_to(real_root)
    raise DaemonError(f"{path} is outside the server's root, {root}")


def working_dir() -> str:
    """The shell's `$PWD` when it names the working directory, so a path
    through a symlink stays as the user sees it; else `getcwd()`."""
    cwd = os.getcwd()
    pwd = os.environ.get("PWD")
    if pwd and os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, cwd):
                return pwd
        except OSError:
            pass
    return cwd


def can_open_browser() -> bool:
    """False on Linux without a display, where `webbrowser` might start a
    text browser in this terminal."""
    if sys.platform != "linux":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def print_tunnel_hint(port: int, url: str):
    local = url.replace(f"http://{BIND_HOST}:", "http://localhost:", 1)
    print("From another machine, forward the port and open the URL there:")
    print(f"    ssh -L {port}:localhost:{port} HOST")
    print(f"    {local}")


# Helpers


def keymap_or_exit() -> list[dict]:
    try:
        return load_keymap()
    except KeymapError as e:
        raise DaemonError(f"bad keymap: {e}", code=2) from None


if __name__ == "__main__":
    sys.exit(main())
